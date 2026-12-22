"""Comprehensive tests for the rebuilt Games Arena backend:
Chess, XO, Connect Four, ArenaStore, ArenaHub, and FastAPI + WebSocket E2E.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import random
import tempfile
import time
from urllib.parse import urlencode

import chess
import pytest
from fastapi.testclient import TestClient

from games.base import IllegalAction
from games.chess.ai import choose_move
from games.chess.engine import ChessEngine, normalize_chess
from games.connect4.engine import Connect4Engine, normalize_c4
from games.hub import ArenaHub, Client
from games.store import ArenaStore
from games.xo.engine import XOEngine, normalize_xo
from realtime.app import create_app
from realtime.auth import issue_token, validate_telegram_init_data, verify_token

TEST_TOKEN = "990011:ArenaTestToken-xyz123"


def _sign_init_data(uid: int, name: str = "آرش", start_param: str = "", token: str = TEST_TOKEN, tamper: bool = False) -> str:
    fields = {
        "auth_date": str(int(time.time())),
        "chat_type": "private",
        "query_id": "AAArenaTest1",
        "user": json.dumps({"id": uid, "first_name": name}, ensure_ascii=False),
    }
    if start_param:
        fields["start_param"] = start_param
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    sig = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if tamper:
        sig = ("1" if sig[0] == "0" else "0") + sig[1:]
    return urlencode({**fields, "hash": sig})


@pytest.fixture
def tmp_store():
    d = tempfile.mkdtemp(prefix="arena_store_")
    return ArenaStore(os.path.join(d, "arena.db"))


# ======================================================================
# Chess
# ======================================================================
def test_chess_fools_mate_and_clock():
    eng = ChessEngine(2, {"tc": "1+0"})
    eng.start(100.0)
    assert eng.to_move() == [0]
    eng.act(0, {"type": "move", "uci": "f2f3"}, 101.0)
    eng.act(1, {"type": "move", "uci": "e7e5"}, 102.0)
    eng.act(0, {"type": "move", "uci": "g2g4"}, 105.0)  # 3s used by white
    eng.act(1, {"type": "move", "uci": "d8h4"}, 106.0)
    assert eng.result is not None
    assert eng.result.winners == [1]
    assert eng.result.reason == "checkmate"
    assert eng.remaining[0] == 57_000


def test_chess_clock_timeout_and_draw_offer():
    eng = ChessEngine(2, {"tc": "1+0"})
    eng.start(10.0)
    eng.act(0, {"type": "move", "uci": "e2e4"}, 11.0)
    eng.act(1, {"type": "move", "uci": "e7e5"}, 12.0)
    # Offer draw and decline
    eng.act(0, {"type": "draw"}, 13.0)
    assert eng.draw_offer == 0
    eng.act(1, {"type": "draw_decline"}, 13.5)
    assert eng.draw_offer is None
    # Timeout white after 60s
    assert eng.tick(72.5) is True
    assert eng.result is not None
    assert eng.result.winners == [1]
    assert eng.result.reason == "timeout"


def test_chess_undo_in_bot_mode():
    eng = ChessEngine(2, {"tc": "none", "bot": True, "undo": True})
    eng.start(0.0)
    eng.act(0, {"type": "move", "uci": "e2e4"}, 1.0)
    eng.act(1, {"type": "move", "uci": "e7e5"}, 2.0)
    assert len(eng.san) == 2
    eng.act(0, {"type": "undo"}, 3.0)
    assert len(eng.san) == 0
    assert eng.to_move() == [0]


def test_chess_ai_spots_mate_in_one():
    b = chess.Board("6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1")
    mv = choose_move(b, level=3, rng=random.Random(1))
    assert mv.uci() == "d1d8"


def test_chess_normalize():
    assert normalize_chess({"tc": "3+2"}) == (2, {"tc": "3+2"})
    with pytest.raises(ValueError):
        normalize_chess({"tc": "99+0"})


# ======================================================================
# XO
# ======================================================================
def test_xo_classic_and_series():
    eng = XOEngine(2, {"mode": "classic", "need": 2}, rng=random.Random(0))
    eng.start(0.0)
    s = eng.starter
    o = 1 - s
    # Starter wins round 1 on top row
    eng.act(s, {"type": "place", "cell": 0}, 1.0)
    eng.act(o, {"type": "place", "cell": 3}, 2.0)
    eng.act(s, {"type": "place", "cell": 1}, 3.0)
    eng.act(o, {"type": "place", "cell": 4}, 4.0)
    eng.act(s, {"type": "place", "cell": 2}, 5.0)
    assert eng.phase == "round_end"
    assert eng.wins[s] == 1
    assert eng.tick(eng.next_wake() + 0.1) is True
    assert eng.phase == "play" and eng.round == 2
    assert eng.starter == o  # alternates starter


def test_xo_infinite_removes_oldest_mark():
    eng = XOEngine(2, {"mode": "infinite", "need": 1}, rng=random.Random(0))
    eng.start(0.0)
    s, o = eng.starter, 1 - eng.starter
    eng.act(s, {"type": "place", "cell": 0}, 1.0)
    eng.act(o, {"type": "place", "cell": 1}, 2.0)
    eng.act(s, {"type": "place", "cell": 4}, 3.0)
    eng.act(o, {"type": "place", "cell": 2}, 4.0)
    eng.act(s, {"type": "place", "cell": 6}, 5.0)
    eng.act(o, {"type": "place", "cell": 7}, 6.0)
    # Now s has 3 marks [0, 4, 6]; cell 0 must be marked as fading!
    v = eng.view(s, 6.0)
    assert v["fading"] == 0
    eng.act(s, {"type": "place", "cell": 8}, 7.0)
    assert eng.board[0] is None
    assert eng.order[s] == [4, 6, 8]


def test_xo_bot_blocks_and_wins():
    eng = XOEngine(2, {"mode": "classic", "need": 1}, rng=random.Random(2))
    eng.start(0.0)
    s, o = eng.starter, 1 - eng.starter
    eng.act(s, {"type": "place", "cell": 0}, 1.0)
    eng.act(o, {"type": "place", "cell": 4}, 2.0)
    eng.act(s, {"type": "place", "cell": 1}, 3.0)
    # Bot playing o must block cell 2!
    act = eng.bot_action(o, level=3)
    assert act == {"type": "place", "cell": 2}


# ======================================================================
# Connect Four
# ======================================================================
def test_connect4_gravity_win_and_bot():
    eng = Connect4Engine(2, {"need": 1}, rng=random.Random(1))
    eng.start(0.0)
    s, o = eng.starter, 1 - eng.starter
    # s drops 3 times in col 0; bot o must block col 0
    eng.act(s, {"type": "drop", "col": 0}, 1.0)
    eng.act(o, {"type": "drop", "col": 3}, 2.0)
    eng.act(s, {"type": "drop", "col": 0}, 3.0)
    eng.act(o, {"type": "drop", "col": 3}, 4.0)
    eng.act(s, {"type": "drop", "col": 0}, 5.0)
    assert eng.bot_action(o, level=3) == {"type": "drop", "col": 0}
    # If o doesn't block, s wins on col 0
    eng.act(o, {"type": "drop", "col": 4}, 6.0)
    eng.act(s, {"type": "drop", "col": 0}, 7.0)
    assert eng.result is not None
    assert eng.result.winners == [s]
    assert eng.line == [0, 7, 14, 21]


def test_connect4_full_column_rejected():
    eng = Connect4Engine(2, {"need": 1}, rng=random.Random(1))
    eng.start(0.0)
    for i in range(6):
        eng.act(eng.turn, {"type": "drop", "col": 2}, float(i + 1))
    with pytest.raises(IllegalAction):
        eng.act(eng.turn, {"type": "drop", "col": 2}, 10.0)


# ======================================================================
# Store
# ======================================================================
def test_store_elo_and_leaderboards(tmp_store: ArenaStore):
    tmp_store.touch_player(101, "سارا", "g-500")
    tmp_store.touch_player(102, "کاوه", "g-500")
    tmp_store.touch_player(103, "نیما", "global")
    deltas = tmp_store.record_match(
        room_id="r1",
        game="chess",
        scope="g-500",
        rated=True,
        seats=[
            {"seat": 0, "user_id": 101, "name": "سارا", "bot": False},
            {"seat": 1, "user_id": 102, "name": "کاوه", "bot": False},
        ],
        winner_seats=[0],
        draw=False,
        reason="checkmate",
        summary="سفید برد",
        duration_s=95,
    )
    assert deltas[101]["delta"] > 0
    assert deltas[102]["delta"] < 0

    prof = tmp_store.player_profile(101)
    assert prof["games"]["chess"]["wins"] == 1
    assert len(prof["recent"]) == 1 and prof["recent"][0]["outcome"] == "win"

    lb = tmp_store.leaderboard("chess", "g-500", user_id=102)
    assert [r["user_id"] for r in lb["rows"]] == [101, 102]
    assert lb["you"]["rank"] == 2


# ======================================================================
# Hub
# ======================================================================
def test_hub_quick_match_and_rematch(tmp_store: ArenaStore):
    async def run():
        hub = ArenaHub(store=tmp_store, rng=random.Random(7))
        hub.bot_delay_scale = 0.0
        msgs_a, msgs_b = [], []

        async def send_a(m):
            msgs_a.append(m)

        async def send_b(m):
            msgs_b.append(m)

        ca = Client(user_id=201, name="آوا", scope="global", send=send_a)
        cb = Client(user_id=202, name="بهرام", scope="global", send=send_b)
        await hub.connect(ca)
        await hub.connect(cb)

        await hub.join_queue(ca, "xo", {"mode": "classic", "need": 1})
        assert len(hub.rooms) == 0
        await hub.join_queue(cb, "xo", {"mode": "classic", "need": 1})
        assert len(hub.rooms) == 1

        room = next(iter(hub.rooms.values()))
        assert room.status == "playing"
        await hub.forfeit_room(201)
        assert room.status == "finished"

        # Both vote rematch → fresh game with swapped seats
        prev_seat_a = room.seat_of(201)
        await hub.vote_rematch(201)
        assert room.status == "finished"
        await hub.vote_rematch(202)
        assert room.status == "playing"
        assert room.seat_of(201) == 1 - prev_seat_a
        await hub.stop()

    asyncio.run(run())


def test_hub_vs_bot_and_swap_seat(tmp_store: ArenaStore):
    async def run():
        hub = ArenaHub(store=tmp_store, rng=random.Random(3))
        hub.bot_delay_scale = 0.0
        got = []

        async def send(m):
            got.append(m)

        c = Client(user_id=301, name="پویا", scope="global", send=send)
        await hub.connect(c)

        # Create 4p Hokm room, swap seat to seat 2, then start with bots!
        room = await hub.create_room(c, game="hokm", options={"mode": 4, "target": 3}, vs_bot=False)
        assert room.status == "waiting" and room.seat_of(301) == 0
        await hub.swap_seat(301, 2)
        assert room.seat_of(301) == 2
        await hub.start_with_bots(301, bot_level=2)
        assert room.status == "playing"
        assert room.is_full()
        await hub.stop()

    asyncio.run(run())


# ======================================================================
# FastAPI + WebSocket E2E
# ======================================================================
def test_fastapi_auth_and_ws_e2e(tmp_store: ArenaStore):
    hub = ArenaHub(store=tmp_store, rng=random.Random(42))
    hub.bot_delay_scale = 0.0
    app = create_app(hub=hub, store=tmp_store, bot_token=TEST_TOKEN)

    with TestClient(app) as tc:
        assert tc.get("/health").json()["ok"] is True

        # Tampered initData -> 401
        r_bad = tc.post("/api/session", json={"initData": _sign_init_data(401, tamper=True)})
        assert r_bad.status_code == 401

        # Valid Telegram initData -> 200 + token
        r1 = tc.post("/api/session", json={"initData": _sign_init_data(401, name="دانا")})
        assert r1.status_code == 200
        tok1 = r1.json()["token"]
        assert r1.json()["user"]["id"] == 401

        # Guest login -> 200 + negative id
        r_guest = tc.post("/api/session", json={"guest": True, "name": "مهمان تست"})
        assert r_guest.status_code == 200
        assert r_guest.json()["user"]["id"] < 0
        assert r_guest.json()["user"]["guest"] is True

        # Second real user
        r2 = tc.post("/api/session", json={"initData": _sign_init_data(402, name="رها")})
        tok2 = r2.json()["token"]

        # Profile endpoint
        pr = tc.get("/api/profile", headers={"Authorization": f"Bearer {tok1}"})
        assert pr.status_code == 200 and pr.json()["profile"]["user_id"] == 401

        # Two users connect over /ws, create & join XO room, play a move
        with tc.websocket_connect(f"/ws?token={tok1}") as ws1:
            w1 = ws1.receive_json()
            assert w1["type"] == "welcome"
            ws1.send_json({"type": "create", "game": "xo", "options": {"mode": "infinite", "need": 1}})
            r_msg = ws1.receive_json()
            assert r_msg["type"] == "room"
            code = r_msg["room"]["code"]

            with tc.websocket_connect(f"/ws?token={tok2}") as ws2:
                assert ws2.receive_json()["type"] == "welcome"
                ws2.send_json({"type": "join", "code": code})
                # Both receive playing room state
                m1 = ws1.receive_json()
                m2 = ws2.receive_json()
                assert m1["room"]["status"] == "playing"
                assert m2["room"]["status"] == "playing"
                turn = m1["room"]["state"]["turn"]
                mover_ws = ws1 if m1["room"]["you_seat"] == turn else ws2
                mover_ws.send_json({"type": "act", "action": {"type": "place", "cell": 4}})
                u1 = ws1.receive_json()
                u2 = ws2.receive_json()
                assert u1["room"]["state"]["board"][4] == turn
                assert u2["room"]["state"]["board"][4] == turn

                # Live room chat broadcast + history
                ws1.send_json({"type": "chat", "text": "سلام! بازی خوبی باشه"})
                c1 = ws1.receive_json()
                c2 = ws2.receive_json()
                assert c1["type"] == "chat" and c1["message"]["text"] == "سلام! بازی خوبی باشه"
                assert c2["type"] == "chat" and c2["message"]["name"] == "دانا"

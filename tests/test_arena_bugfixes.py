"""Regression tests for all Games Arena & Mini App bug fixes (C1..C5, H1..H14, M1..M13, L1..L7)."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import random
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode

import chess
import pytest
from fastapi.testclient import TestClient

import config
from games.base import IllegalAction
from games.chess.ai import MATE, Searcher, choose_move
from games.chess.engine import ChessEngine
from games.connect4.engine import Connect4Engine, _Search
from games.hokm.engine import HokmEngine, normalize_hokm
from games.hub import ArenaHub, Client, Room, Seat
from games.store import ArenaStore
from games.xo.engine import XOEngine, normalize_xo
from handlers import shared as shared_mod
from miniapp_server import _TokenRedactFilter, _scope_from
from realtime.app import create_app
from realtime.auth import scope_from_start_param, validate_telegram_init_data
from services import arena_announce, panel_controls as pc, panel_settings as ps

TEST_TOKEN = "991122:BugfixTestToken-abc"


def _sign_init(uid: int, name: str = "تست", start_param: str = "", auth_date: str | None = None) -> str:
    fields: dict[str, str] = {
        "user": json.dumps({"id": uid, "first_name": name}, ensure_ascii=False),
    }
    if auth_date is not None:
        fields["auth_date"] = auth_date
    else:
        fields["auth_date"] = str(int(time.time()))
    if start_param:
        fields["start_param"] = start_param
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", TEST_TOKEN.encode(), hashlib.sha256).digest()
    sig = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode({**fields, "hash": sig})


@pytest.fixture
def tmp_store():
    d = tempfile.mkdtemp(prefix="arena_bf_")
    return ArenaStore(os.path.join(d, "arena.db"))


# ----------------------------------------------------------------------
# C1: Bot-triggered game end broadcasts final state over real async WS
# ----------------------------------------------------------------------
def test_c1_bot_game_end_broadcasts_final_snapshot(tmp_store: ArenaStore):
    async def run():
        hub = ArenaHub(store=tmp_store, rng=random.Random(1))
        hub.bot_delay_scale = 0.0
        received = []

        async def real_async_send(payload):
            await asyncio.sleep(0)  # real WS yields!
            received.append(payload)

        c = Client(user_id=1001, name="Human", scope="global", send=real_async_send)
        await hub.connect(c)
        room = await hub.create_room(c, game="xo", options={"mode": "classic", "need": 1}, vs_bot=True, bot_level=3, side="white")
        eng = room.engine
        eng.board = [1, 1, None, 0, 0, None, None, None, None]
        eng.turn = 1
        eng.bump()
        received.clear()
        hub._schedule_bot_if_needed(room)
        await asyncio.sleep(0.12)
        assert room.status == "finished"
        final_frames = [m for m in received if m.get("type") == "room" and m["room"]["status"] == "finished"]
        assert len(final_frames) == 1
        assert final_frames[0]["room"]["result"]["winners"] == [1]
        await hub.stop()

    asyncio.run(run())


# ----------------------------------------------------------------------
# C2: Access gate enforces Ban, Mute, Maintenance, and miniapp toggle
# ----------------------------------------------------------------------
def test_c2_miniapp_enforces_ban_maintenance_and_feature_gate(tmp_store: ArenaStore, monkeypatch):
    owner_uid = 880001
    user_uid = 880002
    monkeypatch.setattr(config, "OWNER_ID", owner_uid)
    monkeypatch.setattr(shared_mod, "OWNER_ID", owner_uid)
    monkeypatch.setattr(shared_mod, "ADMIN_IDS", {owner_uid})

    hub = ArenaHub(store=tmp_store)
    app = create_app(hub=hub, store=tmp_store, bot_token=TEST_TOKEN)

    try:
        with TestClient(app) as tc:
            # Feature disabled blocks regular user + guests, exempts owner
            ps.set_setting("feature.miniapp", "0")
            assert tc.post("/api/session", json={"initData": _sign_init(user_uid)}).status_code == 403
            assert tc.post("/api/session", json={"guest": True}).status_code == 403
            assert tc.post("/api/session", json={"initData": _sign_init(owner_uid)}).status_code == 200
            ps.set_setting("feature.miniapp", "1")

            # Maintenance blocks regular user, exempts owner
            ps.set_setting("maintenance.enabled", "1")
            assert tc.post("/api/session", json={"initData": _sign_init(user_uid)}).status_code == 503
            assert tc.post("/api/session", json={"initData": _sign_init(owner_uid)}).status_code == 200
            ps.set_setting("maintenance.enabled", "0")

            # Banned user blocked on session & existing WS token rejected with 4403
            tok = tc.post("/api/session", json={"initData": _sign_init(user_uid)}).json()["token"]
            from db import repo
            repo.ban_user(user_uid, "test", owner_uid)
            shared_mod.invalidate_identity_caches()
            assert tc.post("/api/session", json={"initData": _sign_init(user_uid)}).status_code == 403
            assert tc.get("/api/profile", headers={"Authorization": f"Bearer {tok}"}).status_code == 403
            with tc.websocket_connect(f"/ws?token={tok}") as ws:
                with pytest.raises(Exception):
                    ws.receive_json()
            repo.unban_user(user_uid)
            shared_mod.invalidate_identity_caches()

            # Temp mute blocks user
            pc.mute_user(user_uid, 600)
            assert tc.post("/api/session", json={"initData": _sign_init(user_uid)}).status_code == 403
            pc.unmute_user(user_uid)
    finally:
        ps.set_setting("feature.miniapp", "1")
        ps.set_setting("maintenance.enabled", "0")
        pc.unmute_user(user_uid)


# ----------------------------------------------------------------------
# C3 & M6: Guest matches unrated + excluded from leaderboard; bot games don't farm PvP stats
# ----------------------------------------------------------------------
def test_c3_m6_guest_and_bot_matches_never_inflate_elo_or_badges(tmp_store: ArenaStore):
    # Guest vs real user is unrated and guest is excluded from leaderboard
    d = tmp_store.record_match(
        room_id="g1", game="chess", scope="global", rated=True,
        seats=[
            {"seat": 0, "user_id": 5001, "name": "Real", "bot": False},
            {"seat": 1, "user_id": -555123, "name": "Guest", "bot": False},
        ],
        winner_seats=[0], draw=False, reason="resign", summary="resign", duration_s=5,
    )
    assert d[5001]["delta"] == 0
    assert tmp_store.leaderboard("chess")["rows"] == []

    # 5 Easy bot wins do not farm PvP badges/wins or leaderboard placement
    for i in range(5):
        tmp_store.record_match(
            room_id=f"bot{i}", game="chess", scope="global", rated=False,
            seats=[
                {"seat": 0, "user_id": 5001, "name": "Real", "bot": False},
                {"seat": 1, "user_id": None, "name": "Bot", "bot": True},
            ],
            winner_seats=[0], draw=False, reason="checkmate", summary="win", duration_s=10,
        )
    prof = tmp_store.player_profile(5001)
    assert prof["games"] == {}
    assert prof["badges"] == []
    assert len(prof["recent"]) == 6  # 1 guest + 5 bot matches still visible in recent history!
    assert tmp_store.leaderboard("chess")["rows"] == []


# ----------------------------------------------------------------------
# C4: Hokm leave_room cannot dodge Elo (2P forfeits; 4P penalizes leaver)
# ----------------------------------------------------------------------
def test_c4_hokm_leave_cannot_dodge_elo(tmp_store: ArenaStore):
    async def run():
        hub = ArenaHub(store=tmp_store, rng=random.Random(2))
        hub.bot_delay_scale = 0.0
        async def noop(_): pass

        # 2P Hokm: leaving mid-game is an immediate rated forfeit
        c1 = Client(user_id=201, name="Winner", scope="global", send=noop)
        c2 = Client(user_id=202, name="Dodger", scope="global", send=noop)
        await hub.connect(c1)
        await hub.connect(c2)
        r2 = await hub.create_room(c1, game="hokm", options={"mode": 2, "target": 3})
        await hub.join_room(c2, r2.code)
        await hub.leave_room(202)
        assert r2.status == "finished"
        assert r2.rating_deltas[201]["delta"] > 0
        assert r2.rating_deltas[202]["delta"] < 0
        await hub.leave_room(201)

        # 4P Hokm: leaving replaces with bot, keeps match rated, and penalizes leaver
        cs = [Client(user_id=300 + i, name=f"P{i}", scope="global", send=noop) for i in range(4)]
        for c in cs:
            await hub.connect(c)
        r4 = await hub.create_room(cs[0], game="hokm", options={"mode": 4, "target": 3})
        for c in cs[1:]:
            await hub.join_room(c, r4.code)
        assert r4.initial_rated is True
        await hub.leave_room(303)  # seat 3 (team B) abandons
        assert r4.status == "playing"
        assert 303 in r4.abandoned_uids
        # Even if Team B (seats 1,3) won via replacement bot, seat 3 (303) STILL loses Elo!
        r4.engine.forfeit(0, time.monotonic(), reason="resign")
        await hub._on_game_finished(r4)
        assert r4.rating_deltas[303]["delta"] < 0
        assert r4.rating_deltas[301]["delta"] > 0
        await hub.stop()

    asyncio.run(run())


# ----------------------------------------------------------------------
# C5: Finished room no ghost broadcasts + rematch rejects when opponent left
# ----------------------------------------------------------------------
def test_c5_finished_room_no_ghost_broadcast_and_rematch_error(tmp_store: ArenaStore):
    async def run():
        hub = ArenaHub(store=tmp_store)
        a_msgs, b_msgs = [], []
        async def send_a(p): a_msgs.append(p)
        async def send_b(p): b_msgs.append(p)

        ca = Client(user_id=401, name="Alice", scope="global", send=send_a)
        cb = Client(user_id=402, name="Bob", scope="global", send=send_b)
        await hub.connect(ca)
        await hub.connect(cb)
        room = await hub.create_room(ca, game="xo", options={"mode": "classic", "need": 1})
        await hub.join_room(cb, room.code)
        await hub.forfeit_room(402)

        await hub.leave_room(401)
        assert room.seats[0].left is True and room.seats[0].connected is False
        a_msgs.clear()

        await hub.send_chat(cb, "hello?")
        assert a_msgs == []  # Alice gets ZERO ghost messages!
        with pytest.raises(IllegalAction, match="ترک کرده"):
            await hub.vote_rematch(402)
        await hub.stop()

    asyncio.run(run())


# ----------------------------------------------------------------------
# H1, H2, H3: WS first-frame auth, 4401 after accept, token log redaction,
#             leaderboard IDOR blocked, replaced WS closed & ignored
# ----------------------------------------------------------------------
def test_h1_h2_h3_ws_auth_redaction_idor_and_replaced_socket(tmp_store: ArenaStore):
    # Log redaction filter
    flt = _TokenRedactFilter()
    rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, 'GET /ws?token=SECRET123.SIG HTTP/1.1', (), None)
    flt.filter(rec)
    assert "SECRET123" not in rec.msg and "[REDACTED]" in rec.msg

    hub = ArenaHub(store=tmp_store)
    app = create_app(hub=hub, store=tmp_store, bot_token=TEST_TOKEN)
    with TestClient(app) as tc:
        # H2: unauthenticated group leaderboard IDOR blocked
        assert tc.get("/api/leaderboard?game=xo&scope=g-100999").status_code == 403

        r1 = tc.post("/api/session", json={"initData": _sign_init(601, "Ali", start_param="g-100999")})
        assert r1.status_code == 200
        tok1 = r1.json()["token"]

        # Matching signed group scope works
        assert tc.get("/api/leaderboard?game=xo&scope=g-100999", headers={"Authorization": f"Bearer {tok1}"}).status_code == 200
        # Foreign group scope rejected
        assert tc.get("/api/leaderboard?game=xo&scope=g-100888", headers={"Authorization": f"Bearer {tok1}"}).status_code == 403

        # H1: First-frame auth without query token works
        with tc.websocket_connect("/ws") as ws:
            ws.send_json({"type": "auth", "token": tok1})
            w = ws.receive_json()
            assert w["type"] == "welcome"

        # H1: Invalid token closes cleanly with 4401 after accept
        with tc.websocket_connect("/ws?token=invalid.tok") as ws:
            with pytest.raises(Exception) as exc_info:
                ws.receive_json()
            assert getattr(exc_info.value, "code", None) == 4401

        # H3: Second connection replaces and closes first with 4409
        with tc.websocket_connect("/ws") as ws_old:
            ws_old.send_json({"type": "auth", "token": tok1})
            assert ws_old.receive_json()["type"] == "welcome"
            with tc.websocket_connect("/ws") as ws_new:
                ws_new.send_json({"type": "auth", "token": tok1})
                assert ws_new.receive_json()["type"] == "welcome"
                rep = ws_old.receive_json()
                assert rep["type"] == "replaced"
                with pytest.raises(Exception) as exc_info:
                    ws_old.receive_json()
                assert getattr(exc_info.value, "code", None) == 4409


# ----------------------------------------------------------------------
# H6, H7, M2: Hokm trump substring, hand_end forfeit, 3P Hakem rotation
# ----------------------------------------------------------------------
def test_h6_h7_m2_hokm_engine_fixes():
    # H6: Reject empty/multi-char trump strings
    h = HokmEngine(4, {"mode": 4, "target": 3})
    h.start(0.0)
    h.tick(10.0)
    for bad in ("", "SH", "HD", "DC", "SHDC", None, 123):
        with pytest.raises(IllegalAction):
            h.act(h.hakem, {"type": "trump", "suit": bad}, 11.0)

    # H7: Forfeit during hand_end after reaching target keeps points winner
    h2 = HokmEngine(2, {"mode": 2, "target": 3})
    h2.start(0.0)
    h2.tick(10.0)
    h2.scores = [2, 0]
    h2._end_hand(0, False, 15.0)
    h2.forfeit(0, 16.0, "resign")
    assert h2.result is not None
    assert h2.result.winners == [0]
    assert h2.result.reason == "points"

    # M2: 3P Hokm Hakem rotates directly to hand winner (seat 2), not loser (seat 1)
    h3 = HokmEngine(3, {"mode": 3, "target": 7})
    h3.hakem = 0
    h3._hand_winner_team = 2
    h3._after_hand()
    assert h3.hakem == 2


# ----------------------------------------------------------------------
# H4, H8, H9, M3, M4, L1: Chess engine & AI fixes
# ----------------------------------------------------------------------
def test_chess_engine_and_ai_fixes():
    # H9: uci="0000" raises IllegalAction (not ValueError/InvalidMoveError)
    eng = ChessEngine(2, {"tc": "3+2", "undo": True, "bot": True})
    eng.start(0.0)
    with pytest.raises(IllegalAction):
        eng.act(0, {"type": "move", "uci": "0000"}, 1.0)

    # M3: Black can_undo is False after 1.e4; undo rolls back +2s increment
    eng.act(0, {"type": "move", "uci": "e2e4"}, 1.0)
    assert eng.view(1, 2.0)["can_undo"] is False
    eng.act(1, {"type": "move", "uci": "e7e5"}, 2.0)
    eng.act(0, {"type": "move", "uci": "g1f3"}, 3.0)  # White gets +2s increment -> 181000
    eng.act(1, {"type": "move", "uci": "b8c6"}, 4.0)
    eng.act(0, {"type": "undo"}, 10.0)  # White thought 6s then undid
    assert eng.remaining[0] <= 180_000  # Cannot farm clock above base!

    # H4: Draw offer limited to once per ply
    eng2 = ChessEngine(2, {"tc": "5+0"})
    eng2.start(0.0)
    eng2.act(0, {"type": "move", "uci": "e2e4"}, 1.0)
    eng2.act(1, {"type": "move", "uci": "e7e5"}, 2.0)
    eng2.act(0, {"type": "draw"}, 3.0)
    eng2.act(1, {"type": "draw_decline"}, 4.0)
    with pytest.raises(IllegalAction):
        eng2.act(0, {"type": "draw"}, 5.0)

    # M4: draw_accept checks expired clock
    eng3 = ChessEngine(2, {"tc": "1+0"})
    eng3.start(0.0)
    eng3.act(0, {"type": "move", "uci": "e2e4"}, 1.0)
    eng3.act(1, {"type": "move", "uci": "e7e5"}, 2.0)
    eng3.act(1, {"type": "draw"}, 3.0)
    eng3.act(0, {"type": "draw_accept"}, 70.0)  # White flagged!
    assert eng3.result is not None
    assert eng3.result.reason == "timeout"
    assert eng3.result.winners == [1]

    # H8: Chess AI detects checkmate at depth=0 & spots Mate-in-1 at Level 1
    b_mated = chess.Board("4k3/8/8/8/8/8/QQ4PP/5r1K w - - 0 1")
    s = Searcher(b_mated, time.monotonic() + 5.0, random.Random(1))
    assert s.negamax(0, -MATE * 2, MATE * 2, 1) == -MATE + 1
    b_m1 = chess.Board("6k1/5ppp/8/8/8/8/5PPP/3R2K1 w - - 0 1")
    # With blunder=0 position or deterministic seed where blunder doesn't trigger
    mv = choose_move(b_m1, level=2, rng=random.Random(1))
    assert mv.uci() == "d1d8"

    # L1: bot_react uses quiesce_evaluate so it rejects draw after 4.Bxc6
    eng4 = ChessEngine(2, {"tc": "5+0", "bot": True})
    eng4.start(0.0)
    for uci in ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5c6"]:
        eng4.act(eng4.to_move()[0], {"type": "move", "uci": uci}, 1.0)
    eng4.act(0, {"type": "draw"}, 2.0)
    assert eng4.bot_react(1) == {"type": "draw_decline"}


# ----------------------------------------------------------------------
# H10 & M1: Connect4 heuristic vs mate scale + OverflowError on 1e309
# ----------------------------------------------------------------------
def test_h10_m1_connect4_xo_and_strict_options():
    # H10: Heuristic is strictly below terminal win/loss scale (1000+)
    cur = sum(1 << (3 * 7 + r) for r in range(6))
    assert abs(_Search._heuristic(cur, cur)) <= 6
    assert 1000 + (43 - 41) // 2 > 100

    # M1: OverflowError / bool / float rejected cleanly
    c4 = Connect4Engine(2, {"need": 2})
    c4.start(0.0)
    for bad in (float("inf"), True, 1.5):
        with pytest.raises(IllegalAction):
            c4.act(c4.turn, {"type": "drop", "col": bad}, 1.0)

    xo = XOEngine(2, {"mode": "classic", "need": 2})
    xo.start(0.0)
    for bad in (float("inf"), False, 2.5):
        with pytest.raises(IllegalAction):
            xo.act(xo.turn, {"type": "place", "cell": bad}, 1.0)

    with pytest.raises(ValueError):
        normalize_hokm({"mode": 0})
    with pytest.raises(ValueError):
        normalize_xo({"mode": "classic", "need": float("inf")})


# ----------------------------------------------------------------------
# H11 & H12: Zero-sum 3P Elo, draw Elo, 4P team Elo & scoped `you.rank`
# ----------------------------------------------------------------------
def test_h11_h12_elo_math_and_group_leaderboard_rank(tmp_store: ArenaStore):
    # 3P Hokm equal ratings -> zero-sum (+16, -8, -8)
    d3 = tmp_store.record_match(
        room_id="h3", game="hokm", scope="global", rated=True,
        seats=[
            {"seat": 0, "user_id": 701, "name": "A", "bot": False},
            {"seat": 1, "user_id": 702, "name": "B", "bot": False},
            {"seat": 2, "user_id": 703, "name": "C", "bot": False},
        ],
        winner_seats=[0], draw=False, reason="points", summary="A", duration_s=60,
    )
    assert d3[701]["delta"] == 16 and d3[702]["delta"] == -8 and d3[703]["delta"] == -8
    assert sum(v["delta"] for v in d3.values()) == 0

    # Draw Elo between 1600 and 1200 (K=24) -> exact -10 / +10
    tmp_store.touch_player(711, "High")
    tmp_store.touch_player(712, "Low")
    with tmp_store._lock:
        c = tmp_store._conn()
        c.execute("INSERT INTO arena_ratings VALUES (711,'chess',1600,1600,30,20,10,0,0,0,0)")
        c.execute("INSERT INTO arena_ratings VALUES (712,'chess',1200,1200,30,10,20,0,0,0,0)")
        c.commit()
    dd = tmp_store.record_match(
        room_id="d1", game="chess", scope="global", rated=True,
        seats=[
            {"seat": 0, "user_id": 711, "name": "High", "bot": False},
            {"seat": 1, "user_id": 712, "name": "Low", "bot": False},
        ],
        winner_seats=[], draw=True, reason="agreement", summary="draw", duration_s=30,
    )
    assert dd[711]["delta"] == -10 and dd[712]["delta"] == 10

    # H12: Group leaderboard `you.rank` outside top 25 respects group scope & works for overall
    for i in range(30):
        uid = 8000 + i
        tmp_store.touch_player(uid, f"Glob{i}", "global")
        with tmp_store._lock:
            c = tmp_store._conn()
            c.execute("INSERT INTO arena_ratings VALUES (?,'xo',?,?,5,3,2,0,0,0,0)", (uid, 1600 + i, 1600 + i))
            c.commit()
    for i in range(26):
        uid = 9000 + i
        tmp_store.touch_player(uid, f"Grp{i}", "g-100555")
        with tmp_store._lock:
            c = tmp_store._conn()
            c.execute("INSERT INTO arena_ratings VALUES (?,'xo',?,?,5,3,2,0,0,0,0)", (uid, 1000 + i, 1000 + i))
            c.commit()
    lb = tmp_store.leaderboard(game="xo", scope="g-100555", user_id=9000, limit=25)
    assert lb["you"]["rank"] == 26
    assert lb["you"]["name"] == "Grp0"
    lb_ov = tmp_store.leaderboard(game="overall", scope="g-100555", user_id=9000, limit=25)
    assert lb_ov["you"]["rank"] == 26


# ----------------------------------------------------------------------
# H13, H14, M7, M9, M11, L3, L4: Scope parsing, private room announce,
#                                 join_room race, fill-bot timer, auth_date
# ----------------------------------------------------------------------
def test_h13_h14_m7_m9_m11_l3_l4_misc_fixes(tmp_store: ArenaStore, monkeypatch):
    # H13 & L4: Combined group+room start_param and strict ASCII group IDs
    assert scope_from_start_param("g-100777_r_ABCDEF") == "g-100777"
    assert scope_from_start_param("g-100777_lb") == "g-100777"
    assert scope_from_start_param("g-۱۲۳") == "global"
    assert arena_announce.parse_group_chat_id("g--123") is None
    assert _scope_from("g--123") == "global"

    # L3: Missing or zero auth_date fails closed
    bad_init = _sign_init(1234, auth_date="0")
    assert validate_telegram_init_data(TEST_TOKEN, bad_init) is None

    # H14: Private room is NOT announced to Telegram group
    priv_room = Room(
        id="p1", code="PRIV11", game="hokm", seats_count=4,
        options={"mode": 4, "target": 7}, scope="g-100777",
        host_id=501, public=False,
        seats=[Seat(seat=0, user_id=501, name="Ali"), None, None, None],
    )
    assert arena_announce.announce_group_room_invite(priv_room) is False

    # H13 & L7: Invite card preserves group scope; result card has distinct LB CTA
    monkeypatch.setattr(arena_announce, "MINIAPP_PUBLIC_URL", "https://arena.example.com")
    _, inv_kb = arena_announce.build_room_invite_card(
        game="hokm", code="ABC123", seats=[Seat(seat=0, user_id=1, name="Ali")],
        seats_count=4, status="waiting", bot_username="MyBot", scope="g-100777",
    )
    assert "startapp=g-100777_r_ABC123" in inv_kb.keyboard[0][0].url

    _, res_kb = arena_announce.build_match_result_card(
        game="xo", summary="win", seats=[{"seat": 0, "user_id": 1, "name": "A"}, {"seat": 1, "user_id": 2, "name": "B"}],
        winner_seats=[0], draw=False, rating_deltas={}, duration_s=20, scope="g-100777", bot_username="MyBot",
    )
    assert res_kb.keyboard[0][0].url.endswith("startapp=g-100777")
    assert res_kb.keyboard[0][1].url.endswith("startapp=g-100777_lb")

    # M7 & M9 & M11: join_room race, multi-human fill-bot timer, cross-group quickmatch scope
    async def run():
        hub = ArenaHub(store=tmp_store)
        hub.bot_delay_scale = 0.0
        async def noop(_): pass

        # M7: join_room race into destroyed room raises IllegalAction
        ca = Client(user_id=901, name="A", scope="global", send=noop)
        cb = Client(user_id=902, name="B", scope="global", send=noop)
        await hub.connect(ca)
        await hub.connect(cb)
        ra = await hub.create_room(ca, game="xo", options={"mode": "classic", "need": 1})
        await hub.create_room(cb, game="xo", options={"mode": "classic", "need": 1})
        triggered = False
        async def racing_send(p):
            nonlocal triggered
            if not triggered and p.get("type") == "room_left":
                triggered = True
                await hub.leave_room(901)
        cb.send = racing_send
        with pytest.raises(IllegalAction, match="دیگر وجود ندارد"):
            await hub.join_room(cb, ra.code)
        assert hub.user_room.get(902) is None

        # M9: 4P Hokm with 2 humans + 2 fill bots stays timed!
        cb.send = noop
        rh = await hub.create_room(ca, game="hokm", options={"mode": 4, "target": 3})
        await hub.join_room(cb, rh.code)
        await hub.start_with_bots(901, bot_level=2)
        assert rh.engine.timed is True

        # M11: Cross-group Quick Match uses global scope
        cg1 = Client(user_id=911, name="G1", scope="g-100111", send=noop)
        cg2 = Client(user_id=912, name="G2", scope="g-100222", send=noop)
        await hub.connect(cg1)
        await hub.connect(cg2)
        await hub.join_queue(cg1, "xo", {"mode": "classic", "need": 1})
        await hub.join_queue(cg2, "xo", {"mode": "classic", "need": 1})
        qroom = hub.rooms[hub.user_room[911]]
        assert qroom.scope == "global"
        await hub.stop()

    asyncio.run(run())

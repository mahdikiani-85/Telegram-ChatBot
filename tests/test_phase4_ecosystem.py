"""Tests for Phase 4 Ecosystem:
1. Viral Group Game Result Cards (`services/arena_announce.py`).
2. Mini App User Account Hub REST API (`/api/me/*`).
3. Owner-Only Web Admin Dashboard REST API (`/api/admin/*`) + strict RBAC & key masking.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
import time
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from db import repo
from games.hub import ArenaHub
from games.store import ArenaStore
from handlers import shared as shared_mod
from realtime.app import create_app
from services import arena_announce
from services import growth as growth_svc
from services import llm_profiles as llm_prof
from services import panel_controls as pc
from services import panel_settings as ps


TEST_BOT_TOKEN = "123456:TEST_PHASE4_TOKEN"


def _signed_init_data(user_id: int, first_name: str = "User", start_param: str = "") -> str:
    fields = {
        "auth_date": str(int(time.time())),
        "user": json.dumps({"id": user_id, "first_name": first_name}),
    }
    if start_param:
        fields["start_param"] = start_param
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", TEST_BOT_TOKEN.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


# ============================================================
# 1. Viral Group Game Result Cards
# ============================================================
def test_group_match_result_card_and_announce(monkeypatch):
    assert arena_announce.parse_group_chat_id("g-10012345") == -10012345
    assert arena_announce.parse_group_chat_id("global") is None
    assert arena_announce.parse_group_chat_id("g12345") is None

    sent = []

    class _FakeBot:
        def send_message(self, chat_id, text, **kw):
            sent.append((chat_id, text, kw.get("reply_markup")))
            return SimpleNamespace(message_id=7701)

    monkeypatch.setattr(arena_announce, "bot", _FakeBot())
    monkeypatch.setattr(arena_announce, "get_bot_identity", lambda: {"id": 999, "username": "l_bot"})
    monkeypatch.setattr(arena_announce, "MINIAPP_PUBLIC_URL", "https://arena.example.com")

    seats = [
        {"seat": 0, "user_id": 1001, "name": "مهدی", "bot": False},
        {"seat": 1, "user_id": 1002, "name": "علی", "bot": False},
    ]
    deltas = {1001: {"before": 1200, "after": 1218, "delta": 18}, 1002: {"before": 1200, "after": 1182, "delta": -18}}

    # Bot match skipped
    assert arena_announce.announce_group_match_result(
        game="hokm", summary="کُت!", seats=seats, winner_seats=[0],
        draw=False, rating_deltas=deltas, duration_s=140, scope="g-100777", has_bot=True,
    ) is False

    # Global scope skipped
    assert arena_announce.announce_group_match_result(
        game="hokm", summary="کُت!", seats=seats, winner_seats=[0],
        draw=False, rating_deltas=deltas, duration_s=140, scope="global", has_bot=False,
    ) is False

    # Real group human match announced & marked in bot_media_messages
    ok = arena_announce.announce_group_match_result(
        game="hokm", summary="تیم الف با کُت برد", seats=seats, winner_seats=[0],
        draw=False, rating_deltas=deltas, duration_s=145, scope="g-100777", has_bot=False,
    )
    assert ok is True
    deadline = time.time() + 2.0
    while (not sent or not repo.is_bot_media_message("-100777", 7701)) and time.time() < deadline:
        time.sleep(0.02)
    assert len(sent) == 1
    cid, txt, kb = sent[0]
    assert cid == -100777
    assert "حکم آنلاین" in txt and "مهدی" in txt and "+18" in txt
    assert kb is not None
    assert repo.is_bot_media_message("-100777", 7701)


# ============================================================
# 2. Mini App User Hub & Owner Web Admin Dashboard APIs
# ============================================================
def test_miniapp_user_hub_and_owner_admin_dashboard(tmp_path, monkeypatch):
    owner_uid = 940001
    user_uid = 940002
    other_uid = 940003

    monkeypatch.setattr(config, "OWNER_ID", owner_uid)
    monkeypatch.setattr(shared_mod, "OWNER_ID", owner_uid)
    monkeypatch.setattr(shared_mod, "ADMIN_IDS", {owner_uid})
    pc.set_vip(user_uid, False)
    ps.delete_setting(llm_prof.PROFILES_KEY)
    ps.delete_setting(f"persona.user.{user_uid}")

    store = ArenaStore(str(tmp_path / "arena_p4.db"))
    hub = ArenaHub(store=store)
    app = create_app(hub=hub, store=store, bot_token=TEST_BOT_TOKEN)

    todo_id = repo.add_todo(str(user_uid), user_uid, "تست تسک مینی‌اپ", "High", "Work")
    other_todo = repo.add_todo(str(other_uid), other_uid, "تسک کاربر دیگر", "Normal", "Work")
    repo.add_user_facts(user_uid, ["عاشق شطرنج است"], source_chat_id=str(user_uid), visibility="private")
    p_secret = llm_prof.add_profile("https://api.secret.com/v1", "sk-never-leak-99999", "claude-3.7-pro")
    llm_prof.set_profile_access(p_secret["id"], "vip")

    try:
        with TestClient(app) as tc:
            # 1. Guest session cannot access /api/me/hub or /api/admin/overview
            g_ses = tc.post("/api/session", json={"guest": True, "name": "Guest"}).json()
            assert g_ses["ok"] is True and g_ses["user"]["is_owner"] is False
            g_hdr = {"Authorization": f"Bearer {g_ses['token']}"}
            assert tc.get("/api/me/hub", headers=g_hdr).status_code == 401
            assert tc.get("/api/admin/overview", headers=g_hdr).status_code == 403

            # 2. Regular Telegram user session
            u_ses = tc.post("/api/session", json={"initData": _signed_init_data(user_uid, "Ali")}).json()
            assert u_ses["ok"] is True and u_ses["user"]["is_owner"] is False
            u_hdr = {"Authorization": f"Bearer {u_ses['token']}"}

            # Regular user strictly blocked from ALL /api/admin/* endpoints
            assert tc.get("/api/admin/overview", headers=u_hdr).status_code == 403
            assert tc.post("/api/admin/maintenance", headers=u_hdr, json={}).status_code == 403
            assert tc.post("/api/admin/shop/code", headers=u_hdr, json={"days": 7}).status_code == 403

            # User Hub reads todos, facts, persona, models
            hub_res = tc.get("/api/me/hub", headers=u_hdr).json()
            assert hub_res["ok"] is True
            assert any(t["id"] == todo_id for t in hub_res["todos"])
            assert "عاشق شطرنج است" in hub_res["facts"]
            assert hub_res["models"]["items"][0]["locked"] is True

            # User updates persona, completes own todo, blocked from other user's todo (IDOR)
            assert tc.post("/api/me/persona", headers=u_hdr, json={"key": "coder"}).json()["ok"] is True
            assert tc.post(f"/api/me/todo/{other_todo}/done", headers=u_hdr).status_code == 404
            assert tc.post(f"/api/me/todo/{todo_id}/done", headers=u_hdr).json()["ok"] is True
            assert tc.delete("/api/me/fact/0", headers=u_hdr).json()["ok"] is True

            # Non-VIP user blocked from selecting VIP model
            assert tc.post("/api/me/model", headers=u_hdr, json={"profile_id": p_secret["id"]}).status_code == 403

            # 3. Owner session accesses Web Admin Dashboard
            o_ses = tc.post("/api/session", json={"initData": _signed_init_data(owner_uid, "Owner")}).json()
            assert o_ses["ok"] is True and o_ses["user"]["is_owner"] is True
            o_hdr = {"Authorization": f"Bearer {o_ses['token']}"}

            ov = tc.get("/api/admin/overview", headers=o_hdr).json()
            assert ov["ok"] is True
            # Raw API key MUST NEVER appear anywhere in admin overview JSON!
            assert "sk-never-leak-99999" not in json.dumps(ov)
            assert ov["llm"]["profiles"][0]["masked_key"] == "sk-n•••9999"

            # Owner creates a 7-day VIP code via web admin, then regular user redeems it in Mini App!
            code_res = tc.post("/api/admin/shop/code", headers=o_hdr, json={"days": 7, "max_uses": 1}).json()
            assert code_res["ok"] is True and code_res["code"].startswith("LBOT-")
            redeem_res = tc.post("/api/me/redeem", headers=u_hdr, json={"code": code_res["code"]}).json()
            assert redeem_res["ok"] is True
            assert pc.is_vip(user_uid) is True

            # Now user IS VIP and CAN select the VIP model!
            assert tc.post("/api/me/model", headers=u_hdr, json={"profile_id": p_secret["id"]}).json()["ok"] is True

            # Owner toggles maintenance on & back off cleanly
            m1 = tc.post("/api/admin/maintenance", headers=o_hdr, json={}).json()
            assert m1["ok"] is True and m1["maintenance"] is True
            m2 = tc.post("/api/admin/maintenance", headers=o_hdr, json={}).json()
            assert m2["ok"] is True and m2["maintenance"] is False

            repo.delete_redeem_code(code_res["code"])
    finally:
        ps.delete_setting(llm_prof.PROFILES_KEY)
        ps.delete_setting(f"persona.user.{user_uid}")
        llm_prof.set_user_model_profile_id(user_uid, None)
        pc.set_vip(user_uid, False)
        ps.set_setting("maintenance.enabled", "0")


def test_group_add_vip_reward_idempotent():
    from services import growth as g
    from services import panel_controls as pc
    from services import panel_settings as ps

    gid = -1009988776655
    uid = 9994411
    key = f"ref.grp_reward.{gid}"
    try:
        ps.delete_setting(key)
        pc.set_vip(uid, False)
        # Too few members -> no reward
        r_small = g.process_group_add_reward(gid, uid, 12)
        assert r_small is None
        assert pc.is_vip(uid) is False

        # >= 20 members -> grants 3-day VIP
        r_ok = g.process_group_add_reward(gid, uid, 25)
        assert r_ok is not None
        assert r_ok["vip_days"] == g.GROUP_ADD_VIP_DAYS
        assert pc.is_vip(uid) is True

        # Re-adding same group does NOT double-grant
        r_dup = g.process_group_add_reward(gid, uid, 50)
        assert r_dup is None
    finally:
        ps.delete_setting(key)
        pc.set_vip(uid, False)


def test_group_room_invite_card_and_badges():
    from types import SimpleNamespace
    from unittest.mock import patch
    from db import repo
    from games.hub import Room, Seat
    from games.store import ArenaStore
    from services import arena_announce as aa

    room = Room(
        id="rm-inv-1",
        code="INV42",
        game="hokm",
        seats_count=4,
        options={"mode": 4, "target": 7},
        scope="g-100777888999",
        host_id=501,
        public=True,
        seats=[
            Seat(seat=0, user_id=501, name="Ali", bot=False, connected=True, rating=1250),
            None,
            None,
            None,
        ],
        status="waiting",
    )

    sent = []
    edited = []

    def fake_send(chat_id, text, **kwargs):
        sent.append((chat_id, text, kwargs))
        return SimpleNamespace(message_id=9001)

    def fake_edit(text, chat_id=None, message_id=None, **kwargs):
        edited.append((chat_id, message_id, text, kwargs))

    with patch("bots.bot.send_message", side_effect=fake_send), \
         patch("bots.bot.edit_message_text", side_effect=fake_edit), \
         patch("bots.get_bot_identity", return_value=(123, "LTestBot")):
        aa.announce_group_room_invite(room)
        deadline = time.time() + 2.0
        while (not sent or room.invite_msg_id is None or not repo.is_bot_media_message(-100777888999, 9001)) and time.time() < deadline:
            time.sleep(0.02)

        assert len(sent) == 1
        assert sent[0][0] == -100777888999
        assert "INV42" in sent[0][1]
        assert room.invite_msg_id == 9001
        assert repo.is_bot_media_message(-100777888999, 9001) is True

        # Transition to playing -> edits invite card to started state
        room.status = "playing"
        aa.update_group_room_invite(room)
        deadline = time.time() + 2.0
        while not edited and time.time() < deadline:
            time.sleep(0.02)
        assert len(edited) == 1
        assert "مسابقه شروع شد" in edited[0][2]

    # Badges in ArenaStore.player_profile
    import tempfile
    import os
    with tempfile.TemporaryDirectory() as td:
        store = ArenaStore(os.path.join(td, "arena.db"))
        for idx in range(3):
            store.record_match(
                room_id=f"rm-badge-{idx}",
                game="hokm",
                scope="global",
                rated=True,
                seats=[
                    {"seat": 0, "user_id": 777, "name": "Hero", "bot": False},
                    {"seat": 1, "user_id": 888, "name": "Rival", "bot": False},
                ],
                winner_seats=[0],
                draw=False,
                reason="score",
                summary="برد",
                duration_s=45,
            )
        prof = store.player_profile(777)
        badge_ids = {b["id"] for b in prof["badges"]}
        assert "first_game" in badge_ids
        assert "streak3" in badge_ids


def test_web_admin_fsub_broadcast_and_cost_estimate():
    from unittest.mock import patch
    from fastapi.testclient import TestClient
    from services import llm_profiles as llm_prof
    from services import panel_controls as pc
    from services import panel_settings as ps
    from realtime.app import create_app

    # Cost estimate sanity check
    usd = llm_prof.estimate_usage_usd(1_000_000, 1_000_000)
    assert usd > 0

    owner_uid = 777001
    user_uid = 888002
    app = create_app(bot_token=TEST_BOT_TOKEN)
    tc = TestClient(app)

    saved_fsub_en = pc.fsub_enabled()
    saved_fsub_sc = pc.fsub_scope()
    saved_fsub_ch = list(pc.get_fsub_channels())

    try:
        pc.set_fsub_enabled(False)
        ps.set_setting("fsub.channels", "[]")
        with patch("handlers.shared.OWNER_ID", owner_uid), patch("config.OWNER_ID", owner_uid):
            u_ses = tc.post("/api/session", json={"initData": _signed_init_data(user_uid, "User")}).json()
            u_hdr = {"Authorization": f"Bearer {u_ses['token']}"}
            o_ses = tc.post("/api/session", json={"initData": _signed_init_data(owner_uid, "Owner")}).json()
            o_hdr = {"Authorization": f"Bearer {o_ses['token']}"}

            # Non-owner strictly forbidden from fsub and broadcast
            assert tc.post("/api/admin/fsub/toggle", headers=u_hdr, json={}).status_code == 403
            assert tc.post("/api/admin/broadcast", headers=u_hdr, json={"target": "users", "text": "hi"}).status_code == 403

            # Owner cannot enable fsub with 0 channels
            assert tc.post("/api/admin/fsub/toggle", headers=o_hdr, json={}).status_code == 400

            # Owner adds channel, toggles ON, toggles scope, verifies overview, removes channel
            with patch(
                "services.panel_controls.verify_channel_for_fsub",
                return_value={"chat_id": "@TestChan", "title": "Test Channel", "url": "https://t.me/TestChan"},
            ):
                add_r = tc.post("/api/admin/fsub/add", headers=o_hdr, json={"channel": "@TestChan"}).json()
                assert add_r["ok"] is True

            assert tc.post("/api/admin/fsub/toggle", headers=o_hdr, json={}).json()["enabled"] is True
            assert tc.post("/api/admin/fsub/scope", headers=o_hdr, json={}).json()["ok"] is True

            ov = tc.get("/api/admin/overview", headers=o_hdr).json()
            assert ov["fsub"]["enabled"] is True
            assert len(ov["fsub"]["channels"]) == 1
            assert "est_usd_today" in ov["usage"]
            assert "est_usd_window" in ov["usage"]

            rem_r = tc.post("/api/admin/fsub/remove", headers=o_hdr, json={"index": 0}).json()
            assert rem_r["ok"] is True
            # Auto-disabled when last channel removed
            assert pc.fsub_enabled() is False

            # Owner broadcast dispatches cleanly
            sent_bc = []
            with patch("db.fetch_all_user_ids", return_value=[111, 222]), \
                 patch("bots.bot.send_message", side_effect=lambda cid, txt: sent_bc.append((cid, txt))):
                bc_r = tc.post("/api/admin/broadcast", headers=o_hdr, json={"target": "users", "text": "سلام به همه!"}).json()
                assert bc_r["ok"] is True
                assert bc_r["total"] == 2
                deadline = time.time() + 2.0
                while len(sent_bc) < 2 and time.time() < deadline:
                    time.sleep(0.02)
                assert len(sent_bc) == 2
    finally:
        ps.set_setting("fsub.channels", json.dumps(saved_fsub_ch))
        pc.set_fsub_enabled(saved_fsub_en)
        pc.set_fsub_scope(saved_fsub_sc)

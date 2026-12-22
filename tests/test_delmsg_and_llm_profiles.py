"""Tests for:
1. Delete message by Telegram link (Bot L -> Bot Light -> Pyrogram Userbot fallback) + panel UI.
2. Runtime LLM Endpoint & Model profile manager (ai.AgnesClient hot-swap, persistence,
   owner-only security, 3-step wizard with API-key message auto-deletion).
"""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from ai import agnes, agnes_decision, agnes_vision
from handlers import panel as panel_mod
from handlers import panel_ext as panel_ext_mod
from handlers import shared as shared_mod
from services import llm_profiles as llm_prof
from services import media as media_svc
from services import panel_controls as pc
from services import panel_settings as ps
from sessions import (
    PANEL_DELMSG_LINK,
    PANEL_LLM_ADD_ENDPOINT,
    PANEL_LLM_ADD_KEY,
    PANEL_LLM_ADD_MODEL,
    PANEL_LLM_PICKER_SEARCH,
    _llm_model_pickers,
    _panel_input_sessions,
)


def _ns(**kw):
    return SimpleNamespace(**kw)


@pytest.fixture(autouse=True)
def _clean_llm_state():
    ps.delete_setting(llm_prof.PROFILES_KEY)
    ps.delete_setting(llm_prof.ACTIVE_CHAT_KEY)
    ps.delete_setting(llm_prof.ACTIVE_DECISION_KEY)
    ps.delete_setting(llm_prof.ACTIVE_VISION_KEY)
    agnes.reset_to_default()
    agnes_decision.reset_to_default()
    agnes_vision.reset_to_default()
    yield
    ps.delete_setting(llm_prof.PROFILES_KEY)
    ps.delete_setting(llm_prof.ACTIVE_CHAT_KEY)
    ps.delete_setting(llm_prof.ACTIVE_DECISION_KEY)
    ps.delete_setting(llm_prof.ACTIVE_VISION_KEY)
    agnes.reset_to_default()
    agnes_decision.reset_to_default()
    agnes_vision.reset_to_default()


# ============================================================
# 1. Delete Message by Link
# ============================================================
@pytest.mark.parametrize(
    "raw,expected",
    [
        ("https://t.me/c/1234567890/456", (-1001234567890, 456)),
        ("https://t.me/c/1234567890/99/456?single", (-1001234567890, 456)),
        ("t.me/c/987654/12", (-100987654, 12)),
        ("https://t.me/MyTestGroup/789", ("@MyTestGroup", 789)),
        ("https://telegram.me/MyTestGroup/5/789?thread=5", ("@MyTestGroup", 789)),
        ("-1001234567890 456", (-1001234567890, 456)),
        ("@MyTestGroup 321", ("@MyTestGroup", 321)),
        ("https://t.me/joinchat/12345", None),
        ("https://t.me/c/123/0", None),
        ("not a link at all", None),
    ],
)
def test_parse_telegram_message_link(raw, expected):
    assert pc.parse_telegram_message_link(raw) == expected


def test_delete_message_by_link_fallback_chain(monkeypatch):
    class _FailBot:
        def __init__(self, err="Forbidden: bot is not a member of the supergroup chat"):
            self.err = err

        def delete_message(self, chat_id, msg_id):
            raise RuntimeError(self.err)

    class _OkBot:
        def __init__(self):
            self.deleted = []

        def delete_message(self, chat_id, msg_id):
            self.deleted.append((chat_id, msg_id))
            return True

    # 1. Succeeds on main bot L
    ok_l = _OkBot()
    res1 = pc.delete_message_by_link("https://t.me/c/111222333/44", ok_l, None)
    assert res1["ok"] is True and res1["via"] == "bot_l"
    assert ok_l.deleted == [(-100111222333, 44)]

    # 2. Main bot fails -> succeeds on Light bot
    ok_light = _OkBot()
    res2 = pc.delete_message_by_link("https://t.me/publicgrp/55", _FailBot(), ok_light)
    assert res2["ok"] is True and res2["via"] == "bot_light"
    assert ok_light.deleted == [("@publicgrp", 55)]

    # 3. Both bots fail (not a member!) -> falls back to Pyrogram userbot
    ub_calls = []
    monkeypatch.setattr(media_svc, "userbot_available", lambda: True)
    monkeypatch.setattr(
        media_svc,
        "delete_message_via_userbot",
        lambda chat_ref, mid: (ub_calls.append((chat_ref, mid)), (True, ""))[1],
    )
    res3 = pc.delete_message_by_link("https://t.me/c/999888777/66", _FailBot(), _FailBot())
    assert res3["ok"] is True and res3["via"] == "userbot"
    assert ub_calls == [(-100999888777, 66)]

    # 4. All fail + userbot unavailable -> friendly Persian diagnostic
    monkeypatch.setattr(media_svc, "userbot_available", lambda: False)
    res4 = pc.delete_message_by_link("https://t.me/c/999888777/66", _FailBot(), None)
    assert res4["ok"] is False
    assert "یوزربات" in res4["error"]


# ============================================================
# 2. LLM Endpoint & Model Profiles + Hot-Swap
# ============================================================
def test_llm_normalize_and_mask():
    assert llm_prof.normalize_endpoint("https://openrouter.ai/api/v1/") == "https://openrouter.ai/api/v1"
    assert (
        llm_prof.normalize_endpoint("https://api.openai.com/v1/chat/completions")
        == "https://api.openai.com/v1"
    )
    with pytest.raises(ValueError):
        llm_prof.normalize_endpoint("ftp://bad.example.com")
    with pytest.raises(ValueError):
        llm_prof.normalize_endpoint("https://bad url.com/v1")

    assert llm_prof.mask_api_key("sk-or-v1-1234567890abcdef") == "sk-o•••cdef"
    assert llm_prof.mask_api_key("short") == "••••"
    assert llm_prof.mask_api_key("") == "بدون کلید"


def test_llm_profiles_crud_switch_and_client_requests(monkeypatch):
    p1 = llm_prof.add_profile(
        "https://openrouter.ai/api/v1/chat/completions",
        "sk-or-secret-9999",
        "کلود | anthropic/claude-3.7-sonnet",
    )
    assert p1["endpoint"] == "https://openrouter.ai/api/v1"
    assert p1["model"] == "anthropic/claude-3.7-sonnet"
    assert p1["name"] == "کلود"

    p2 = llm_prof.add_profile("http://localhost:11434/v1", "-", "llama3.3")
    assert p2["api_key"] == ""

    # Switch main chat to p1 and verify AgnesClient actually sends to p1
    llm_prof.switch_profile("chat", p1["id"])
    captured = {}

    class _Resp:
        status_code = 200
        encoding = "utf-8"

        def json(self):
            return {"choices": [{"message": {"content": "hello from p1"}}]}

    def _fake_post(url, json=None, headers=None, timeout=None, **kw):
        captured["url"] = url
        captured["model"] = json["model"]
        captured["headers"] = headers
        return _Resp()

    monkeypatch.setattr(agnes.session, "post", _fake_post)
    out = agnes.generate([{"role": "user", "content": "hi"}])
    assert out == "hello from p1"
    assert captured["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert captured["model"] == "anthropic/claude-3.7-sonnet"
    assert captured["headers"]["Authorization"] == "Bearer sk-or-secret-9999"

    # Switch to keyless p2 (Ollama) -> no Authorization header
    llm_prof.switch_profile("chat", p2["id"])
    agnes.generate([{"role": "user", "content": "hi"}])
    assert captured["url"] == "http://localhost:11434/v1/chat/completions"
    assert captured["model"] == "llama3.3"
    assert "Authorization" not in captured["headers"]

    # Simulate restart: reset client in RAM, then reapply_runtime_settings()
    agnes.reset_to_default()
    assert agnes.chat_model != "llama3.3"
    ps.reapply_runtime_settings()
    assert agnes.chat_model == "llama3.3"
    assert agnes.chat_base == "http://localhost:11434/v1"

    # Deleting active profile cleanly resets client back to .env default
    default_model = agnes._default_chat_model
    llm_prof.delete_profile(p2["id"])
    assert agnes.chat_model == default_model
    assert llm_prof.get_active_ids()["chat"] == ""


def test_llm_test_profile_probe(monkeypatch):
    p = llm_prof.add_profile("https://api.example.com/v1", "sk-test-12345678", "gpt-4o-mini")

    class _OkResp:
        status_code = 200
        encoding = "utf-8"

        def json(self):
            return {"choices": [{"message": {"content": "OK"}}]}

    monkeypatch.setattr(llm_prof.HTTP, "post", lambda *a, **k: _OkResp())
    res = llm_prof.test_profile(p["id"])
    assert res["ok"] is True
    assert res["status"] == 200
    assert res["reply"] == "OK"


# ============================================================
# 3. Panel UI & Security (Delete Link + 3-Step LLM Wizard)
# ============================================================
def test_panel_ext_delmsg_and_llm_wizard_security(monkeypatch):
    owner_uid = 880001
    admin_uid = 880002
    stranger_uid = 880003

    monkeypatch.setattr(config, "OWNER_ID", owner_uid)
    monkeypatch.setattr(shared_mod, "OWNER_ID", owner_uid)
    monkeypatch.setattr(shared_mod, "ADMIN_IDS", {owner_uid, admin_uid})
    monkeypatch.setattr(panel_mod, "is_admin", lambda u: u in {owner_uid, admin_uid})
    monkeypatch.setattr(panel_ext_mod, "is_admin", lambda u: u in {owner_uid, admin_uid})
    monkeypatch.setattr(panel_ext_mod, "is_owner", lambda u: u == owner_uid)

    ext_handler = None
    for h in panel_mod.bot.callback_query_handlers:
        if h["function"].__name__ == "handle_panel_ext":
            ext_handler = h["function"]
            break
    assert ext_handler is not None

    edits = []
    acks = []
    sent_msgs = []
    deleted_msgs = []

    class _FakeBot:
        def edit_message_text(self, text, **kw):
            edits.append((text, kw.get("reply_markup")))

        def answer_callback_query(self, cid, text=None, **kw):
            acks.append((cid, text, kw.get("show_alert", False)))

        def send_message(self, chat_id, text, **kw):
            sent_msgs.append((chat_id, text))
            return _ns(message_id=101)

        def reply_to(self, message, text, **kw):
            sent_msgs.append((message.chat.id, text))
            return _ns(message_id=102)

        def delete_message(self, chat_id, msg_id):
            deleted_msgs.append((chat_id, msg_id))
            return True

    fake_bot = _FakeBot()
    monkeypatch.setattr(panel_ext_mod, "bot", fake_bot)
    monkeypatch.setattr(panel_mod, "bot", fake_bot)
    # Keep hermetic: simulate endpoint without /models so manual Step 3 is exercised here
    monkeypatch.setattr(
        llm_prof, "discover_accessible_models",
        lambda ep, key="": {"ok": False, "auth_error": False, "status": 404, "models": [], "all_models": [], "total_raw": 0, "error": "404"},
    )

    def _call(uid, data):
        return _ns(
            id="cb_x",
            data=data,
            from_user=_ns(id=uid),
            message=_ns(chat=_ns(id=uid, type="private"), message_id=20),
        )

    # 1. Stranger is silently rejected
    ext_handler(_call(stranger_uid, "pnl_x_llm"))
    assert edits == []

    # 2. Secondary admin is BLOCKED from LLM manager (owner-only!)
    ext_handler(_call(admin_uid, "pnl_x_llm"))
    assert edits == []
    assert any("مالک" in (a[1] or "") for a in acks)

    # 3. Secondary admin CAN use Delete Message by Link
    ext_handler(_call(admin_uid, "pnl_x_delmsg"))
    sess_del = _panel_input_sessions.pop(admin_uid)
    assert sess_del["state"] == PANEL_DELMSG_LINK
    del_msg = _ns(
        from_user=_ns(id=admin_uid),
        chat=_ns(id=admin_uid, type="private"),
        message_id=500,
        text="https://t.me/c/123456/77\nhttps://t.me/publicgrp/88",
    )
    assert panel_ext_mod.handle_ext_text_input(del_msg, sess_del) is True
    assert (-100123456, 77) in deleted_msgs
    assert ("@publicgrp", 88) in deleted_msgs

    # 4. Owner runs full 3-step LLM Add Wizard: endpoint -> API key (deleted!) -> model
    ext_handler(_call(owner_uid, "pnl_x_llm_add"))
    s1 = _panel_input_sessions.pop(owner_uid)
    assert s1["state"] == PANEL_LLM_ADD_ENDPOINT

    m1 = _ns(from_user=_ns(id=owner_uid), chat=_ns(id=owner_uid, type="private"), message_id=601,
             text="https://api.deepseek.com/v1")
    assert panel_ext_mod.handle_ext_text_input(m1, s1) is True
    s2 = _panel_input_sessions.pop(owner_uid)
    assert s2["state"] == PANEL_LLM_ADD_KEY
    assert s2["endpoint"] == "https://api.deepseek.com/v1"

    m2 = _ns(from_user=_ns(id=owner_uid), chat=_ns(id=owner_uid, type="private"), message_id=602,
             text="sk-deepseek-supersecret-9988")
    assert panel_ext_mod.handle_ext_text_input(m2, s2) is True
    # Raw API key message MUST be auto-deleted from chat history!
    assert (owner_uid, 602) in deleted_msgs
    # Ensure full key never appears in sent confirmation text
    assert all("sk-deepseek-supersecret-9988" not in txt for _cid, txt in sent_msgs)

    s3 = _panel_input_sessions.pop(owner_uid)
    assert s3["state"] == PANEL_LLM_ADD_MODEL

    m3 = _ns(from_user=_ns(id=owner_uid), chat=_ns(id=owner_uid, type="private"), message_id=603,
             text="deepseek-chat")
    assert panel_ext_mod.handle_ext_text_input(m3, s3) is True

    profiles = llm_prof.list_profiles()
    assert len(profiles) == 1
    pid = profiles[0]["id"]
    assert profiles[0]["model"] == "deepseek-chat"

    # 5. Owner switches active model via callback
    ext_handler(_call(owner_uid, f"pnl_x_llm_use_{pid}"))
    assert agnes.chat_model == "deepseek-chat"
    assert agnes.chat_base == "https://api.deepseek.com/v1"

    # 6. Owner clones endpoint to add a second model directly (skips endpoint & key steps!)
    ext_handler(_call(owner_uid, f"pnl_x_llm_clone_{pid}"))
    s_clone = _panel_input_sessions.pop(owner_uid)
    assert s_clone["state"] == PANEL_LLM_ADD_MODEL
    assert s_clone["endpoint"] == "https://api.deepseek.com/v1"
    assert s_clone["api_key"] == "sk-deepseek-supersecret-9988"

    # 7. Owner resets back to .env default
    ext_handler(_call(owner_uid, "pnl_x_llm_rst_chat"))
    assert llm_prof.get_active_ids()["chat"] == ""
    assert agnes.chat_model == agnes._default_chat_model


def test_system_prompt_reflects_live_active_model():
    from services.memory import build_context, build_context_light

    default_model = agnes.get_active_config()["chat_model"]
    ctx_l = build_context("test_model_prompt_l")
    ctx_light = build_context_light("test_model_prompt_light")

    for ctx in (ctx_l, ctx_light):
        sys_text = ctx[0]["content"]
        assert "Agnes-2.0-Flash" not in sys_text
        assert f'underlying model is "{default_model}"' in sys_text
        assert "{ACTIVE_MODEL}" not in sys_text

    # Switch active model at runtime -> system prompt must immediately report the new model
    p = llm_prof.add_profile("https://openrouter.ai/api/v1", "sk-test-1234", "anthropic/claude-3.7-sonnet")
    llm_prof.switch_profile("chat", p["id"])
    ctx_switched = build_context("test_model_prompt_l")
    ctx_light_switched = build_context_light("test_model_prompt_light")
    assert 'underlying model is "anthropic/claude-3.7-sonnet"' in ctx_switched[0]["content"]
    assert 'underlying model is "anthropic/claude-3.7-sonnet"' in ctx_light_switched[0]["content"]


def test_admin_is_completely_exempt_from_spam_and_rate_limits(monkeypatch):
    from handlers import chat as chat_mod
    from handlers import surfaces as surfaces_mod
    from services import streaming as streaming_mod

    admin_uid = 777001
    monkeypatch.setattr(config, "OWNER_ID", admin_uid)
    monkeypatch.setattr(shared_mod, "OWNER_ID", admin_uid)
    monkeypatch.setattr(shared_mod, "ADMIN_IDS", {admin_uid})
    monkeypatch.setattr(chat_mod, "is_admin", lambda u: u == admin_uid)
    monkeypatch.setattr(surfaces_mod, "is_admin", lambda u: u == admin_uid)

    # 1. Rapid spam bursts in chat must never trigger spam_tracker for admin
    spam_calls = []
    monkeypatch.setattr(chat_mod.spam_tracker, "check", lambda key: (spam_calls.append(key), ("warn", None))[1])
    monkeypatch.setattr(chat_mod, "should_respond", lambda m: True)
    monkeypatch.setattr(chat_mod, "_is_ignored_bot_reply", lambda *a, **k: False)
    monkeypatch.setattr(chat_mod, "get_bot_identity", lambda: {"id": 999, "username": "lbot"})
    monkeypatch.setattr(chat_mod.ps, "feature_gate_message", lambda *a, **k: False)  # stop cleanly right after spam check

    for i in range(6):
        msg = _ns(
            from_user=_ns(id=admin_uid, first_name="Owner"),
            chat=_ns(id=admin_uid, type="private"),
            content_type="text",
            text=f"پیام سریع {i}",
            caption=None,
            reply_to_message=None,
            message_id=100 + i,
        )
        chat_mod.handle_all_messages(msg)
    assert spam_calls == [], "Admin must never hit spam_tracker"

    # 2. rate_limited_reply always allows admin even when rate_limiter denies everyone
    monkeypatch.setattr(streaming_mod.rate_limiter, "allow", lambda *a, **k: (False, "user"))
    admin_msg = _ns(from_user=_ns(id=admin_uid), chat=_ns(id=admin_uid, type="private"))
    assert streaming_mod.rate_limited_reply(admin_msg, "chat") is True
    assert streaming_mod.rate_limited_reply(admin_msg, "pic") is True

    # 3. Guest mode never rate-limits admin even when rate_limiter denies everyone
    monkeypatch.setattr(surfaces_mod.rate_limiter, "allow", lambda *a, **k: (False, "user"))
    monkeypatch.setattr(surfaces_mod, "_feature_allows_surface", lambda *a, **k: True)
    monkeypatch.setattr(surfaces_mod, "maybe_web_search", lambda *a, **k: "")
    monkeypatch.setattr(surfaces_mod, "build_context", lambda mid: [{"role": "user", "content": "hi"}])
    monkeypatch.setattr(surfaces_mod.repo, "save_message", lambda *a, **k: None)
    monkeypatch.setattr(surfaces_mod.agnes, "generate", lambda *a, **k: "ok")
    guest_answers = []
    fake_bot = _ns(answer_guest_query=lambda qid, res: guest_answers.append(res.input_message_content.message_text))
    gmsg = _ns(
        chat=_ns(id=-100555, type="supergroup"),
        from_user=_ns(id=admin_uid),
        text="@lbot تست سریع",
        caption=None,
        guest_query_id="gq_admin_1",
        reply_to_message=None,
    )
    surfaces_mod._handle_guest_message_generic(fake_bot, gmsg, is_light=False)
    assert guest_answers == ["ok"]


# ============================================================
# 4. Accessible Model Discovery, Paginated Picker & Decision/Final Role Split
# ============================================================
def test_discover_accessible_models_filters_denied_and_utility(monkeypatch):
    class _ModelsResp:
        status_code = 200
        encoding = "utf-8"

        def json(self):
            return {
                "data": [
                    {"id": "gpt-4o", "available": True},
                    {"id": "claude-3.7-sonnet", "permission": [{"allow_sampling": True}]},
                    {"id": "locked-model", "available": False},
                    {"id": "no-perm-model", "permission": [{"allow_sampling": False}]},
                    {"id": "deprecated-model", "deprecated": True},
                    {"id": "text-embedding-3-large"},
                    {"id": "whisper-1"},
                    {"id": "tts-1-hd"},
                ]
            }

    seen_auth = []

    def _fake_get(url, headers=None, timeout=None):
        seen_auth.append((url, (headers or {}).get("Authorization")))
        return _ModelsResp()

    monkeypatch.setattr(llm_prof.HTTP, "get", _fake_get)
    res = llm_prof.discover_accessible_models("https://api.example.com/v1/", "sk-secret-key")
    assert res["ok"] is True
    assert res["auth_error"] is False
    assert seen_auth == [("https://api.example.com/v1/models", "Bearer sk-secret-key")]
    assert res["models"] == ["claude-3.7-sonnet", "gpt-4o"]
    assert "locked-model" not in res["all_models"]
    assert "no-perm-model" not in res["all_models"]
    assert "deprecated-model" not in res["all_models"]
    assert "text-embedding-3-large" in res["all_models"]

    # 401 -> auth_error=True
    class _UnauthResp:
        status_code = 401
        encoding = "utf-8"

    monkeypatch.setattr(llm_prof.HTTP, "get", lambda *a, **k: _UnauthResp())
    res_bad = llm_prof.discover_accessible_models("https://api.example.com/v1", "sk-bad")
    assert res_bad["ok"] is False and res_bad["auth_error"] is True
    assert "sk-bad" not in res_bad["error"]


def test_probe_models_access_classifies_ok_denied_transient(monkeypatch):
    class _R:
        def __init__(self, code, text=""):
            self.status_code = code
            self.text = text

    def _fake_post(url, json=None, headers=None, timeout=None):
        m = json["model"]
        if m == "m-ok":
            return _R(200)
        if m == "m-denied":
            return _R(403, "no access")
        if m == "m-rate":
            return _R(429, "slow down")
        return _R(404, "not found")

    monkeypatch.setattr(llm_prof.HTTP, "post", _fake_post)
    out = llm_prof.probe_models_access(
        "https://api.example.com/v1", "sk-123", ["m-ok", "m-denied", "m-rate", "m-missing"]
    )
    assert out == {"m-ok": "ok", "m-denied": "denied", "m-rate": "transient", "m-missing": "denied"}


def test_paginated_model_picker_search_probe_and_selection(monkeypatch):
    import time as _time

    owner_uid = 881001
    monkeypatch.setattr(config, "OWNER_ID", owner_uid)
    monkeypatch.setattr(shared_mod, "OWNER_ID", owner_uid)
    monkeypatch.setattr(shared_mod, "ADMIN_IDS", {owner_uid})
    monkeypatch.setattr(panel_mod, "is_admin", lambda u: u == owner_uid)
    monkeypatch.setattr(panel_ext_mod, "is_admin", lambda u: u == owner_uid)
    monkeypatch.setattr(panel_ext_mod, "is_owner", lambda u: u == owner_uid)

    ext_handler = next(
        h["function"] for h in panel_mod.bot.callback_query_handlers
        if h["function"].__name__ == "handle_panel_ext"
    )

    sent = []
    edits = []
    deleted = []

    class _FakeBot:
        def send_message(self, chat_id, text, **kw):
            sent.append((text, kw.get("reply_markup")))
            return _ns(message_id=201)

        def edit_message_text(self, text, **kw):
            edits.append((text, kw.get("reply_markup")))

        def answer_callback_query(self, cid, text=None, **kw):
            pass

        def delete_message(self, chat_id, msg_id):
            deleted.append((chat_id, msg_id))

        def reply_to(self, msg, text, **kw):
            sent.append((text, kw.get("reply_markup")))
            return _ns(message_id=202)

    fb = _FakeBot()
    monkeypatch.setattr(panel_ext_mod, "bot", fb)
    monkeypatch.setattr(panel_mod, "bot", fb)

    fake_models = [f"provider/model-{i:02d}" for i in range(1, 13)] + ["google/gemini-2.5-flash"]
    monkeypatch.setattr(
        llm_prof, "discover_accessible_models",
        lambda ep, key="": {
            "ok": True, "auth_error": False, "status": 200,
            "models": fake_models, "all_models": fake_models + ["text-embedding-3"],
            "total_raw": len(fake_models) + 1, "error": "",
        },
    )

    def _call(data):
        return _ns(
            id="cb_pk", data=data, from_user=_ns(id=owner_uid),
            message=_ns(chat=_ns(id=owner_uid, type="private"), message_id=201),
        )

    # Step 2: Owner submits API key -> auto-discovers 13 models and renders page 1 (8 models + Next)
    s2 = {"state": PANEL_LLM_ADD_KEY, "endpoint": "https://openrouter.ai/api/v1"}
    m2 = _ns(from_user=_ns(id=owner_uid), chat=_ns(id=owner_uid, type="private"), message_id=700, text="sk-or-live-secret")
    assert panel_ext_mod.handle_ext_text_input(m2, s2) is True
    assert (owner_uid, 700) in deleted
    assert len(sent) == 1
    first_text, first_kb = sent[-1]
    assert "۱۳" in first_text  # 13 models in Persian digits
    cbs_p1 = [b.callback_data for row in first_kb.keyboard for b in row]
    pick_cbs_p1 = [c for c in cbs_p1 if c.startswith("pnl_x_llm_pk_")]
    assert len(pick_cbs_p1) == 8  # page size 8
    next_cb = next(c for c in cbs_p1 if c.startswith("pnl_x_llm_pg_") and c.endswith("_1"))
    tok = next_cb.split("_")[4]

    # Navigate to page 2 -> remaining 5 models + Prev button
    ext_handler(_call(next_cb))
    p2_text, p2_kb = edits[-1]
    cbs_p2 = [b.callback_data for row in p2_kb.keyboard for b in row]
    pick_cbs_p2 = [c for c in cbs_p2 if c.startswith("pnl_x_llm_pk_")]
    assert len(pick_cbs_p2) == 5
    assert any(c.startswith(f"pnl_x_llm_pg_{tok}_0") for c in cbs_p2)

    # Search filter -> narrows down to just gemini
    ext_handler(_call(f"pnl_x_llm_ps_{tok}"))
    s_search = _panel_input_sessions.pop(owner_uid)
    assert s_search["state"] == PANEL_LLM_PICKER_SEARCH
    m_q = _ns(from_user=_ns(id=owner_uid), chat=_ns(id=owner_uid, type="private"), message_id=701, text="gemini")
    assert panel_ext_mod.handle_ext_text_input(m_q, s_search) is True
    filt_text, filt_kb = sent[-1]
    assert "gemini" in filt_text
    filt_picks = [b.callback_data for row in filt_kb.keyboard for b in row if b.callback_data.startswith("pnl_x_llm_pk_")]
    assert len(filt_picks) == 1

    # Tap the model -> saves profile & shows both Final-Response and Decision-Maker assign buttons!
    ext_handler(_call(filt_picks[0]))
    saved_text, saved_kb = edits[-1]
    assert "google/gemini-2.5-flash" in saved_text
    saved_cbs = [b.callback_data for row in saved_kb.keyboard for b in row]
    dec_cb = next(c for c in saved_cbs if c.startswith("pnl_x_llm_dec_"))
    use_cb = next(c for c in saved_cbs if c.startswith("pnl_x_llm_use_"))
    assert dec_cb and use_cb

    # Activate as Decision / Action model via callback
    ext_handler(_call(dec_cb))
    assert agnes_decision.chat_model == "google/gemini-2.5-flash"
    assert llm_prof.get_active_ids()["decision"] == dec_cb[len("pnl_x_llm_dec_"):]

    # Live page probe hides denied models cleanly
    ext_handler(_call(f"pnl_x_llm_pc_{tok}"))  # clear filter
    monkeypatch.setattr(
        llm_prof, "probe_models_access",
        lambda ep, key, batch: {m: ("denied" if m.endswith("01") else "ok") for m in batch},
    )
    before_edits = len(edits)
    ext_handler(_call(f"pnl_x_llm_pv_{tok}_0"))
    deadline = _time.time() + 2.0
    while len(edits) == before_edits and _time.time() < deadline:
        _time.sleep(0.02)
    assert len(edits) > before_edits
    probed_text, _probed_kb = edits[-1]
    assert "بدون دسترسی" in probed_text
    assert "provider/model-01" not in panel_ext_mod._picker_filtered_models(_llm_model_pickers.get(tok))


def test_decision_and_final_response_models_route_independently(monkeypatch):
    from services import search as search_mod
    from services import url_inspector as url_mod

    p_final = llm_prof.add_profile("https://final.example.com/v1", "sk-final", "claude-sonnet-4")
    p_dec = llm_prof.add_profile("https://fast.example.com/v1", "sk-fast", "gemini-2.5-flash-lite")

    llm_prof.switch_profile("chat", p_final["id"])
    llm_prof.switch_profile("decision", p_dec["id"])

    assert agnes.chat_model == "claude-sonnet-4"
    assert agnes_decision.chat_model == "gemini-2.5-flash-lite"
    assert llm_prof.resolve_decision_client() is agnes_decision

    # Verify decide_web_search and GitHub file selector actually invoke agnes_decision (NOT agnes)!
    dec_calls = []
    final_calls = []
    monkeypatch.setattr(agnes_decision, "generate", lambda msgs: (dec_calls.append(msgs), '{"search": true, "query": "test"}')[1])
    monkeypatch.setattr(agnes, "generate", lambda msgs: (final_calls.append(msgs), "final")[1])
    monkeypatch.setattr(search_mod, "TAVILY_API_KEY", "tvly-test")

    should, q = search_mod.decide_web_search("قیمت طلا امروز چنده؟")
    assert should is True and q == "test"
    assert len(dec_calls) == 1 and final_calls == []

    monkeypatch.setattr(agnes_decision, "generate", lambda msgs: (dec_calls.append(msgs), '{"files": ["app.py"]}')[1])
    picked = url_mod._select_github_files_to_read("o", "r", "how does auth work", ["app.py", "README.md"], "readme")
    assert picked == ["app.py"]
    assert len(dec_calls) == 2 and final_calls == []

    # Restart persistence restores BOTH independently
    agnes.reset_to_default()
    agnes_decision.reset_to_default()
    ps.reapply_runtime_settings()
    assert agnes.chat_model == "claude-sonnet-4"
    assert agnes_decision.chat_model == "gemini-2.5-flash-lite"

    # Deleting decision profile cleanly falls back to following main `agnes`
    llm_prof.delete_profile(p_dec["id"])
    assert llm_prof.get_active_ids()["decision"] == ""
    assert llm_prof.resolve_decision_client() is agnes

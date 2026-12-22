"""Tests for Phase 3 Reliability, Observability & Inline Action Bar:
1. Auto-Failover in AgnesClient (non-streaming generate + streaming stream_chat).
2. Token usage tracking (`llm_usage` table, `llm_usage_context`, `/admin` usage report).
3. Inline AI Quick-Action Bar (`aiact_short_`, `aiact_tr_`, `aiact_regen_` + owner/IDOR guards).
"""
from __future__ import annotations

import json
import os
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai as ai_mod
from ai import AgnesClient, agnes, llm_usage_context
from db import repo
from handlers import chat as chat_mod
from metrics import METRICS
from services import llm_profiles as llm_prof
from services import panel_settings as ps
from sessions import _ai_action_sessions


def _ns(**kw):
    return SimpleNamespace(**kw)


# ============================================================
# 1. Auto-Failover (Non-Streaming & Streaming)
# ============================================================
def test_auto_failover_non_streaming_and_streaming(monkeypatch):
    monkeypatch.setattr(ai_mod, "CHAT_RETRY_ATTEMPTS", 0)
    calls = []

    class _FakeResp:
        def __init__(self, status_code, payload=None, lines=None, text="err"):
            self.status_code = status_code
            self._payload = payload
            self._lines = lines or []
            self.text = text
            self.encoding = "utf-8"

        def json(self):
            return self._payload

        def iter_lines(self, decode_unicode=False):
            for ln in self._lines:
                yield ln

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class _FakeSession:
        def post(self, url, json=None, headers=None, stream=False, timeout=None):
            calls.append((url, json["model"], headers.get("Authorization")))
            if "primary.example.com" in url:
                return _FakeResp(429, text="rate limited")
            if stream:
                chunks = [
                    b'data: {"choices":[{"delta":{"content":"hello "}}]}',
                    b'data: {"choices":[{"delta":{"content":"fallback"}}],"usage":{"prompt_tokens":12,"completion_tokens":5}}',
                    b"data: [DONE]",
                ]
                return _FakeResp(200, lines=chunks)
            return _FakeResp(
                200,
                payload={
                    "choices": [{"message": {"content": "backup answer"}}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 8},
                },
            )

    client = AgnesClient(
        _FakeSession(),
        "https://primary.example.com/v1",
        "https://img.example.com/v1",
        lambda: {"Authorization": "Bearer sk-primary", "Content-Type": "application/json"},
        lambda: {},
        chat_model="primary-model",
    )
    client.set_fallback("https://backup.example.com/v1", "backup-model", "sk-backup")

    before_fo = METRICS.get("llm_failovers", 0)
    with llm_usage_context(user_id=930001, feature="chat"):
        out = client.generate([{"role": "user", "content": "hi"}])
    assert out == "backup answer"
    assert METRICS["llm_failovers"] == before_fo + 1
    assert calls[-2][1] == "primary-model"
    assert calls[-1] == ("https://backup.example.com/v1/chat/completions", "backup-model", "Bearer sk-backup")

    # Streaming failover (primary 429 before any content -> backup streams smoothly!)
    with llm_usage_context(user_id=930001, feature="chat"):
        events = list(client.stream_chat([{"role": "user", "content": "stream test"}]))
    assert events == [("delta", "hello "), ("delta", "fallback")]
    assert METRICS["llm_failovers"] == before_fo + 2


def test_fallback_profile_persists_and_clears_on_delete():
    ps.delete_setting(llm_prof.PROFILES_KEY)
    ps.delete_setting(llm_prof.FALLBACK_CHAT_KEY)
    agnes.clear_fallback()
    try:
        p = llm_prof.add_profile("https://backup.example.com/v1", "sk-fb", "backup-flash")
        llm_prof.set_fallback_profile(p["id"])
        assert agnes.get_fallback_config()["chat_model"] == "backup-flash"

        # Simulate restart
        agnes.clear_fallback()
        llm_prof.apply_active_profiles()
        assert agnes.get_fallback_config()["chat_model"] == "backup-flash"

        # Deleting fallback profile clears it cleanly
        llm_prof.delete_profile(p["id"])
        assert agnes.get_fallback_config() is None
        assert llm_prof.get_active_ids()["fallback"] == ""
    finally:
        ps.delete_setting(llm_prof.PROFILES_KEY)
        ps.delete_setting(llm_prof.FALLBACK_CHAT_KEY)
        agnes.clear_fallback()


# ============================================================
# 2. Token Usage Observability (`llm_usage`)
# ============================================================
def test_llm_usage_recording_and_summary():
    repo.record_llm_usage("2099-05-01", 930101, "claude-test", "chat", 120, 80)
    repo.record_llm_usage("2099-05-01", 930101, "claude-test", "tldr", 300, 100)
    repo.record_llm_usage("2099-05-01", 0, "gemini-test", "digest", 500, 200)

    summary = repo.get_llm_usage_summary("2099-05-01", "2099-05-01")
    assert summary["today"] == (3, 920, 380)
    by_model = {m: (reqs, pin + pout) for m, reqs, pin, pout in summary["by_model"]}
    assert by_model["claude-test"] == (2, 600)
    assert by_model["gemini-test"] == (1, 700)
    by_feat = {f: reqs for f, reqs, _in, _out in summary["by_feature"]}
    assert by_feat["digest"] == 1 and by_feat["tldr"] == 1
    assert summary["top_users"][0][0] == 930101


# ============================================================
# 3. Embedded Rich Message Action Bar (`RichMessageButton` / `aiact_*`)
# ============================================================
def test_inline_ai_action_bar_attach_owner_guard_and_actions(monkeypatch):
    rich_sent = []
    acks = []
    sent = []

    class _FakeBot:
        def send_rich_message(self, chat_id, rich_message, **kw):
            rich_sent.append((chat_id, rich_message, kw))
            return _ns(message_id=404)

        def answer_callback_query(self, cid, text=None, **kw):
            acks.append((text, kw.get("show_alert", False)))

        def send_message(self, chat_id, text, **kw):
            sent.append((chat_id, text, kw.get("reply_to_message_id")))
            return _ns(message_id=405)

    fake_bot = _FakeBot()
    monkeypatch.setattr(chat_mod, "bot", fake_bot)
    monkeypatch.setattr(chat_mod, "is_admin", lambda u: False)
    monkeypatch.setattr(chat_mod.rate_limiter, "allow", lambda *a, **k: (True, None))
    monkeypatch.setattr(chat_mod.agnes, "generate", lambda msgs: "نتیجه اقدام سریع")

    # Even short replies get embedded RichMessageButton actions (inside the message, no glass keyboard!)
    short_btns = chat_mod._build_ai_action_buttons(-10055, 930201, "پاسخ کوتاه")
    assert len(short_btns) == 3
    assert [b.style for b in short_btns] == ["primary", "success", "danger"]

    # Substantial reply embeds <tg-button-row> directly into InputRichMessage via finalize_message_generic
    from services.streaming import finalize_message_generic

    long_reply = "این یک پاسخ طولانی و تحلیلی به زبان فارسی است. " * 10
    btns = chat_mod._build_ai_action_buttons(
        -10055, 930201, long_reply, user_prompt="سؤال اصلی", memory_id="-10055",
    )
    msg = _ns(from_user=_ns(id=930201), chat=_ns(id=-10055, type="supergroup"), message_id=10)
    mids = []
    finalize_message_generic(fake_bot, msg, None, long_reply, mids, rich_buttons=btns)
    assert len(rich_sent) == 1
    md_out = rich_sent[0][1].markdown
    assert '<tg-button-row align="center">' in md_out
    assert 'type="callback_data" style="primary"' in md_out
    assert 'type="callback_data" style="success"' in md_out
    assert 'type="callback_data" style="danger"' in md_out

    callbacks = [b.callback_data for b in btns]
    assert len(callbacks) == 3
    short_cb = next(c for c in callbacks if c.startswith("aiact_short_"))
    tr_cb = next(c for c in callbacks if c.startswith("aiact_tr_"))

    # Stranger clicking button is blocked
    stranger_call = _ns(
        id="c_stranger",
        data=short_cb,
        from_user=_ns(id=930999),
        message=_ns(chat=_ns(id=-10055), message_id=11),
    )
    chat_mod.handle_ai_action_callback(stranger_call)
    assert any("فرستنده" in (t or "") for t, _ in acks)
    assert len(rich_sent) == 1 and sent == []

    # Owner clicking translate triggers background generation & replies cleanly as a Rich Message with buttons
    owner_call = _ns(
        id="c_owner",
        data=tr_cb,
        from_user=_ns(id=930201),
        message=_ns(chat=_ns(id=-10055), message_id=11),
    )
    chat_mod.handle_ai_action_callback(owner_call)
    deadline = time.time() + 2.0
    while len(rich_sent) < 2 and time.time() < deadline:
        time.sleep(0.02)
    assert len(rich_sent) == 2
    assert rich_sent[1][0] == -10055
    assert "نتیجه اقدام سریع" in rich_sent[1][1].markdown
    assert '<tg-button-row align="center">' in rich_sent[1][1].markdown
    assert rich_sent[1][2]["reply_parameters"].message_id == 11

"""Tests for:
1. Gemini Decision 2 smart reactions (DM, groups with active reaction lookup, Guest Mode, silent error handling)
2. Non-chat bot message reply guard (no text reply unless explicit L/ال call; reaction evaluation with replied+user context)
3. System prompt anti-unprompted model/architecture disclosure fix
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from telebot import types

import config
from db import repo
from handlers import chat as chat_mod
from handlers import miniapp as miniapp_mod
from handlers import surfaces as surfaces_mod
from services import decision_api as dec
from services import memory as memory_mod
from services import personas as persona_svc
from services import reactions as react_svc
from services import scheduling as sched_mod
from services import streaming as stream_mod


def _ns(**kw):
    return SimpleNamespace(**kw)


class _FakeResp:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text
        self.encoding = "utf-8"

    def json(self):
        return self._payload


@pytest.fixture(autouse=True)
def _reset_state(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_DECISION_API_KEY", "", raising=False)
    monkeypatch.setattr(config, "GEMINI_DECISION_MODEL", "gemini-decision-2", raising=False)
    monkeypatch.setattr(config, "GEMINI_DECISION_ENABLED", True, raising=False)
    dec.clear_panel_overrides()
    react_svc.clear_reaction_cache()
    yield
    dec.clear_panel_overrides()
    react_svc.clear_reaction_cache()


# ============================================================
# Task 1: Gemini Decision 2 needs_text_reply + choose_reaction + reactions service
# ============================================================
def test_decide_turn_reaction_only_for_thanks_and_pure_profanity(monkeypatch):
    dec.set_api_key("test-gdec-key-123456")

    def _fake_post_no_reply(url, json=None, headers=None, timeout=None):
        assert "needs_text_reply" in json["questions"]
        return _FakeResp(
            200,
            {
                "answers": {
                    "route": {"choice": "chat", "confidence": 0.95},
                    "explicit_search": {"noul": 0.01, "confidence": 0.99},
                    "needs_live_search": {"noul": 0.02, "confidence": 0.98},
                    "query_needs_rewrite": {"noul": 0.05, "confidence": 0.95},
                    "search_topic": {"choice": "general", "confidence": 0.9},
                    "search_time_range": {"choice": "none", "confidence": 0.9},
                    "image_count": {"choice": "1", "confidence": 0.99},
                    "worth_remembering": {"noul": 0.02, "confidence": 0.98},
                    "needs_text_reply": {"noul": 0.08, "confidence": 0.96},
                }
            },
        )

    monkeypatch.setattr(dec.HTTP, "post", _fake_post_no_reply)
    d_thanks = dec.decide_turn("ممنون")
    assert d_thanks is not None
    assert d_thanks["needs_text_reply"] is False
    assert d_thanks["reaction_only"] is True

    # Safety guard: if message has a URL or photo, never collapse to reaction_only
    d_url = dec.decide_turn("ممنون https://example.com", has_url=True)
    assert d_url["reaction_only"] is False


def test_decide_turn_profanity_with_question_still_replies(monkeypatch):
    dec.set_api_key("test-gdec-key-123456")

    def _fake_post_needs_reply(url, json=None, headers=None, timeout=None):
        return _FakeResp(
            200,
            {
                "answers": {
                    "route": {"choice": "chat", "confidence": 0.94},
                    "explicit_search": {"noul": 0.01, "confidence": 0.99},
                    "needs_live_search": {"noul": 0.05, "confidence": 0.95},
                    "query_needs_rewrite": {"noul": 0.05, "confidence": 0.95},
                    "search_topic": {"choice": "general", "confidence": 0.9},
                    "search_time_range": {"choice": "none", "confidence": 0.9},
                    "image_count": {"choice": "1", "confidence": 0.99},
                    "worth_remembering": {"noul": 0.05, "confidence": 0.95},
                    "needs_text_reply": {"noul": 0.94, "confidence": 0.96},
                }
            },
        )

    monkeypatch.setattr(dec.HTTP, "post", _fake_post_needs_reply)
    d = dec.decide_turn("احمق فرق TCP و UDP چیه؟")
    assert d is not None
    assert d["needs_text_reply"] is True
    assert d["reaction_only"] is False


def test_get_chat_available_reactions_respects_group_config_and_caches():
    calls = {"n": 0}

    class _FakeBot:
        token = "12345:abc"

        def get_chat(self, cid):
            calls["n"] += 1
            if cid == -1001:
                return _ns(available_reactions=[
                    _ns(type="emoji", emoji="👍"),
                    _ns(type="emoji", emoji="❤"),
                    _ns(type="custom_emoji", custom_emoji_id="999"),
                    _ns(type="emoji", emoji="🤡"),
                ])
            if cid == -1002:
                return _ns(available_reactions=[])  # reactions disabled
            if cid == -1003:
                return _ns(available_reactions=None)  # all allowed
            raise RuntimeError("chat not found")

    fb = _FakeBot()

    # Private chat skips get_chat completely
    dm = react_svc.get_chat_available_reactions(fb, 555, chat_type="private")
    assert "❤" in dm and calls["n"] == 0

    # Restricted group returns ONLY enabled standard emojis & caches
    g1 = react_svc.get_chat_available_reactions(fb, -1001, chat_type="supergroup")
    assert set(g1) == {"👍", "❤", "🤡"}
    assert calls["n"] == 1
    g1_cached = react_svc.get_chat_available_reactions(fb, -1001, chat_type="supergroup")
    assert g1_cached == g1 and calls["n"] == 1

    # Disabled reactions group returns empty list
    g2 = react_svc.get_chat_available_reactions(fb, -1002, chat_type="supergroup")
    assert g2 == []

    # None -> all standard reactions allowed -> DEFAULT_REACTIONS
    g3 = react_svc.get_chat_available_reactions(fb, -1003, chat_type="supergroup")
    assert g3 == list(react_svc.DEFAULT_REACTIONS)

    # Guest Mode failure falls back to DEFAULT_REACTIONS safely
    g_guest = react_svc.get_chat_available_reactions(fb, -1009, chat_type="supergroup", is_guest=True)
    assert g_guest == list(react_svc.DEFAULT_REACTIONS)


def test_choose_reaction_passes_replied_and_user_text_and_restricts_choices(monkeypatch):
    dec.set_api_key("test-gdec-key-123456")
    captured = {}

    def _fake_post(url, json=None, headers=None, timeout=None):
        captured["input"] = json["input"]
        captured["criteria"] = json["questions"]["reaction"]["criteria"]
        return _FakeResp(200, {"answers": {"reaction": {"choice": "❤", "confidence": 0.91}}})

    monkeypatch.setattr(dec.HTTP, "post", _fake_post)
    emo, conf = dec.choose_reaction(
        "مرسی یادم انداختی",
        ["👍", "❤", "🤡"],
        replied_text="🔔 یادآوری! قرصت رو بخور",
        allow_none=True,
        descriptions=react_svc.REACTION_DESCRIPTIONS,
    )
    assert emo == "❤"
    assert conf == pytest.approx(0.91)
    assert "قرصت رو بخور" in captured["input"]
    assert "مرسی یادم انداختی" in captured["input"]
    assert set(captured["criteria"].keys()) == {"👍", "❤", "🤡", "none"}


def test_set_message_reaction_safe_normalizes_and_swallows_errors():
    recorded = []

    class _OkBot:
        def set_message_reaction(self, cid, mid, reaction=None, is_big=None):
            recorded.append((cid, mid, [r.emoji for r in reaction]))
            return True

    assert react_svc.set_message_reaction_safe(_OkBot(), -1001, 42, "❤️") is True
    assert recorded == [(-1001, 42, ["❤"])]

    assert react_svc.set_message_reaction_safe(_OkBot(), -1001, 43, "😂") is True
    assert recorded[-1] == (-1001, 43, ["🤣"])

    class _FailBot:
        def set_message_reaction(self, cid, mid, reaction=None, is_big=None):
            raise RuntimeError("Bad Request: REACTION_INVALID")

    # Never raises even when Telegram rejects reaction
    assert react_svc.set_message_reaction_safe(_FailBot(), -1001, 44, "❤") is False


def test_chat_handler_reaction_only_skips_llm_and_handles_reaction_failure_silently(monkeypatch):
    dec.set_api_key("test-gdec-key-123456")
    reactions_applied = []
    llm_called = {"n": 0}
    errors_sent = []

    monkeypatch.setattr(chat_mod, "should_respond", lambda m: True)
    monkeypatch.setattr(chat_mod, "get_bot_identity", lambda: {"id": 999, "username": "lbot"})
    monkeypatch.setattr(chat_mod, "is_admin", lambda u: True)
    monkeypatch.setattr(chat_mod.ps, "feature_gate_message", lambda *a, **k: True)
    monkeypatch.setattr(chat_mod, "rate_limited_reply", lambda *a, **k: True)
    monkeypatch.setattr(chat_mod, "begin_stream_session", lambda *a, **k: (_ for _ in ()).throw(AssertionError("LLM stream should NOT run")))
    monkeypatch.setattr(chat_mod, "_safe_reply_to", lambda b, m, txt, **k: errors_sent.append(txt))

    monkeypatch.setattr(
        chat_mod.decision_svc,
        "decide_turn",
        lambda *a, **k: {
            "source": "gemini_decision",
            "route": "chat",
            "should_search": False,
            "reaction_only": True,
            "needs_text_reply": False,
            "worth_remembering": False,
        },
    )
    monkeypatch.setattr(
        react_svc.decision_svc,
        "choose_reaction",
        lambda *a, **k: ("❤", 0.95),
    )
    monkeypatch.setattr(
        chat_mod.bot,
        "set_message_reaction",
        lambda cid, mid, reaction=None, **k: (reactions_applied.append((cid, mid, reaction[0].emoji)), True)[1],
    )

    msg = _ns(
        from_user=_ns(id=101, first_name="Ali"),
        chat=_ns(id=101, type="private"),
        content_type="text",
        text="ممنون",
        caption=None,
        reply_to_message=None,
        message_id=501,
    )
    chat_mod.handle_all_messages(msg)
    assert reactions_applied == [(101, 501, "❤")]
    assert llm_called["n"] == 0
    assert errors_sent == []

    # Now verify reaction API failure produces ZERO errors and still skips text LLM
    def _boom(*a, **k):
        raise RuntimeError("Telegram reaction failure")

    monkeypatch.setattr(chat_mod.bot, "set_message_reaction", _boom)
    chat_mod.handle_all_messages(msg)
    assert errors_sent == []


def test_guest_mode_reaction_only_skips_llm_and_swallows_errors(monkeypatch):
    dec.set_api_key("test-gdec-key-123456")
    guest_answers = []
    react_calls = []

    class _GuestBot:
        token = "888:xyz"

        def get_chat(self, cid):
            raise RuntimeError("Forbidden: bot is not a member")

        def set_message_reaction(self, cid, mid, reaction=None, **k):
            react_calls.append((cid, mid, reaction[0].emoji))
            raise RuntimeError("Guest reaction unsupported")

        def answer_guest_query(self, qid, result):
            guest_answers.append((qid, result))

    gb = _GuestBot()
    monkeypatch.setattr(surfaces_mod, "get_bot_identity", lambda: {"id": 999, "username": "lbot"})
    monkeypatch.setattr(surfaces_mod, "is_admin", lambda u: True)
    monkeypatch.setattr(surfaces_mod, "_feature_allows_surface", lambda *a, **k: True)
    monkeypatch.setattr(
        dec,
        "decide_turn",
        lambda *a, **k: {
            "source": "gemini_decision",
            "route": "chat",
            "should_search": False,
            "reaction_only": True,
            "needs_text_reply": False,
        },
    )
    monkeypatch.setattr(dec, "choose_reaction", lambda *a, **k: ("❤", 0.92))
    monkeypatch.setattr(surfaces_mod.agnes, "generate", lambda *a, **k: (_ for _ in ()).throw(AssertionError("LLM must NOT run")))

    gmsg = _ns(
        from_user=_ns(id=202, first_name="Sara"),
        chat=_ns(id=-100999, type="supergroup"),
        message_id=777,
        text="@lbot ممنون",
        caption=None,
        reply_to_message=None,
        guest_query_id="gq-1",
    )
    surfaces_mod._handle_guest_message_generic(gb, gmsg, is_light=False)
    assert react_calls == [(-100999, 777, "❤")]
    assert guest_answers == []


# ============================================================
# Task 2: Non-chat bot reply guard + reaction evaluation + L/ال override
# ============================================================
def test_non_chat_reply_detection_covers_play_reminders_wizards_and_allows_ai_chat():
    bot_id = 777
    cid = -100555

    # 1. /play menu (unmarked, with URL button) -> ignored!
    play_kb = types.InlineKeyboardMarkup()
    play_kb.add(types.InlineKeyboardButton("🎮 باز کردن بازی‌ها", url="https://t.me/lbot?startapp=g-100555"))
    msg_play = _ns(
        chat=_ns(id=cid, type="supergroup"),
        reply_to_message=_ns(
            message_id=8001, from_user=_ns(id=bot_id), via_bot=None,
            text=miniapp_mod._PLAY_TEXT, reply_markup=play_kb,
            video=None, photo=None, animation=None, document=None,
        ),
    )
    assert chat_mod._is_ignored_bot_reply(msg_play, bot_id) is True

    # 2. Reminder alarm (unmarked, with Snooze/Dismiss buttons) -> ignored!
    alarm_txt, alarm_kb = sched_mod._build_reminder_alarm(12, cid, 101, "قرصت رو بخور", "me", None)
    msg_rem = _ns(
        chat=_ns(id=cid, type="supergroup"),
        reply_to_message=_ns(
            message_id=8002, from_user=_ns(id=bot_id), via_bot=None,
            text=alarm_txt, reply_markup=alarm_kb,
            video=None, photo=None, animation=None, document=None,
        ),
    )
    assert chat_mod._is_ignored_bot_reply(msg_rem, bot_id) is True

    # 3. Reminder creation panel (unmarked, callback buttons remind_time_*) -> ignored!
    wiz_kb = types.InlineKeyboardMarkup()
    wiz_kb.add(types.InlineKeyboardButton("⏱ 10 Min", callback_data="remind_time_10m_101"))
    msg_wiz = _ns(
        chat=_ns(id=cid, type="supergroup"),
        reply_to_message=_ns(
            message_id=8003, from_user=_ns(id=bot_id), via_bot=None,
            text="🔔 **یادآوری جدید:**\n`تست`\n\n🔽 زمان اجرا را انتخاب کنید:",
            reply_markup=wiz_kb,
            video=None, photo=None, animation=None, document=None,
        ),
    )
    assert chat_mod._is_ignored_bot_reply(msg_wiz, bot_id) is True

    # 4. Todo expiry alert (unmarked, no keyboard, prefix match) -> ignored!
    msg_exp = _ns(
        chat=_ns(id=cid, type="supergroup"),
        reply_to_message=_ns(
            message_id=8004, from_user=_ns(id=bot_id), via_bot=None,
            text="⚠️ **Deadline Expired!**\nThe deadline for the following task has ended:",
            reply_markup=None,
            video=None, photo=None, animation=None, document=None,
        ),
    )
    assert chat_mod._is_ignored_bot_reply(msg_exp, bot_id) is True

    # 5. Normal AI chat message with aiact_* buttons -> NOT ignored!
    ai_kb = types.InlineKeyboardMarkup()
    ai_kb.add(types.InlineKeyboardButton("✂️ خلاصه‌تر", callback_data="aiact_short_abcd1234"))
    msg_ai = _ns(
        chat=_ns(id=cid, type="supergroup"),
        reply_to_message=_ns(
            message_id=8005, from_user=_ns(id=bot_id), via_bot=None,
            text="پایتون یک زبان برنامه‌نویسی سطح بالاست.",
            reply_markup=ai_kb,
            video=None, photo=None, animation=None, document=None,
        ),
    )
    assert chat_mod._is_ignored_bot_reply(msg_ai, bot_id) is False


def test_reply_to_non_chat_message_only_reacts_unless_explicit_name_call(monkeypatch):
    bot_id = 777
    cid = -100666
    repo.mark_bot_media_message(str(cid), 9001, kind="ui")

    react_seen = []
    stream_entered = {"n": 0}

    monkeypatch.setattr(chat_mod, "get_bot_identity", lambda: {"id": bot_id, "username": "lbot"})
    monkeypatch.setattr(chat_mod, "is_admin", lambda u: True)
    monkeypatch.setattr(chat_mod.ps, "feature_gate_message", lambda *a, **k: (stream_entered.__setitem__("n", stream_entered["n"] + 1), False)[1])
    monkeypatch.setattr(
        chat_mod.reactions_svc,
        "maybe_react_to_message",
        lambda b, m, txt, replied_text="", allow_none=True, is_guest=False: react_seen.append((txt, replied_text, allow_none)),
    )

    replied_play = _ns(
        message_id=9001,
        from_user=_ns(id=bot_id),
        via_bot=None,
        text="🎮 سالن بازی‌های آنلاین",
        caption=None,
        video=None, photo=None, animation=None, document=None,
    )

    # Case A: Plain reply to /play (no L/ال) -> NO chat reply, ONLY reaction check with replied+user text
    msg_plain = _ns(
        from_user=_ns(id=101, first_name="Ali"),
        chat=_ns(id=cid, type="supergroup"),
        content_type="text",
        text="ایول چه بازی باحالی",
        caption=None,
        reply_to_message=replied_play,
        message_id=9002,
    )
    chat_mod.handle_all_messages(msg_plain)
    assert stream_entered["n"] == 0
    assert len(react_seen) == 1
    assert react_seen[0][0] == "ایول چه بازی باحالی"
    assert "سالن بازی" in react_seen[0][1]
    assert react_seen[0][2] is True

    # Case B: Reply starting with "ال ..." -> overrides block and enters normal chat pipeline!
    msg_with_name = _ns(
        from_user=_ns(id=101, first_name="Ali"),
        chat=_ns(id=cid, type="supergroup"),
        content_type="text",
        text="ال حکم چطوری بازی میشه؟",
        caption=None,
        reply_to_message=replied_play,
        message_id=9003,
    )
    chat_mod.handle_all_messages(msg_with_name)
    assert stream_entered["n"] == 1
    assert len(react_seen) == 1  # did not short-circuit to reaction-only

    # Case C: Reply starting with "L ..." in private chat -> also overrides block!
    msg_dm_l = _ns(
        from_user=_ns(id=101, first_name="Ali"),
        chat=_ns(id=101, type="private"),
        content_type="text",
        text="L explain chess rules",
        caption=None,
        reply_to_message=_ns(
            message_id=9004,
            from_user=_ns(id=bot_id),
            via_bot=None,
            text="🎮 **سالن بازی‌های آنلاین**",
            caption=None,
            video=None, photo=None, animation=None, document=None,
        ),
        message_id=9005,
    )
    chat_mod.handle_all_messages(msg_dm_l)
    assert stream_entered["n"] == 2


def test_safe_reply_to_marks_non_chat_by_default_and_skips_when_disabled():
    class _FakeBot:
        def reply_to(self, message, text, **kw):
            return _ns(chat=message.chat, message_id=message.message_id + 100)

    fb = _FakeBot()
    m1 = _ns(chat=_ns(id=-100777), message_id=10)
    m2 = _ns(chat=_ns(id=-100777), message_id=11)

    stream_mod._safe_reply_to(fb, m1, "منوی بازی")
    assert repo.is_bot_media_message("-100777", 110) is True

    stream_mod._safe_reply_to(fb, m2, "بله؟", mark_non_chat=False)
    assert repo.is_bot_media_message("-100777", 111) is False


# ============================================================
# Task 3: System prompt prevents unprompted model/architecture disclosure
# ============================================================
def test_system_prompts_forbid_unprompted_model_and_architecture_disclosure():
    prompts = [
        memory_mod.build_context("t_prompt_l", model_name="claude-haiku-5.5")[0]["content"],
        memory_mod.build_context_light("t_prompt_light", model_name="claude-haiku-5.5")[0]["content"],
        persona_svc.build_persona_prompt("assistant", "claude-haiku-5.5", memory_mod.SYSTEM_PROMPT),
        persona_svc.build_persona_prompt("coder", "claude-haiku-5.5", memory_mod.SYSTEM_PROMPT),
    ]
    for sys_txt in prompts:
        assert "IMMUTABLE IDENTITY DIRECTIVE" not in sys_txt
        assert "معماری مدلت چیه؟" not in sys_txt
        assert "NEVER VOLUNTEER THIS UNPROMPTED" in sys_txt
        assert "Dense/MoE" in sys_txt
        assert "@mehdiCLI" in sys_txt
        assert 'underlying model is "claude-haiku-5.5"' in sys_txt
        assert "{ACTIVE_MODEL}" not in sys_txt

    # In L's main prompt, identity_policy must appear BEFORE final_identity_anchor
    l_prompt = prompts[0]
    assert l_prompt.index("<identity_policy>") < l_prompt.index("<final_identity_anchor>")

"""Comprehensive tests for:
1. Private `sendMessageDraft` streaming + native `can_stop` + `stopped_message_generation`
   + keeping partial text with `⏹ متوقف شد.` footer + fallback when draft unsupported.
2. Group streaming with inline `⏹ توقف` button + owner/admin authorization + keeping partial text.
3. Stylish Persian `ProgressTracker` rendering (chat + web search source count + `/tr` translation).
4. Replying to non-bot messages in groups & DMs (text, caption, quote, photo -> vision,
   bare `L` name-call on reply, link inside replied message).
5. Standalone-only media link guard (link alone downloads; link + question goes to chat URL inspector).
6. Hybrid URL & GitHub inspector (URL extraction, SSRF guard, HTML extraction, Tavily/Jina fallback,
   GitHub repo/blob/issue/PR + tree + README + smart file selection).
"""
from __future__ import annotations

import base64
import json
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from handlers import chat as chat_mod
from handlers import surfaces as surfaces_mod
from services import media as media_mod
from services import search as search_mod
from services import streaming as stream_mod
from services import url_inspector as url_mod


def _ns(**kw):
    return SimpleNamespace(**kw)


# ============================================================
# 1. sendMessageDraft Streaming + Native Stop + Partial Keep
# ============================================================
def test_private_send_message_draft_streaming_and_finalize(monkeypatch):
    monkeypatch.setattr(stream_mod, "STREAM_DRAFT_INTERVAL", 0.0)
    drafts = []
    rich_sent = []
    edits = []

    class _FakeDraftBot:
        def send_message_draft(self, chat_id, draft_id, text, **kw):
            drafts.append((chat_id, draft_id, text, kw))
            return True

        def send_rich_message(self, chat_id, rich_message, **kw):
            rich_sent.append((chat_id, rich_message, kw))
            return _ns(message_id=777)

        def edit_message_text(self, *a, **kw):
            edits.append((a, kw))

        def send_message(self, chat_id, text, **kw):
            return _ns(message_id=778)

        def reply_to(self, msg, text, **kw):
            return _ns(message_id=779)

    fake_bot = _FakeDraftBot()
    msg = _ns(chat=_ns(id=10101, type="private"), from_user=_ns(id=10101), message_id=55)

    entry, progress = stream_mod.begin_stream_session(fake_bot, msg, title="در حال پردازش")
    assert progress.use_draft is True
    assert entry["draft_id"] > 0

    progress.push(force=True)
    assert len(drafts) == 1
    assert "✦ در حال پردازش" in drafts[0][2]
    assert drafts[0][3].get("can_stop") is True
    assert drafts[0][3].get("keep_on_stop") is False

    class _FakeClient:
        def stream_chat(self, _messages):
            yield ("delta", "سلام ")
            yield ("delta", "دنیا!")

    try:
        full_text, err, msg_ids = stream_mod.stream_to_telegram_generic(
            fake_bot, msg, [{"role": "user", "content": "hi"}],
            progress.placeholder_id, request_entry=entry, client=_FakeClient(), progress=progress,
        )
    finally:
        stream_mod._consume_active_request(entry)

    assert err is None
    assert full_text == "سلام دنیا!"
    assert msg_ids == []  # draft mode didn't create any placeholder message
    assert len(drafts) >= 2
    assert edits == []

    # Finalize persists a real Native Rich Message and populates msg_ids
    stream_mod.finalize_message_generic(fake_bot, msg, progress.placeholder_id, full_text, msg_ids)
    assert len(rich_sent) == 1
    assert rich_sent[0][0] == 10101
    assert msg_ids == [(10101, 777)]


def test_private_native_stop_event_keeps_partial_text(monkeypatch):
    monkeypatch.setattr(stream_mod, "STREAM_DRAFT_INTERVAL", 0.0)
    drafts = []
    rich_sent = []

    class _FakeDraftBot:
        def send_message_draft(self, chat_id, draft_id, text, **kw):
            drafts.append((chat_id, draft_id, text))
            return True

        def send_rich_message(self, chat_id, rich_message, **kw):
            rich_sent.append((chat_id, rich_message.markdown))
            return _ns(message_id=888)

    fake_bot = _FakeDraftBot()
    msg = _ns(chat=_ns(id=20202, type="private"), from_user=_ns(id=20202), message_id=66)
    entry, progress = stream_mod.begin_stream_session(fake_bot, msg)

    class _InterruptibleClient:
        def stream_chat(self, _messages):
            yield ("delta", "بخش اول پاسخ ")
            # Simulate Telegram delivering stopped_message_generation update mid-stream
            ev = _ns(chat=_ns(id=20202), draft_id=entry["draft_id"])
            stream_mod._handle_stopped_generation_generic(fake_bot, ev)
            yield ("delta", "بخش دوم که نباید بیاد")

    try:
        full_text, err, msg_ids = stream_mod.stream_to_telegram_generic(
            fake_bot, msg, [], progress.placeholder_id,
            request_entry=entry, client=_InterruptibleClient(), progress=progress,
        )
    finally:
        stream_mod._consume_active_request(entry)

    assert err == "stopped"
    assert full_text == "بخش اول پاسخ "

    stream_mod.finalize_stopped_message_generic(fake_bot, msg, progress.placeholder_id, full_text, msg_ids)
    assert len(rich_sent) == 1
    assert "بخش اول پاسخ" in rich_sent[0][1]
    assert stream_mod.STOP_LABEL in rich_sent[0][1]


def test_draft_failure_falls_back_to_placeholder_with_inline_stop(monkeypatch):
    monkeypatch.setattr(stream_mod, "STREAM_EDIT_INTERVAL", 0.0)
    sent_msgs = []
    edits = []

    class _FailingDraftBot:
        def send_message_draft(self, *a, **kw):
            raise RuntimeError("TEXTDRAFT_PEER_INVALID")

        def reply_to(self, msg, text, **kw):
            sent_msgs.append((text, kw.get("reply_markup")))
            return _ns(message_id=901)

        def edit_message_text(self, text, **kw):
            edits.append((text, kw.get("reply_markup")))

    fake_bot = _FailingDraftBot()
    msg = _ns(chat=_ns(id=30303, type="private"), from_user=_ns(id=30303), message_id=70)
    entry, progress = stream_mod.begin_stream_session(fake_bot, msg)
    assert progress.use_draft is True

    progress.push(force=True)
    # Fell back cleanly to placeholder message WITH inline Stop keyboard!
    assert progress.use_draft is False
    assert progress.placeholder_id == 901
    assert len(sent_msgs) == 1
    kb = sent_msgs[0][1]
    assert kb is not None
    cb_data = kb.keyboard[0][0].callback_data
    assert cb_data == f"stopstream_{entry['token']}"
    stream_mod._consume_active_request(entry)


# ============================================================
# 2. Group Inline Stop Button + Authorization + Progress Feed
# ============================================================
def test_group_inline_stop_button_auth_and_cancel(monkeypatch):
    acks = []
    cleared_markups = []

    class _GroupBot:
        def reply_to(self, msg, text, **kw):
            return _ns(message_id=501)

        def answer_callback_query(self, cid, text=None, **kw):
            acks.append((text, kw.get("show_alert", False)))

        def edit_message_reply_markup(self, chat_id=None, message_id=None, reply_markup=None):
            cleared_markups.append((chat_id, message_id, reply_markup))

        def get_chat_member(self, chat_id, uid):
            return _ns(status="member")

    gbot = _GroupBot()
    msg = _ns(chat=_ns(id=-100500, type="supergroup"), from_user=_ns(id=4001), message_id=12)
    entry, progress = stream_mod.begin_stream_session(gbot, msg)
    assert progress.use_draft is False  # groups never use sendMessageDraft

    try:
        # Stranger cannot stop another member's stream
        stranger_call = _ns(
            id="cb_stranger",
            data=f"stopstream_{entry['token']}",
            from_user=_ns(id=9999),
            message=_ns(chat=_ns(id=-100500, type="supergroup"), message_id=501),
        )
        stream_mod._handle_stop_callback_generic(gbot, stranger_call)
        assert entry["cancel"] is False
        assert any("فقط فرستنده" in (t or "") for t, _ in acks)

        # Owner clicks Stop -> cancelled + keyboard removed
        owner_call = _ns(
            id="cb_owner",
            data=f"stopstream_{entry['token']}",
            from_user=_ns(id=4001),
            message=_ns(chat=_ns(id=-100500, type="supergroup"), message_id=501),
        )
        stream_mod._handle_stop_callback_generic(gbot, owner_call)
        assert entry["cancel"] is True
        assert cleared_markups == [(-100500, 501, None)]
    finally:
        stream_mod._consume_active_request(entry)


def test_persian_progress_tracker_and_web_search_source_count(monkeypatch):
    rendered = []

    class _TrackBot:
        def send_message_draft(self, chat_id, draft_id, text, **kw):
            rendered.append(text)
            return True

    tbot = _TrackBot()
    msg = _ns(chat=_ns(id=50505, type="private"), from_user=_ns(id=50505), message_id=21)
    entry, progress = stream_mod.begin_stream_session(tbot, msg, title="در حال پردازش")

    monkeypatch.setattr(search_mod, "decide_web_search", lambda txt: (True, "قیمت بیت کوین"))
    monkeypatch.setattr(search_mod.tavily_budget, "try_consume", lambda: True)
    monkeypatch.setattr(
        search_mod, "tavily_web_search_with_count",
        lambda q: ("- CoinDesk: BTC $100k\n- Reuters: Market update\n- Bloomberg: Crypto", 3),
    )

    try:
        res = search_mod.maybe_web_search_with_status(tbot, 50505, None, "قیمت بیت کوین چنده؟", progress=progress)
    finally:
        stream_mod._consume_active_request(entry)

    assert "BTC" in res
    assert len(rendered) >= 2
    assert "▸ در حال جستجو در وب" in rendered[0]
    assert "✓ جستجوی وب انجام شد" in rendered[-1]
    assert "۳ منبع پیدا شد" in rendered[-1]


def test_translate_uses_persian_title_and_draft_and_reply_text(monkeypatch):
    monkeypatch.setattr(stream_mod, "STREAM_DRAFT_INTERVAL", 0.0)
    drafts = []
    rich_sent = []
    seen_msgs = []

    class _TrBot:
        def send_chat_action(self, *a, **k):
            pass

        def send_message_draft(self, chat_id, draft_id, text, **kw):
            drafts.append(text)
            return True

        def send_rich_message(self, chat_id, rich_message, **kw):
            rich_sent.append(rich_message.markdown)
            return _ns(message_id=612)

    tbot = _TrBot()
    monkeypatch.setattr(surfaces_mod, "bot", tbot)
    monkeypatch.setattr(stream_mod, "bot", tbot)
    monkeypatch.setattr(surfaces_mod, "rate_limited_reply", lambda *a, **k: True)
    monkeypatch.setattr(surfaces_mod.ps, "feature_gate_message", lambda *a, **k: True)

    def _fake_stream(messages):
        seen_msgs.append(messages)
        yield ("delta", "سلام دنیا")

    monkeypatch.setattr(stream_mod.agnes, "stream_chat", _fake_stream)

    # User replies `/tr fa` to someone's English message
    msg = _ns(
        chat=_ns(id=60606, type="private"),
        from_user=_ns(id=60606),
        message_id=33,
        content_type="text",
        text="/tr fa",
        caption=None,
        reply_to_message=_ns(text="Hello world", caption=None),
    )
    surfaces_mod.handle_translate(msg)

    assert any("✦ در حال ترجمه" in d for d in drafts)
    assert any("Hello world" in str(m) for m in seen_msgs)
    assert rich_sent == ["سلام دنیا"]


# ============================================================
# 3. Reply-to-Non-Bot Message Context (Group & DM)
# ============================================================
def test_extract_replied_context_text_quote_and_photo():
    # Text + partial quote from another group member
    replied = _ns(
        from_user=_ns(id=222, first_name="علی", last_name="رضایی", username="ali"),
        text="دیروز رفتیم کوه و هوا عالی بود. بعدش هم کباب خوردیم.",
        caption=None,
        photo=None,
        voice=None,
        audio=None,
        document=None,
    )
    msg = _ns(
        content_type="text",
        text="L منظورش از این جمله چیه؟",
        reply_to_message=replied,
        quote=_ns(text="هوا عالی بود"),
    )
    ctx = chat_mod._extract_replied_context(msg, bot_id=999)
    assert ctx["present"] is True
    assert ctx["has_analyzable"] is True
    assert ctx["sender"] == "علی رضایی"
    assert "دیروز رفتیم کوه" in ctx["llm_block"]
    assert "هوا عالی بود" in ctx["llm_block"]
    assert "علی رضایی" in ctx["memory_tag"]
    assert ctx["photo_file_id"] is None

    # Reply to another user's photo -> extracts photo_file_id
    replied_pic = _ns(
        from_user=_ns(id=333, first_name="سارا", last_name="", username="sara"),
        text=None,
        caption="این چیه؟",
        photo=[_ns(file_id="small"), _ns(file_id="large_fid_123")],
        voice=None,
        audio=None,
        document=None,
    )
    msg_pic = _ns(content_type="text", text="L این عکس رو توضیح بده", reply_to_message=replied_pic, quote=None)
    ctx_pic = chat_mod._extract_replied_context(msg_pic, bot_id=999)
    assert ctx_pic["photo_file_id"] == "large_fid_123"
    assert ctx_pic["has_analyzable"] is True
    assert "این چیه؟" in ctx_pic["llm_block"]


def test_group_reply_to_other_user_message_reaches_llm(monkeypatch):
    captured_messages = []
    sent_rich = []

    class _ChatBot:
        def send_chat_action(self, *a, **k):
            pass

        def reply_to(self, msg, text, **kw):
            return _ns(message_id=401)

        def edit_message_text(self, *a, **kw):
            pass

        def edit_message_reply_markup(self, *a, **kw):
            pass

        def send_rich_message(self, chat_id, irm, **kw):
            sent_rich.append(irm.markdown)
            return _ns(message_id=402)

        def delete_message(self, *a, **kw):
            pass

    cbot = _ChatBot()
    monkeypatch.setattr(chat_mod, "bot", cbot)
    monkeypatch.setattr(stream_mod, "bot", cbot)
    monkeypatch.setattr(chat_mod, "get_bot_identity", lambda: {"id": 999, "username": "lbot"})
    monkeypatch.setattr(chat_mod, "is_admin", lambda u: True)
    monkeypatch.setattr(chat_mod.ps, "feature_gate_message", lambda *a, **k: True)
    monkeypatch.setattr(chat_mod, "rate_limited_reply", lambda *a, **k: True)
    monkeypatch.setattr(chat_mod, "maybe_web_search_with_status", lambda *a, **k: "")
    monkeypatch.setattr(chat_mod, "maybe_summarize", lambda *a, **k: None)
    monkeypatch.setattr(chat_mod.fact_extractor, "submit", lambda *a, **k: None)

    def _fake_stream(messages):
        captured_messages.append(messages)
        yield ("delta", "پاسخ بر اساس پیام ریپلای‌شده")

    monkeypatch.setattr(stream_mod.agnes, "stream_chat", _fake_stream)

    # Group member replies to ANOTHER human's message and asks L about it
    other_msg = _ns(
        message_id=100,
        from_user=_ns(id=555, first_name="رضا", last_name="", username="reza"),
        text="قیمت دلار امروز رسید به ۹۰ هزار تومان!",
        caption=None,
        photo=None,
        voice=None,
        audio=None,
        document=None,
        via_bot=None,
    )
    user_msg = _ns(
        message_id=101,
        chat=_ns(id=-100999888, type="supergroup"),
        from_user=_ns(id=777, first_name="مریم"),
        content_type="text",
        text="L این حرفش درسته؟",
        caption=None,
        reply_to_message=other_msg,
        quote=None,
    )
    chat_mod.handle_all_messages(user_msg)

    assert len(captured_messages) == 1
    last_user_part = captured_messages[0][-1]["content"][0]["text"]
    assert "قیمت دلار امروز رسید به ۹۰ هزار تومان!" in last_user_part
    assert "رضا" in last_user_part
    assert "این حرفش درسته؟" in last_user_part


# ============================================================
# 4. Standalone-Only Media Link Guard
# ============================================================
def test_media_link_guard_only_triggers_when_link_is_alone():
    # Alone -> downloader handles it
    assert media_mod._is_youtube_link_message(_ns(text="https://youtu.be/aqz-KE-bpKQ")) is True
    assert media_mod._is_youtube_link_message(_ns(text="  https://www.youtube.com/watch?v=aqz-KE-bpKQ \n")) is True
    assert media_mod._is_instagram_link_message(_ns(text="https://www.instagram.com/reel/AbCdEf123/")) is True

    # Accompanied by a question/instruction -> falls through to AI URL inspector!
    assert media_mod._is_youtube_link_message(
        _ns(text="https://youtu.be/aqz-KE-bpKQ این ویدیو درباره چیه؟")
    ) is False
    assert media_mod._is_instagram_link_message(
        _ns(text="https://www.instagram.com/reel/AbCdEf123/ کپشنش رو ترجمه کن")
    ) is False


# ============================================================
# 5. Hybrid URL & GitHub Inspector
# ============================================================
def test_url_extraction_and_ssrf_guard(monkeypatch):
    urls = url_mod.extract_urls(
        "لطفاً این لینک (https://en.wikipedia.org/wiki/Python_(programming_language)) و "
        "https://github.com/octocat/Hello-World. را بررسی کن!"
    )
    assert urls == [
        "https://en.wikipedia.org/wiki/Python_(programming_language)",
        "https://github.com/octocat/Hello-World",
    ]

    # SSRF blocks private/loopback/metadata/localhost targets
    for bad in (
        "http://127.0.0.1/admin",
        "http://localhost:8080/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/internal",
        "http://192.168.1.1/",
        "http://[::1]/",
        "file:///etc/passwd",
        "ftp://example.com/file",
    ):
        ok, _reason = url_mod.is_safe_public_url(bad)
        assert ok is False, f"SSRF guard failed to block {bad}"

    # Public IP passes
    ok_pub, _ = url_mod.is_safe_public_url("https://93.184.216.34/page")
    assert ok_pub is True


def test_parse_github_url_variants():
    assert url_mod.parse_github_url("https://github.com/octocat/Hello-World")["kind"] == "repo"
    assert url_mod.parse_github_url("https://github.com/octocat/Hello-World.git")["repo"] == "Hello-World"

    blob = url_mod.parse_github_url("https://github.com/octocat/Hello-World/blob/main/src/app.py")
    assert blob["kind"] == "blob" and blob["ref"] == "main" and blob["path"] == "src/app.py"

    issue = url_mod.parse_github_url("https://github.com/octocat/Hello-World/issues/42")
    assert issue["kind"] == "issue" and issue["number"] == 42

    pr = url_mod.parse_github_url("https://github.com/octocat/Hello-World/pull/17")
    assert pr["kind"] == "pull" and pr["number"] == 17

    assert url_mod.parse_github_url("https://github.com/settings/profile") is None
    assert url_mod.parse_github_url("https://example.com/octocat/Hello-World") is None


def test_github_repo_inspector_with_smart_file_selection(monkeypatch):
    readme_b64 = base64.b64encode("# Demo Repo\nA fast async engine.".encode("utf-8")).decode("ascii")

    class _FakeResp:
        def __init__(self, code, data=None, text=""):
            self.status_code = code
            self._data = data
            self.text = text
            self.encoding = "utf-8"

        def json(self):
            return self._data

    def _fake_http_get(url, headers=None, timeout=None, **kw):
        if url.endswith("/repos/acme/demo"):
            return _FakeResp(200, {
                "full_name": "acme/demo",
                "description": "Demo engine",
                "stargazers_count": 125,
                "forks_count": 10,
                "open_issues_count": 2,
                "language": "Python",
                "default_branch": "main",
                "topics": ["ai", "telegram"],
                "license": {"spdx_id": "MIT"},
                "pushed_at": "2026-12-10T10:00:00Z",
            })
        if "/git/trees/main" in url:
            return _FakeResp(200, {
                "tree": [
                    {"type": "blob", "path": "README.md"},
                    {"type": "blob", "path": "main.py"},
                    {"type": "blob", "path": "auth/token.py"},
                    {"type": "blob", "path": "node_modules/pkg/index.js"},
                ]
            })
        if url.endswith("/readme"):
            return _FakeResp(200, {"content": readme_b64})
        if "raw.githubusercontent.com/acme/demo/main/auth/token.py" in url:
            return _FakeResp(200, text="def verify_token(tok):\n    return tok.startswith('ok_')\n")
        return _FakeResp(404)

    monkeypatch.setattr(url_mod.HTTP, "get", _fake_http_get)
    monkeypatch.setattr(
        url_mod.agnes, "generate",
        lambda msgs: json.dumps({"files": ["auth/token.py", "nonexistent.py"]}),
    )

    progress_log = []

    class _FakeBot:
        def send_message_draft(self, chat_id, draft_id, text, **kw):
            progress_log.append(text)
            return True

    msg = _ns(chat=_ns(id=70707, type="private"), from_user=_ns(id=70707), message_id=81)
    entry, progress = stream_mod.begin_stream_session(_FakeBot(), msg)
    try:
        ctx, ok_cnt, fail_cnt = url_mod.inspect_urls_for_turn(
            "https://github.com/acme/demo بخش احراز هویتش چطور کار میکنه؟",
            progress=progress,
        )
    finally:
        stream_mod._consume_active_request(entry)

    assert ok_cnt == 1 and fail_cnt == 0
    assert "acme/demo" in ctx
    assert "Demo Repo" in ctx
    assert "def verify_token" in ctx
    assert "node_modules" not in ctx
    assert any("اطلاعات مخزن دریافت شد" in p for p in progress_log)
    assert any("فایل کلیدی خوانده شد" in p for p in progress_log)


def test_generic_url_html_extraction_and_layer2_fallback(monkeypatch):
    # Case A: rich HTML direct extraction (no fallback needed)
    long_article = (
        "<html><head><title>مقاله تستی</title><meta name='description' content='توضیح کوتاه'></head>"
        "<body><nav>منو</nav><script>var x=1;</script><main><h1>تیتر اصلی</h1><p>"
        + ("این یک متن طولانی و معتبر برای تست استخراج مستقیم محتوای صفحه وب است. " * 10)
        + "</p></main></body></html>"
    ).encode("utf-8")

    monkeypatch.setattr(
        url_mod, "_safe_http_get",
        lambda url, **kw: (200, url, "text/html; charset=utf-8", long_article, ""),
    )
    ctx, ok_cnt, fail_cnt = url_mod.inspect_urls_for_turn("این لینک رو بخون https://example.com/article")
    assert ok_cnt == 1 and fail_cnt == 0
    assert "مقاله تستی" in ctx
    assert "تیتر اصلی" in ctx
    assert "var x=1" not in ctx

    # Case B: JS-only empty shell triggers Layer 2 fallback (Tavily / Jina)
    monkeypatch.setattr(
        url_mod, "_safe_http_get",
        lambda url, **kw: (200, url, "text/html", b"<html><body><div id='root'></div></body></html>", ""),
    )
    monkeypatch.setattr(url_mod, "_extract_via_tavily", lambda url: "")
    monkeypatch.setattr(url_mod, "_extract_via_jina_reader", lambda url: "# Rendered SPA Content\nFull details here.")

    ctx2, ok2, fail2 = url_mod.inspect_urls_for_turn("https://spa.example.com/app بررسی کن")
    assert ok2 == 1 and fail2 == 0
    assert "Rendered SPA Content" in ctx2


# ============================================================
# 6. Authoritative Real-Time Jalali/Gregorian Clock & Search Guard
# ============================================================
def test_jalali_clock_injection_and_datetime_search_skip(monkeypatch):
    import datetime as _dt
    import timeutil as tu
    from services import memory as mem_mod

    # Exact Jalali conversion checks (including 1403 leap year)
    assert tu.gregorian_to_jalali(2024, 3, 20) == (1403, 1, 1)
    assert tu.gregorian_to_jalali(2025, 3, 20) == (1403, 12, 30)
    assert tu.gregorian_to_jalali(2025, 3, 21) == (1404, 1, 1)
    assert tu.gregorian_to_jalali(2026, 12, 16) == (1405, 9, 25)

    fixed = _dt.datetime(2026, 12, 16, 2, 30, tzinfo=tu.IRAN_TZ)
    clock_block = tu.format_current_datetime_context(fixed)
    assert "چهارشنبه ۲۵ آذر ۱۴۰۵" in clock_block
    assert "1405/09/25" in clock_block
    assert "2026-12-16" in clock_block
    assert "02:30" in clock_block

    # Both L and Light system prompts receive the live clock block
    monkeypatch.setattr(tu, "iran_now", lambda: fixed)
    ctx_l = mem_mod.build_context("test_clock_l")
    ctx_light = mem_mod.build_context_light("test_clock_light")
    assert "1405/09/25" in ctx_l[0]["content"] and "2026-12-16" in ctx_l[0]["content"]
    assert "1405/09/25" in ctx_light[0]["content"] and "2026-12-16" in ctx_light[0]["content"]

    # Pure date/time questions skip web search completely (0 LLM calls, 0 Tavily calls)
    llm_calls = []
    monkeypatch.setattr(search_mod, "TAVILY_API_KEY", "tvly-test")
    monkeypatch.setattr(
        search_mod.agnes, "generate",
        lambda msgs: (llm_calls.append(msgs), '{"search": true, "query": "today"}')[1],
    )
    for q in ("امروز چندمه؟", "تاریخ امروز چنده؟", "امروز چه روزیه", "ساعت چنده؟", "what date is today?"):
        assert search_mod.decide_web_search(q) == (False, ""), f"Should skip search for: {q}"
    assert llm_calls == []

    # Live news/price/holiday questions containing "امروز" STILL reach decision model WITH exact date
    should, sq = search_mod.decide_web_search("قیمت دلار امروز چنده؟")
    assert should is True and sq == "today"
    assert len(llm_calls) == 1
    assert "1405/09/25" in llm_calls[0][0]["content"]


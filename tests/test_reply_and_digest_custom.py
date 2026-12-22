"""Tests for:
1. Guest Mode ignoring replies to bot-delivered Instagram posts.
2. Ignoring replies to Daily News Digest messages (marked + legacy fallback).
3. Per-group Daily Digest customization (topics, source_lang, output_lang, panel UI).
"""
from __future__ import annotations

import os
import sys
import tempfile
from types import SimpleNamespace

import pytest
from telebot.apihelper import ApiTelegramException

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config
from db import repo
from handlers import chat as chat_mod
from handlers import panel as panel_mod
from handlers import panel_ext as panel_ext_mod
from handlers import shared as shared_mod
from handlers import surfaces as surfaces_mod
from services import digest as digest_mod
from services import panel_settings as ps
from sessions import PANEL_DIGEST_CUSTOM_ADD_TOPIC, _panel_input_sessions


def _ns(**kw):
    return SimpleNamespace(**kw)


# ============================================================
# 1. Guest Mode Instagram reply suppression
# ============================================================
def test_guest_reply_to_uploaded_ig_video_is_ignored(monkeypatch):
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
        tf.write(b"fake-video-bytes")
        vpath = tf.name
    try:
        answered = []
        llm_calls = []

        class _FakeBot:
            def send_video(self, chat_id, fh, **kw):
                return _ns(
                    message_id=501,
                    video=_ns(file_id="fid_ig_vid_1", file_unique_id="uid_ig_vid_unique_1"),
                )

            def delete_message(self, chat_id, msg_id):
                pass

            def answer_guest_query(self, qid, result):
                answered.append((qid, result))

        fake_bot = _FakeBot()
        fid = surfaces_mod._upload_for_guest_reply(fake_bot, vpath, True, 99999)
        assert fid == "fid_ig_vid_1"

        monkeypatch.setattr(surfaces_mod, "get_bot_identity", lambda: {"id": 777, "username": "lbot"})
        monkeypatch.setattr(surfaces_mod.agnes, "generate", lambda *a, **k: (llm_calls.append(a), "hi")[1])

        # User replies to the bot-delivered IG video (even without via_bot/from_user matching bot)
        replied_ig = _ns(
            chat=_ns(id=-100555, type="supergroup"),
            message_id=888,
            from_user=_ns(id=42),
            via_bot=None,
            video=_ns(file_id="fid_other", file_unique_id="uid_ig_vid_unique_1"),
            photo=None,
            animation=None,
            document=None,
            text=None,
            caption="cool reel",
        )
        guest_msg = _ns(
            chat=_ns(id=-100555, type="supergroup"),
            from_user=_ns(id=42),
            text="@lbot چه خفنه این!",
            caption=None,
            guest_query_id="gq_reply_1",
            reply_to_message=replied_ig,
        )
        surfaces_mod._handle_guest_message_generic(fake_bot, guest_msg, is_light=False)
        assert answered == [], "Replying to a Guest Mode IG video must be ignored silently"
        assert llm_calls == []
    finally:
        os.unlink(vpath)


def test_guest_reply_to_via_bot_media_ignored_even_without_uid_cache(monkeypatch):
    answered = []
    llm_calls = []

    class _FakeBot:
        def answer_guest_query(self, qid, result):
            answered.append((qid, result))

    monkeypatch.setattr(surfaces_mod, "get_bot_identity", lambda: {"id": 777, "username": "lbot"})
    monkeypatch.setattr(surfaces_mod.agnes, "generate", lambda *a, **k: (llm_calls.append(a), "hi")[1])

    replied = _ns(
        chat=_ns(id=42, type="private"),
        message_id=901,
        from_user=_ns(id=42),
        via_bot=_ns(id=777),
        video=None,
        photo=[_ns(file_id="fid_p", file_unique_id="uid_never_cached")],
        animation=None,
        document=None,
        text=None,
        caption="ig post",
    )
    guest_msg = _ns(
        chat=_ns(id=42, type="private"),
        from_user=_ns(id=42),
        text="باحاله",
        caption=None,
        guest_query_id="gq_reply_2",
        reply_to_message=replied,
    )
    surfaces_mod._handle_guest_message_generic(_FakeBot(), guest_msg, is_light=False)
    assert answered == []
    assert llm_calls == []


def test_guest_reply_to_ig_with_new_ig_link_still_downloads(monkeypatch):
    downloaded = []
    answered = []

    class _FakeBot:
        def answer_guest_query(self, qid, result):
            answered.append((qid, result))

    monkeypatch.setattr(surfaces_mod, "get_bot_identity", lambda: {"id": 777, "username": "lbot"})
    monkeypatch.setattr(surfaces_mod, "OWNER_ID", 111)
    monkeypatch.setattr(surfaces_mod, "_feature_allows_surface", lambda *a, **k: True)
    monkeypatch.setattr(surfaces_mod.rate_limiter, "allow", lambda *a, **k: (True, "ok"))

    def _fake_dl(url):
        downloaded.append(url)
        return None  # triggers clean error message via _answer

    monkeypatch.setattr(surfaces_mod, "download_instagram_post", _fake_dl)

    replied = _ns(
        chat=_ns(id=42, type="private"),
        message_id=902,
        from_user=_ns(id=777),
        via_bot=_ns(id=777),
        video=_ns(file_id="fid_v", file_unique_id="uid_v_old"),
        photo=None,
        animation=None,
        document=None,
        text=None,
        caption="",
    )
    guest_msg = _ns(
        chat=_ns(id=42, type="private"),
        from_user=_ns(id=42),
        text="@lbot https://www.instagram.com/reel/AbCdEf123/",
        caption=None,
        guest_query_id="gq_new_ig",
        reply_to_message=replied,
    )
    surfaces_mod._handle_guest_message_generic(_FakeBot(), guest_msg, is_light=False)
    assert len(downloaded) == 1
    assert len(answered) == 1


def test_guest_reply_to_other_users_photo_still_answers(monkeypatch):
    answered = []

    class _FakeBot:
        def answer_guest_query(self, qid, result):
            answered.append((qid, result))

    monkeypatch.setattr(surfaces_mod, "get_bot_identity", lambda: {"id": 777, "username": "lbot"})
    monkeypatch.setattr(surfaces_mod, "_feature_allows_surface", lambda *a, **k: True)
    monkeypatch.setattr(surfaces_mod.rate_limiter, "allow", lambda *a, **k: (True, "ok"))
    monkeypatch.setattr(surfaces_mod, "maybe_web_search", lambda *a, **k: "")
    monkeypatch.setattr(surfaces_mod, "build_context", lambda mid: [{"role": "user", "content": "hi"}])
    monkeypatch.setattr(surfaces_mod.repo, "save_message", lambda *a, **k: None)
    monkeypatch.setattr(surfaces_mod.agnes, "generate", lambda *a, **k: "جواب ربات")

    replied = _ns(
        chat=_ns(id=-100999, type="supergroup"),
        message_id=303,
        from_user=_ns(id=55),
        via_bot=None,
        video=None,
        photo=[_ns(file_id="fid_user_pic", file_unique_id="uid_regular_user_pic")],
        animation=None,
        document=None,
        text=None,
        caption="عکس خودم",
    )
    guest_msg = _ns(
        chat=_ns(id=-100999, type="supergroup"),
        from_user=_ns(id=42),
        text="@lbot نظرت چیه؟",
        caption=None,
        guest_query_id="gq_normal_reply",
        reply_to_message=replied,
    )
    surfaces_mod._handle_guest_message_generic(_FakeBot(), guest_msg, is_light=False)
    assert len(answered) == 1


# ============================================================
# 2. Daily News Digest reply suppression
# ============================================================
def test_send_digest_marks_messages_in_bot_media_messages(monkeypatch):
    calls = []

    class _Bot:
        def __init__(self):
            self.n = 4000

        def send_message(self, chat_id, text, **kw):
            calls.append((chat_id, kw.get("parse_mode")))
            if kw.get("parse_mode") == "Markdown" and "BAD_MD" in text:
                raise ApiTelegramException(
                    "sendMessage",
                    _ns(status_code=400, text='{"ok":false,"error_code":400,"description":"Bad Request: can\'t parse entities"}'),
                    {"ok": False, "error_code": 400, "description": "Bad Request: can't parse entities"},
                )
            self.n += 1
            return _ns(message_id=self.n)

    fake_bot = _Bot()
    monkeypatch.setattr(digest_mod, "bot", fake_bot)

    cid = -100777111
    outcome, _ = digest_mod._send_digest_one(cid, "پرونده خبری 1405-01-01", "- خبر یک")
    assert outcome == "sent"
    assert repo.is_bot_media_message(str(cid), 4001)

    # Plain-text fallback on Markdown 400 must also mark the sent message
    outcome2, _ = digest_mod._send_digest_one(cid, "پرونده خبری 1405-01-01", "BAD_MD *broken")
    assert outcome2 == "sent"
    assert repo.is_bot_media_message(str(cid), 4002)

    # Multi-chunk profile/custom send must mark every chunk
    long_body = "\n".join(f"- bullet line {i} " + ("x" * 120) for i in range(45))
    outcome3, _ = digest_mod._send_profile_chunks(cid, "Daily News Digest 1405-01-01", long_body)
    assert outcome3 == "sent"
    assert fake_bot.n >= 4004
    for mid in range(4003, fake_bot.n + 1):
        assert repo.is_bot_media_message(str(cid), mid)


def test_chat_handler_ignores_reply_to_marked_and_legacy_digest(monkeypatch):
    bot_id = 777
    cid = -100777222
    repo.mark_bot_media_message(str(cid), 5501, kind="digest")

    # Marked digest message
    msg_marked = _ns(
        chat=_ns(id=cid, type="supergroup"),
        reply_to_message=_ns(
            message_id=5501,
            from_user=_ns(id=bot_id),
            via_bot=None,
            text="هر متنی",
            video=None, photo=None, animation=None, document=None,
        ),
    )
    assert chat_mod._is_ignored_bot_reply(msg_marked, bot_id) is True

    # Legacy Persian digest (unmarked)
    msg_legacy_fa = _ns(
        chat=_ns(id=cid, type="supergroup"),
        reply_to_message=_ns(
            message_id=5502,
            from_user=_ns(id=bot_id),
            via_bot=None,
            text="**پرونده خبری 1404-12-20**\n\n- خبر مهم",
            video=None, photo=None, animation=None, document=None,
        ),
    )
    assert chat_mod._is_ignored_bot_reply(msg_legacy_fa, bot_id) is True

    # Legacy English digest (unmarked)
    msg_legacy_en = _ns(
        chat=_ns(id=cid, type="supergroup"),
        reply_to_message=_ns(
            message_id=5503,
            from_user=_ns(id=bot_id),
            via_bot=None,
            text="Daily News Digest 1404-12-20\n\n- News item",
            video=None, photo=None, animation=None, document=None,
        ),
    )
    assert chat_mod._is_ignored_bot_reply(msg_legacy_en, bot_id) is True

    # Normal bot chat reply must NOT be ignored
    msg_normal = _ns(
        chat=_ns(id=cid, type="supergroup"),
        reply_to_message=_ns(
            message_id=5504,
            from_user=_ns(id=bot_id),
            via_bot=None,
            text="سلام! چطور کمکت کنم؟",
            video=None, photo=None, animation=None, document=None,
        ),
    )
    assert chat_mod._is_ignored_bot_reply(msg_normal, bot_id) is False


# ============================================================
# 3. Per-group Daily Digest customization & Panel UI
# ============================================================
def test_custom_digest_topics_crud():
    cid = -100888101
    ps.delete_setting(digest_mod._custom_digest_key(cid))
    assert digest_mod.get_group_custom_digest(cid) is None

    # Adding a topic initializes from defaults (2) + adds 1 = 3 and auto-enables
    saved, entry = digest_mod.add_group_custom_topic(cid, "فوتبال اروپا")
    assert saved["enabled"] is True
    assert len(saved["topics"]) == 3
    assert entry == {"title": "فوتبال اروپا", "query": "فوتبال اروپا"}

    # Pipe syntax: title | custom query
    saved, entry2 = digest_mod.add_group_custom_topic(cid, "کریپتو | Bitcoin Ethereum news")
    assert len(saved["topics"]) == 4
    assert entry2 == {"title": "کریپتو", "query": "Bitcoin Ethereum news"}

    # Fill up to max (6) and assert 7th fails
    digest_mod.add_group_custom_topic(cid, "علم و فضا")
    digest_mod.add_group_custom_topic(cid, "اقتصاد")
    with pytest.raises(ValueError):
        digest_mod.add_group_custom_topic(cid, "موضوع هفتم")

    # Delete all topics -> auto-disables
    for _ in range(6):
        saved, _ = digest_mod.remove_group_custom_topic(cid, 0)
    assert saved["topics"] == []
    assert saved["enabled"] is False

    # Reset defaults restores 2 topics
    saved = digest_mod.reset_group_custom_topics(cid)
    assert len(saved["topics"]) == 2
    ps.delete_setting(digest_mod._custom_digest_key(cid))


def test_custom_digest_source_and_output_languages(monkeypatch):
    cid = -100888102
    queries_seen = []
    prompts_seen = []

    monkeypatch.setattr(digest_mod, "TAVILY_API_KEY", "test-key")
    monkeypatch.setattr(digest_mod, "_fetch_digest_section", lambda q: (queries_seen.append(q), f"snippet for {q}")[1])

    def _fake_generate(messages):
        sys_p = messages[0]["content"]
        user_p = messages[1]["content"]
        if "web search query" in sys_p:
            if "English" in sys_p:
                return "European football"
            return "هوش مصنوعی"
        prompts_seen.append((sys_p, user_p))
        return "**1. Test Section**\n- Concrete headline."

    monkeypatch.setattr(digest_mod.agnes, "generate", _fake_generate)

    # Case A: Persian topic + English sources + English output
    cfg_en = {
        "enabled": True,
        "topics": [{"title": "فوتبال اروپا", "query": "فوتبال اروپا"}],
        "source_lang": "en",
        "output_lang": "en",
    }
    text = digest_mod.build_custom_group_digest_text(cid, cfg_en)
    assert "Concrete headline" in text
    assert queries_seen == ["European football latest news today"]
    assert prompts_seen[-1][0].startswith(digest_mod.DIGEST_CUSTOM_PROMPT_EN)
    assert "STRICT SAME-DAY NEWS ONLY" in prompts_seen[-1][0]

    # Case B: English topic + Persian sources + Persian output
    queries_seen.clear()
    cfg_fa = {
        "enabled": True,
        "topics": [{"title": "AI", "query": "Artificial Intelligence"}],
        "source_lang": "fa",
        "output_lang": "fa",
    }
    text2 = digest_mod.build_custom_group_digest_text(cid, cfg_fa)
    assert text2
    assert queries_seen == ["هوش مصنوعی اخبار امروز"]
    assert prompts_seen[-1][0].startswith(digest_mod.DIGEST_CUSTOM_PROMPT_FA)
    assert "STRICT SAME-DAY NEWS ONLY" in prompts_seen[-1][0]

    # Case C: Both sources -> 2 queries (1 FA + 1 EN)
    queries_seen.clear()
    cfg_both = {
        "enabled": True,
        "topics": [{"title": "AI", "query": "Artificial Intelligence"}],
        "source_lang": "both",
        "output_lang": "fa",
    }
    digest_mod.build_custom_group_digest_text(cid, cfg_both)
    assert len(queries_seen) == 2
    assert any("اخبار" in q for q in queries_seen)
    assert any("news" in q.lower() for q in queries_seen)


def test_custom_digest_no_source_rule(monkeypatch):
    cid = -100888103
    llm_called = []
    monkeypatch.setattr(digest_mod, "TAVILY_API_KEY", "test-key")
    monkeypatch.setattr(digest_mod, "_fetch_digest_section", lambda q: "")
    monkeypatch.setattr(digest_mod.agnes, "generate", lambda *a, **k: (llm_called.append(a), "should not run")[1])

    cfg = {
        "enabled": True,
        "topics": [{"title": "AI", "query": "AI news"}],
        "source_lang": "en",
        "output_lang": "en",
    }
    assert digest_mod.build_custom_group_digest_text(cid, cfg) == ""
    assert llm_called == [], "No-source rule: LLM must NEVER be called if all searches returned empty"


def test_run_digest_cycle_separates_custom_standard_and_off(monkeypatch):
    gid_custom = "-100888201"
    gid_std = "-100888202"
    gid_off = "-100888203"

    for gid, title in [(gid_custom, "CustomGrp"), (gid_std, "StdGrp"), (gid_off, "OffGrp")]:
        repo.upsert_known_chat(gid, "supergroup", "", title)

    digest_mod.save_group_custom_digest(gid_custom, {
        "enabled": True,
        "topics": [{"title": "Crypto", "query": "Bitcoin"}],
        "source_lang": "en",
        "output_lang": "en",
    })
    # Even if off group has custom config saved, mode=off must win
    digest_mod.save_group_custom_digest(gid_off, {
        "enabled": True,
        "topics": [{"title": "Tech", "query": "Tech"}],
        "source_lang": "en",
        "output_lang": "en",
    })

    sent_msgs = []

    class _FakeBot:
        def __init__(self):
            self.mid = 9000

        def send_message(self, chat_id, text, **kw):
            self.mid += 1
            sent_msgs.append((str(chat_id), text))
            return _ns(message_id=self.mid)

    monkeypatch.setattr(digest_mod, "bot", _FakeBot())
    monkeypatch.setattr(digest_mod, "TAVILY_API_KEY", "test-key")
    monkeypatch.setattr(digest_mod, "fetch_all_group_ids", lambda: [gid_custom, gid_std, gid_off])
    monkeypatch.setattr(digest_mod.tavily_budget, "remaining", lambda: 500)
    monkeypatch.setattr(digest_mod, "_fetch_digest_section", lambda q: f"results for {q}")
    monkeypatch.setattr(
        digest_mod.agnes,
        "generate",
        lambda msgs: "**1. Crypto**\n- BTC rose today." if "English" in msgs[0]["content"] else "**۱. خبر**\n- خبر استاندارد.",
    )
    monkeypatch.setattr(
        ps,
        "get_digest_modes",
        lambda: {gid_custom: ("standard", None), gid_std: ("standard", None), gid_off: ("off", None)},
    )
    monkeypatch.setattr(repo, "deliveries_for_date", lambda today: {})
    monkeypatch.setattr(repo, "record_digest_delivery", lambda *a, **k: None)
    monkeypatch.setattr(repo, "record_digest_skip", lambda *a, **k: None)

    try:
        report = digest_mod.run_digest_cycle(triggered_by="test_custom")
        assert report["sent"] == 2
        assert report["skipped_off"] == 1
        by_chat = {cid: txt for cid, txt in sent_msgs}
        assert gid_custom in by_chat
        assert "Daily News Digest" in by_chat[gid_custom]
        assert "BTC rose today" in by_chat[gid_custom]
        assert gid_std in by_chat
        assert "پرونده خبری" in by_chat[gid_std]
        assert gid_off not in by_chat
    finally:
        ps.delete_setting(digest_mod._custom_digest_key(gid_custom))
        ps.delete_setting(digest_mod._custom_digest_key(gid_off))


def test_panel_ext_custom_digest_ui_and_security(monkeypatch):
    admin_uid = 990001
    stranger_uid = 990002
    gid = -100888301
    repo.upsert_known_chat(str(gid), "supergroup", "", "NewsGroup")
    ps.delete_setting(digest_mod._custom_digest_key(gid))

    monkeypatch.setattr(config, "OWNER_ID", admin_uid)
    monkeypatch.setattr(shared_mod, "OWNER_ID", admin_uid)
    monkeypatch.setattr(shared_mod, "ADMIN_IDS", {admin_uid})
    monkeypatch.setattr(panel_mod, "is_admin", lambda u: u == admin_uid)
    monkeypatch.setattr(panel_ext_mod, "is_admin", lambda u: u == admin_uid)
    monkeypatch.setattr(panel_ext_mod, "is_owner", lambda u: u == admin_uid)

    edits = []
    acks = []
    replies = []

    class _FakeBot:
        def edit_message_text(self, text, **kw):
            edits.append((text, kw.get("reply_markup")))

        def answer_callback_query(self, cid, text=None, **kw):
            acks.append((cid, text))

        def send_message(self, chat_id, text, **kw):
            replies.append((chat_id, text))
            return _ns(message_id=1)

        def reply_to(self, message, text, **kw):
            replies.append((message.chat.id, text))
            return _ns(message_id=2)

    # Locate the registered pnl_x_* handler before monkeypatching bot
    ext_handler = None
    for h in panel_mod.bot.callback_query_handlers:
        fn = h["function"]
        if fn.__name__ == "handle_panel_ext":
            ext_handler = fn
            break
    assert ext_handler is not None

    fake_bot = _FakeBot()
    monkeypatch.setattr(panel_ext_mod, "bot", fake_bot)
    monkeypatch.setattr(panel_mod, "bot", fake_bot)

    def _call(uid, data):
        return _ns(
            id="cb1",
            data=data,
            from_user=_ns(id=uid),
            message=_ns(chat=_ns(id=uid, type="private"), message_id=10),
        )

    try:
        # 1. Non-admin is silently rejected (no edit, empty ack)
        ext_handler(_call(stranger_uid, f"pnl_x_dgc_{gid}"))
        assert edits == []
        assert acks == [("cb1", None)]

        # 2. Admin opens custom digest panel
        ext_handler(_call(admin_uid, f"pnl_x_dgc_{gid}"))
        assert len(edits) == 1
        assert "شخصی‌سازی دایجست گروه" in edits[-1][0]

        # 3. Admin switches source_lang -> en and output_lang -> en
        ext_handler(_call(admin_uid, f"pnl_x_dgcsrc_{gid}_en"))
        ext_handler(_call(admin_uid, f"pnl_x_dgcout_{gid}_en"))
        cfg = digest_mod.get_group_custom_digest(gid)
        assert cfg["enabled"] is True
        assert cfg["source_lang"] == "en"
        assert cfg["output_lang"] == "en"

        # 4. Admin starts add-topic flow and types a topic
        ext_handler(_call(admin_uid, f"pnl_x_dgcadd_{gid}"))
        sess = _panel_input_sessions.pop(admin_uid)
        assert sess["state"] == PANEL_DIGEST_CUSTOM_ADD_TOPIC
        assert sess["cid"] == gid

        msg = _ns(from_user=_ns(id=admin_uid), chat=_ns(id=admin_uid, type="private"), text="فناوری کوانتومی")
        assert panel_ext_mod.handle_ext_text_input(msg, sess) is True
        cfg2 = digest_mod.get_group_custom_digest(gid)
        assert any(t["title"] == "فناوری کوانتومی" for t in cfg2["topics"])

        # 5. Admin deletes first topic
        before_count = len(cfg2["topics"])
        ext_handler(_call(admin_uid, f"pnl_x_dgcdel_{gid}_0"))
        cfg3 = digest_mod.get_group_custom_digest(gid)
        assert len(cfg3["topics"]) == before_count - 1
    finally:
        ps.delete_setting(digest_mod._custom_digest_key(gid))

"""Tests for Phase 1 Product UX upgrades:
1. Interactive /start Welcome Hub (private & group) + Group Welcome Card (my_chat_member).
2. /mode Persona Switcher (per-user in private, admin-gated per-group, dynamic model + Mehdi identity).
3. Voice & Audio transcription (STT endpoint + multimodal fallback + replied-to group voice summarization).
4. Document / PDF / DOCX / XLSX / Code extraction & chat pipeline integration (incl. replied-to group docs).
"""
from __future__ import annotations

import io
import os
import sys
import zipfile
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ai import agnes
from handlers import basics as basics_mod
from handlers import chat as chat_mod
from handlers import guard as guard_mod
from services import inputs as input_svc
from services import memory as memory_mod
from services import panel_settings as ps
from services import personas as persona_svc


def _ns(**kw):
    return SimpleNamespace(**kw)


def _make_docx_bytes(paragraphs: list[str]) -> bytes:
    buf = io.BytesIO()
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", xml)
    return buf.getvalue()


def _make_xlsx_bytes(rows: list[list[str]]) -> bytes:
    buf = io.BytesIO()
    strings = []
    idx_map = {}

    def _si(val):
        if val not in idx_map:
            idx_map[val] = len(strings)
            strings.append(val)
        return idx_map[val]

    sheet_rows = []
    for r_idx, row in enumerate(rows, 1):
        cells = "".join(
            f'<c r="A{r_idx}" t="s"><v>{_si(v)}</v></c>' for v in row
        )
        sheet_rows.append(f'<row r="{r_idx}">{cells}</row>')

    ss_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + "".join(f"<si><t>{s}</t></si>" for s in strings)
        + "</sst>"
    )
    sh_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>" + "".join(sheet_rows) + "</sheetData></worksheet>"
    )
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("xl/sharedStrings.xml", ss_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sh_xml)
    return buf.getvalue()


# ============================================================
# 1. Interactive /start Welcome Hub & Group Welcome Card
# ============================================================
def test_start_hub_private_and_group(monkeypatch):
    sent = []
    monkeypatch.setattr(basics_mod, "get_bot_identity", lambda: {"id": 999, "username": "l_detective_bot"})
    monkeypatch.setattr(basics_mod, "MINIAPP_PUBLIC_URL", "https://games.example.com")
    monkeypatch.setattr(basics_mod, "_safe_reply_to", lambda b, m, txt, **kw: sent.append((txt, kw.get("reply_markup"))))

    # Private /start
    msg_priv = _ns(chat=_ns(id=501, type="private"), from_user=_ns(id=501))
    basics_mod.handle_start(msg_priv)
    assert len(sent) == 1
    txt, kb = sent[0]
    assert "سالن بازی" in txt
    assert "ویس" in txt
    btn_data = [b.callback_data or b.url or (b.web_app.url if b.web_app else "") for row in kb.keyboard for b in row]
    assert "https://games.example.com" in btn_data
    assert "https://t.me/l_detective_bot?startgroup=true" in btn_data
    assert "start_hub_mode" in btn_data
    assert "start_hub_guide" in btn_data

    # Group /start
    sent.clear()
    msg_grp = _ns(chat=_ns(id=-100501, type="supergroup"), from_user=_ns(id=501))
    basics_mod.handle_start(msg_grp)
    txt_g, kb_g = sent[0]
    assert "@l_detective_bot" in txt_g
    btn_g = [b.callback_data or b.url for row in kb_g.keyboard for b in row]
    assert "https://t.me/l_detective_bot?startapp=g-100501" in btn_g


def test_group_welcome_card_fires_only_on_fresh_join(monkeypatch):
    sent = []
    monkeypatch.setattr(guard_mod, "get_bot_identity", lambda: {"id": 999, "username": "l_bot"})
    monkeypatch.setattr(guard_mod, "MINIAPP_PUBLIC_URL", "https://games.example.com")
    monkeypatch.setattr(
        guard_mod, "bot",
        _ns(send_message=lambda cid, txt, **kw: sent.append((cid, txt, kw.get("reply_markup")))),
    )

    # Freshly added to supergroup -> sends welcome card
    upd_join = _ns(
        chat=_ns(id=-100991, type="supergroup", username=None, title="TestGrp"),
        old_chat_member=_ns(status="left"),
        new_chat_member=_ns(status="member"),
    )
    guard_mod.handle_bot_added_to_group(upd_join)
    assert len(sent) == 1
    assert sent[0][0] == -100991
    assert "سلام به همه" in sent[0][1]

    # Promoted from member -> administrator should NOT re-send welcome card
    sent.clear()
    upd_promo = _ns(
        chat=_ns(id=-100991, type="supergroup", username=None, title="TestGrp"),
        old_chat_member=_ns(status="member"),
        new_chat_member=_ns(status="administrator"),
    )
    guard_mod.handle_bot_added_to_group(upd_promo)
    assert sent == []


# ============================================================
# 2. Persona / Mode Switcher (/mode)
# ============================================================
def test_persona_persistence_prompt_and_group_admin_guard(monkeypatch):
    uid = 70101
    gid = -10070101
    ps.delete_setting(f"persona.user.{uid}")
    ps.delete_setting(f"persona.chat.{gid}")

    try:
        # Default is 'l'
        assert persona_svc.resolve_persona(uid, uid, is_private=True) == "l"
        persona_svc.set_user_persona(uid, "coder")
        assert persona_svc.resolve_persona(uid, uid, is_private=True) == "coder"

        # build_context injects coder persona + Mehdi creator + live active model
        ctx = memory_mod.build_context(str(uid), model_name="gpt-4o-test", persona_key="coder")
        sys_txt = ctx[0]["content"]
        assert "software engineer" in sys_txt.lower()
        assert "@mehdiCLI" in sys_txt
        assert 'underlying model is "gpt-4o-test"' in sys_txt

        # Group mode callback: regular member denied, group admin allowed
        edits = []
        acks = []

        class _FakeBot:
            def __init__(self, status="member"):
                self._status = status

            def get_chat_member(self, cid, u):
                return _ns(status=self._status)

            def edit_message_text(self, text, **kw):
                edits.append(text)

            def answer_callback_query(self, cid, text=None, **kw):
                acks.append((text, kw.get("show_alert", False)))

        monkeypatch.setattr(basics_mod, "is_admin", lambda u: False)
        monkeypatch.setattr(basics_mod, "bot", _FakeBot(status="member"))

        call_member = _ns(
            id="c1",
            data="mode_set_assistant",
            from_user=_ns(id=70102),
            message=_ns(chat=_ns(id=gid, type="supergroup"), message_id=10),
        )
        basics_mod.handle_hub_and_mode_callback(call_member)
        assert persona_svc.get_group_persona(gid) == "l"
        assert any("ادمین" in (t or "") for t, _ in acks)

        monkeypatch.setattr(basics_mod, "bot", _FakeBot(status="administrator"))
        basics_mod.handle_hub_and_mode_callback(call_member)
        assert persona_svc.get_group_persona(gid) == "assistant"
        assert len(edits) == 1
    finally:
        ps.delete_setting(f"persona.user.{uid}")
        ps.delete_setting(f"persona.chat.{gid}")


# ============================================================
# 3. Voice / Audio Transcription & Group Replied-To Voice
# ============================================================
def test_transcribe_audio_stt_and_multimodal_fallback(monkeypatch):
    # Path 1: STT endpoint succeeds
    class _OkSTT:
        status_code = 200
        encoding = "utf-8"

        def json(self):
            return {"text": "سلام ال، وضعیت هوا چطوره؟"}

    monkeypatch.setattr(input_svc, "STT_API_BASE", "https://stt.example.com/v1")
    monkeypatch.setattr(input_svc, "STT_API_KEY", "sk-stt")
    monkeypatch.setattr(input_svc.HTTP, "post", lambda *a, **k: _OkSTT())

    tr, err = input_svc.transcribe_audio(b"OggS-fake-audio", "voice.ogg", "audio/ogg")
    assert err == ""
    assert tr == "سلام ال، وضعیت هوا چطوره؟"

    # Path 2: STT returns 404 -> falls back to agnes_vision multimodal input_audio
    class _FailSTT:
        status_code = 404
        text = "not found"

    monkeypatch.setattr(input_svc.HTTP, "post", lambda *a, **k: _FailSTT())
    captured_vis = []
    monkeypatch.setattr(
        input_svc.agnes_vision,
        "generate",
        lambda msgs: (captured_vis.append(msgs), "متن استخراج شده از ویژن")[1],
    )
    tr2, err2 = input_svc.transcribe_audio(b"OggS-fake-audio", "voice.ogg", "audio/ogg")
    assert err2 == ""
    assert tr2 == "متن استخراج شده از ویژن"
    assert captured_vis and captured_vis[0][1]["content"][1]["type"] == "input_audio"


def test_transcribe_audio_skips_claude_rejects_refusals_uses_cloudflare_and_sr_fallback(monkeypatch):
    from types import SimpleNamespace
    from services import llm_profiles as lp

    # 1. Refusal detector & non-audio model filter
    assert input_svc._looks_like_audio_refusal("I don't see an audio file attached. It may not have been uploaded.") is True
    assert input_svc._looks_like_audio_refusal("فایل صوتی ارسال نشده است.") is True
    assert input_svc._looks_like_audio_refusal("سلام بچه‌ها فردا ساعت پنج قراره بریم سینما") is False
    assert input_svc._model_blocks_audio("claude-haiku-5.5") is True
    assert input_svc._model_blocks_audio("deepseek-v4.1-flash-1017") is True
    assert input_svc._model_blocks_audio("gemini-2.5-flash") is False

    # 2. Tier 2: Saved Cloudflare profile transcribes via @cf/openai/whisper-large-v3-turbo when /audio/transcriptions 404s
    monkeypatch.setattr(input_svc, "STT_API_BASE", "https://freemodel.in/v1")
    monkeypatch.setattr(input_svc, "STT_API_KEY", "sk-fm")
    monkeypatch.setattr(lp, "list_profiles", lambda: [
        {"id": "p_cf", "endpoint": "https://api.cloudflare.com/client/v4/accounts/acc99/ai/v1", "api_key": "cf-tok", "model": "@cf/black-forest-labs/flux-1-schnell", "kind": "image"},
    ])

    def _fake_post(url, *a, **kw):
        if "whisper-large-v3-turbo" in url:
            return SimpleNamespace(status_code=200, encoding="utf-8", json=lambda: {"success": True, "result": {"text": "ویس با کلادفلر ویسپر ترنسکرایب شد"}})
        return SimpleNamespace(status_code=404, text="not found")

    monkeypatch.setattr(input_svc.HTTP, "post", _fake_post)
    tr_cf, err_cf = input_svc.transcribe_audio(b"OggS-real-audio", "voice.ogg", "audio/ogg")
    assert err_cf == ""
    assert tr_cf == "ویس با کلادفلر ویسپر ترنسکرایب شد"

    # 3. When Cloudflare returns 429 AND agnes_vision is claude-haiku-5.5 -> skips Claude and uses Tier 4 SpeechRecognition!
    monkeypatch.setattr(input_svc.HTTP, "post", lambda url, *a, **kw: SimpleNamespace(status_code=429 if "cloudflare" in url else 404, text="429"))
    monkeypatch.setattr(input_svc.agnes_vision, "chat_model", "claude-haiku-5.5")
    claude_called = []
    monkeypatch.setattr(input_svc.agnes_vision, "generate", lambda msgs: (claude_called.append(1), "I don't see an audio file")[1])
    monkeypatch.setattr(input_svc, "_transcribe_via_speech_recognition", lambda b, fn="voice.ogg": "سلام این تست ویس فارسی است")

    tr_sr, err_sr = input_svc.transcribe_audio(b"OggS-real-audio", "voice.ogg", "audio/ogg")
    assert err_sr == ""
    assert tr_sr == "سلام این تست ویس فارسی است"
    assert claude_called == []  # Claude was never mistakenly called with input_audio!


# ============================================================
# 4. Document Extraction (TXT/Code, DOCX, XLSX, PDF fallback, Guards)
# ============================================================
def test_document_extractors_and_safety_guards():
    # Plain code / Persian UTF-8
    code = b"def greet():\n    return '\xd8\xb3\xd9\x84\xd8\xa7\xd9\x85'\n"
    txt, meta, err = input_svc.extract_document_text(code, "app.py", "text/x-python")
    assert err == ""
    assert "def greet" in txt and "سلام" in txt

    # DOCX extraction
    docx_bytes = _make_docx_bytes(["قرارداد همکاری", "ماده اول: تعهدات طرفین"])
    txt_d, _, err_d = input_svc.extract_document_text(docx_bytes, "contract.docx")
    assert err_d == ""
    assert "قرارداد همکاری" in txt_d and "ماده اول" in txt_d

    # XLSX extraction
    xlsx_bytes = _make_xlsx_bytes([["نام", "مبلغ"], ["علی", "۵۰۰"]])
    txt_x, _, err_x = input_svc.extract_document_text(xlsx_bytes, "budget.xlsx")
    assert err_x == ""
    assert "نام | مبلغ" in txt_x and "علی | ۵۰۰" in txt_x

    # Simple uncompressed PDF fallback extraction
    fake_pdf = b"%PDF-1.4\n1 0 obj\n<< /Type /Page >>\nstream\nBT (Hello PDF Report) Tj ET\nendstream\nendobj\n%%EOF"
    txt_p, meta_p, err_p = input_svc.extract_document_text(fake_pdf, "report.pdf", "application/pdf")
    assert err_p == ""
    assert "Hello PDF Report" in txt_p

    # Unsupported binary rejected cleanly
    txt_u, _, err_u = input_svc.extract_document_text(b"\x7fELF\x00\x01", "program.exe", "application/octet-stream")
    assert txt_u is None and "پشتیبانی نمی‌شود" in err_u

    # Oversize truncation
    huge_txt = ("A" * (input_svc.DOC_MAX_CHARS + 500)).encode("utf-8")
    txt_h, meta_h, err_h = input_svc.extract_document_text(huge_txt, "big.txt", "text/plain")
    assert err_h == "" and meta_h["truncated"] is True and len(txt_h) < len(huge_txt)


# ============================================================
# 5. End-to-End Chat Pipeline: Replied-To Group Voice & Document
# ============================================================
def test_chat_pipeline_handles_replied_group_voice_and_direct_doc(monkeypatch):
    streamed_payloads = []

    class _FakeBot:
        def send_chat_action(self, *a, **k):
            pass

        def edit_message_text(self, *a, **k):
            pass

        def get_file(self, fid):
            return _ns(file_path=f"files/{fid}", file_size=100)

    monkeypatch.setattr(chat_mod, "bot", _FakeBot())
    monkeypatch.setattr(chat_mod, "get_bot_identity", lambda: {"id": 999, "username": "lbot"})
    monkeypatch.setattr(chat_mod, "_safe_reply_to", lambda b, m, t, **k: _ns(message_id=77))
    monkeypatch.setattr(chat_mod, "is_admin", lambda u: True)
    monkeypatch.setattr(chat_mod, "_is_ignored_bot_reply", lambda *a, **k: False)
    monkeypatch.setattr(chat_mod.ps, "feature_gate_message", lambda *a, **k: True)
    monkeypatch.setattr(chat_mod, "rate_limited_reply", lambda *a, **k: True)
    monkeypatch.setattr(chat_mod.ps, "save_memory_guarded", lambda *a, **k: 1)
    monkeypatch.setattr(chat_mod, "maybe_web_search_with_status", lambda *a, **k: "")
    monkeypatch.setattr(chat_mod, "_inject_user_profile", lambda *a, **k: None)
    monkeypatch.setattr(chat_mod, "maybe_summarize", lambda *a, **k: None)
    monkeypatch.setattr(chat_mod, "finalize_message", lambda *a, **k: None)
    monkeypatch.setattr(chat_mod.fact_extractor, "submit", lambda *a, **k: None)
    monkeypatch.setattr(chat_mod, "build_context", lambda mid, **kw: [])
    monkeypatch.setattr(
        chat_mod,
        "stream_to_telegram",
        lambda msg, messages, pid, **kw: (streamed_payloads.append(messages[-1]["content"][0]["text"]), ("ok", None, [(1, 2)]))[1],
    )

    # A. Group member replies "ال" to someone else's voice message -> transcribes & summarizes!
    monkeypatch.setattr(input_svc, "download_telegram_file", lambda *a, **k: (b"OggS-audio", ""))
    monkeypatch.setattr(input_svc, "transcribe_audio", lambda *a, **k: ("جلسه فردا ساعت ده صبح برگزار میشه", ""))

    replied_voice_msg = _ns(
        message_id=50,
        from_user=_ns(id=200),
        via_bot=None,
        voice=_ns(file_id="vf1", duration=15, file_size=5000, mime_type="audio/ogg"),
        audio=None,
        document=None,
        photo=None,
        video=None,
        animation=None,
        text=None,
    )
    grp_reply = _ns(
        chat=_ns(id=-100333, type="supergroup"),
        from_user=_ns(id=300, first_name="مهدی"),
        content_type="text",
        text="ال",
        caption=None,
        reply_to_message=replied_voice_msg,
        message_id=51,
    )
    chat_mod.handle_all_messages(grp_reply)
    assert len(streamed_payloads) == 1
    assert "جلسه فردا ساعت ده صبح" in streamed_payloads[-1]

    # B. Private user drops a Python code file directly -> extracts & injects into prompt!
    monkeypatch.setattr(input_svc, "download_telegram_file", lambda *a, **k: (b"print(1/0)\n", ""))
    doc_msg = _ns(
        chat=_ns(id=300, type="private"),
        from_user=_ns(id=300, first_name="مهدی"),
        content_type="document",
        text=None,
        caption="باگش چیه؟",
        document=_ns(file_id="df1", file_name="buggy.py", file_size=20, mime_type="text/x-python"),
        reply_to_message=None,
        message_id=52,
    )
    chat_mod.handle_all_messages(doc_msg)
    assert len(streamed_payloads) == 2
    assert "<attached_document filename=\"buggy.py\">" in streamed_payloads[-1]
    assert "print(1/0)" in streamed_payloads[-1]
    assert "باگش چیه؟" in streamed_payloads[-1]


def test_private_sessions_full_lifecycle(monkeypatch):
    """Regression test: /new, /session (list/new/switch/rename/delete),
    inline hub callbacks (start_hub_sessions / start_hub_new_session / sessw_ / start_hub_sdel_),
    and stale 'deleted' pointer recovery in _resolve_private_session."""
    from db import repo
    from handlers import basics as basics_mod
    from handlers import shared as shared_mod

    uid = 99123456
    sent_msgs = []
    edited_msgs = []
    answered = []

    monkeypatch.setattr(
        basics_mod, "_safe_reply_to",
        lambda b, m, text, **kw: sent_msgs.append((m.chat.id, text, kw)),
    )
    monkeypatch.setattr(
        basics_mod.bot, "send_message",
        lambda cid, text, **kw: sent_msgs.append((cid, text, kw)),
    )
    monkeypatch.setattr(
        basics_mod.bot, "edit_message_text",
        lambda text, **kw: edited_msgs.append((text, kw)),
    )
    monkeypatch.setattr(
        basics_mod.bot, "answer_callback_query",
        lambda cid, text=None, **kw: answered.append((cid, text, kw)),
    )

    # Clean slate for test user
    for sid, _t, _c in repo.list_sessions(uid, 50):
        repo.delete_session(uid, sid)

    def _msg(text, chat_type="private"):
        return _ns(
            chat=_ns(id=uid if chat_type == "private" else -100555, type=chat_type),
            from_user=_ns(id=uid, first_name="مهدی"),
            text=text,
            message_id=100,
        )

    # 1. /new creates & activates a session (no NameError!)
    basics_mod.handle_new_session(_msg("/new پروژه اول"))
    assert sent_msgs and "پروندهٔ جدید باز شد" in sent_msgs[-1][1]
    assert "پروژه اول" in sent_msgs[-1][1]
    sid1 = repo.get_active_session(uid)
    assert sid1 and sid1 != "deleted"

    # 2. /session new creates a second session
    basics_mod.handle_session_command(_msg("/session new پروژه دوم"))
    sid2 = repo.get_active_session(uid)
    assert sid2 and sid2 != sid1

    # 3. /session lists both sessions with inline switch + delete + new buttons
    sent_msgs.clear()
    basics_mod.handle_session_command(_msg("/session"))
    assert sent_msgs and sid1 in sent_msgs[-1][1] and sid2 in sent_msgs[-1][1]
    kb = sent_msgs[-1][2]["reply_markup"]
    cb_datas = [btn.callback_data for row in kb.keyboard for btn in row]
    assert f"sessw_{uid}_{sid1}" in cb_datas
    assert f"start_hub_sdel_{sid1}" in cb_datas
    assert "start_hub_new_session" in cb_datas

    # 4. Inline switch (sessw_) switches active session and updates markup in place
    call_sw = _ns(
        id="c1",
        data=f"sessw_{uid}_{sid1}",
        from_user=_ns(id=uid),
        message=_ns(chat=_ns(id=uid, type="private"), message_id=200),
    )
    basics_mod.handle_session_switch(call_sw)
    assert repo.get_active_session(uid) == sid1
    assert edited_msgs

    # 5. Foreign user cannot switch someone else's session
    call_other = _ns(
        id="c2",
        data=f"sessw_{uid}_{sid2}",
        from_user=_ns(id=uid + 1),
        message=_ns(chat=_ns(id=uid, type="private"), message_id=200),
    )
    basics_mod.handle_session_switch(call_other)
    assert repo.get_active_session(uid) == sid1

    # 6. Inline create new session (start_hub_new_session) & inline delete (start_hub_sdel_)
    call_new = _ns(
        id="c3",
        data="start_hub_new_session",
        from_user=_ns(id=uid),
        message=_ns(chat=_ns(id=uid, type="private"), message_id=200),
    )
    basics_mod.handle_hub_and_mode_callback(call_new)
    sid3 = repo.get_active_session(uid)
    assert sid3 not in (sid1, sid2, None, "deleted")

    call_del = _ns(
        id="c4",
        data=f"start_hub_sdel_{sid3}",
        from_user=_ns(id=uid),
        message=_ns(chat=_ns(id=uid, type="private"), message_id=200),
    )
    basics_mod.handle_hub_and_mode_callback(call_del)
    assert not repo.session_exists(uid, sid3)

    # 7. Rename & delete via /session command
    basics_mod.handle_session_command(_msg(f"/session {sid1} نام جدید"))
    titles = {r[0]: r[1] for r in repo.list_sessions(uid, 20)}
    assert titles[sid1] == "نام جدید"
    basics_mod.handle_session_command(_msg(f"/session delete {sid1}"))
    assert not repo.session_exists(uid, sid1)

    # 8. Stale 'deleted' active pointer recovers cleanly in _resolve_private_session
    with repo._write_lock:
        c = repo._connect()
        c.execute(
            "INSERT INTO user_active_sessions (user_id, active_session_id) VALUES (?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET active_session_id = excluded.active_session_id",
            (uid, "ghost999"),
        )
        c.commit()
    assert repo.get_active_session(uid) == "deleted"
    resolved_sid, mem_id = shared_mod._resolve_private_session(uid, "سلام تست جدید")
    assert resolved_sid and resolved_sid != "deleted"
    assert mem_id == f"{uid}#{resolved_sid}"

    # Cleanup
    for sid, _t, _c in repo.list_sessions(uid, 50):
        repo.delete_session(uid, sid)

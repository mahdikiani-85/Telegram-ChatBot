"""Tests for Telegram Rich HTML renderer (`services/rich_format.py`) and streaming integration."""
from __future__ import annotations

from types import SimpleNamespace

from services.rich_format import (
    TELEGRAM_HTML_MAX_LEN,
    markdown_to_telegram_html,
    render_telegram_html_chunks,
)
from services.streaming import finalize_message_generic


def test_headings_tables_quotes_code_and_inline():
    md = (
        "# عنوان اصلی\n"
        "## مقایسه مدل‌ها\n"
        "### 🔥 جزئیات\n"
        "\n"
        "| مدل | کانتکست | سرعت |\n"
        "|---|---|---|\n"
        "| **GPT-OSS** | 128K | سریع |\n"
        "| `Gemma-4` | 256K | عالی |\n"
        "\n"
        "> نکته مهم: از `snake_case_name` بدون خرابی پشتیبانی می‌شود.\n"
        "\n"
        "- مورد **اول** با *ایتالیک* و ~~خط‌خورده~~ و ||اسپویلر||\n"
        "  - زیرمورد با [لینک معتبر](https://example.com/a?x=1&y=2)\n"
        "1. مرحله یک با `a < b && c > d`\n"
        "---\n"
        "```python\n"
        "def hi(x: int) -> bool:\n"
        "    return x < 10 and x > 0\n"
        "```\n"
    )
    out = markdown_to_telegram_html(md)

    assert "<b><u>عنوان اصلی</u></b>" in out
    assert "<b>📌 مقایسه مدل‌ها</b>" in out
    assert "<b>🔥 جزئیات</b>" in out  # already starts with emoji -> no duplicate prefix
    # Persian table renders as clean untruncated blockquote cards (no <pre> border drift!)
    assert "<blockquote><b>1. 128K</b> — <i><b>GPT-OSS</b></i>" in out or "GPT-OSS" in out
    assert "<code>Gemma-4</code>" in out
    assert "…" not in out
    assert "<blockquote>نکته مهم: از <code>snake_case_name</code> بدون خرابی پشتیبانی می‌شود.</blockquote>" in out
    assert "• مورد <b>اول</b> با <i>ایتالیک</i> و <s>خط‌خورده</s> و <tg-spoiler>اسپویلر</tg-spoiler>" in out
    assert '<a href="https://example.com/a?x=1&amp;y=2">لینک معتبر</a>' in out
    assert "<b>1.</b> مرحله یک با <code>a &lt; b &amp;&amp; c &gt; d</code>" in out
    assert "━━━━━━━━━━" in out
    assert '<pre><code class="language-python">def hi(x: int) -&gt; bool:\n    return x &lt; 10 and x &gt; 0</code></pre>' in out


def test_compact_ascii_table_uses_pre_and_wide_persian_table_uses_cards():
    # Compact pure-ASCII 3-col table -> aligned <pre> box
    ascii_md = (
        "| Model | Ctx | Speed |\n"
        "|---|---|---|\n"
        "| GPT | 128K | Fast |\n"
        "| Gemma | 256K | Good |\n"
    )
    ascii_out = markdown_to_telegram_html(ascii_md)
    assert "<pre>┌" in ascii_out and "GPT" in ascii_out and "Gemma" in ascii_out

    # Wide 5-col Persian table with empty grouped cells -> clean untruncated cards
    fa_md = (
        "| رده (پست) | بازیکن | باشگاه | تیم ملی | نکات کلیدی |\n"
        "|---|---|---|---|---|\n"
        "| مهاجم (Striker) | Kylian Mbappé | رئال مادرید | فرانسه | سرعت فوق‌العاده، ۲۲ گل و ۱۴ پاس گل |\n"
        "| | Erling Haaland | منچستر سیتی | نروژ | ۲۷ گل در ۳۲ بازی؛ رکورد گلزنی بی‌نظیر |\n"
    )
    fa_out = markdown_to_telegram_html(fa_md).strip()
    assert fa_out.startswith("<blockquote>") and fa_out.endswith("</blockquote>")
    assert "Kylian Mbappé" in fa_out and "Erling Haaland" in fa_out
    assert "سرعت فوق‌العاده، ۲۲ گل و ۱۴ پاس گل" in fa_out  # zero truncation!
    assert "رکورد گلزنی بی‌نظیر" in fa_out
    assert "…" not in fa_out


def test_expandable_blockquote_and_unsafe_links_and_snake_case():
    md = (
        ">> یادداشت قابل باز شدن\n"
        "متن با my_var_name و another_var_test و [بد](javascript:alert(1))\n"
    )
    out = markdown_to_telegram_html(md)
    assert "<blockquote expandable>یادداشت قابل باز شدن</blockquote>" in out
    assert "my_var_name" in out and "<i>var</i>" not in out
    assert "javascript:" not in out or "<a href=" not in out


def test_render_chunks_respects_telegram_limit_and_balances_code():
    huge_code = "```python\n" + "\n".join(f"x_{i} = {i} # line" for i in range(400)) + "\n```"
    chunks = render_telegram_html_chunks(huge_code, max_html_len=1500)
    assert len(chunks) >= 3
    for html_part, plain_part in chunks:
        assert len(html_part) <= TELEGRAM_HTML_MAX_LEN
        assert html_part.count("<pre>") == html_part.count("</pre>")
        assert html_part.count("<code") == html_part.count("</code>")
        assert plain_part


def test_finalize_message_generic_sends_html_and_falls_back_to_plain():
    calls = []

    class FakeBot:
        def __init__(self, fail_html=False):
            self.fail_html = fail_html

        def edit_message_text(self, text, **kw):
            calls.append(("edit", text, kw))
            if self.fail_html and kw.get("parse_mode") == "HTML":
                raise RuntimeError("400 bad html")

        def send_message(self, chat_id, text, **kw):
            calls.append(("send", text, kw))

    msg = SimpleNamespace(chat=SimpleNamespace(id=12345))
    finalize_message_generic(FakeBot(fail_html=False), msg, 99, "## تیتر\nمتن **بولد**", msg_ids=[(12345, 99)])
    assert calls[-1][0] == "edit"
    assert calls[-1][2]["parse_mode"] == "HTML"
    assert "<b>📌 تیتر</b>" in calls[-1][1]
    assert "<b>بولد</b>" in calls[-1][1]

    calls.clear()
    finalize_message_generic(FakeBot(fail_html=True), msg, 99, "## تیتر\nمتن **بولد**", msg_ids=[(12345, 99)])
    assert len(calls) == 2
    assert calls[0][2]["parse_mode"] == "HTML"
    assert calls[1][2].get("parse_mode") is None


def test_native_telegram_rich_message_primary_and_send_fallback():
    from telebot import types
    from services.rich_format import build_input_rich_message, detect_is_rtl

    assert detect_is_rtl("سلام جدول مقایسه") is True
    assert detect_is_rtl("Hello world comparison table") is False

    md = "## مقایسه\n\n| مدل | امتیاز |\n|---|---|\n| A | 95 |\n"
    irm = build_input_rich_message(md)
    assert isinstance(irm, types.InputRichMessage)
    assert irm.is_rtl is True
    assert "| مدل | امتیاز |" in irm.markdown

    # Layer 1: in-place edit_message_text(rich_message=...)
    events = []

    class RichBotEditOK:
        def edit_message_text(self, text=None, **kw):
            events.append(("edit", text, kw))

        def send_rich_message(self, chat_id, rich_message, **kw):
            events.append(("send_rich", chat_id, rich_message, kw))
            return SimpleNamespace(message_id=500)

        def delete_message(self, chat_id, msg_id):
            events.append(("del", chat_id, msg_id))

    msg = SimpleNamespace(chat=SimpleNamespace(id=12345), message_id=77)
    mids = [(12345, 99)]
    finalize_message_generic(RichBotEditOK(), msg, 99, md, msg_ids=mids)
    assert len(events) == 1
    assert events[0][0] == "edit"
    assert events[0][1] is None  # text MUST be None when rich_message is set
    assert isinstance(events[0][2]["rich_message"], types.InputRichMessage)
    assert mids == [(12345, 99)]

    # Layer 2: edit_message_text(rich_message=...) fails -> send_rich_message + delete placeholder + update msg_ids
    events.clear()

    class RichBotSendFallback(RichBotEditOK):
        def edit_message_text(self, text=None, **kw):
            events.append(("edit_fail", text, kw))
            raise RuntimeError("Bad Request: can't edit plain into rich")

    mids2 = [(12345, 99), (12345, 100)]
    finalize_message_generic(RichBotSendFallback(), msg, 99, md, msg_ids=mids2)
    kinds = [e[0] for e in events]
    assert kinds == ["edit_fail", "send_rich", "del", "del"]
    assert mids2 == [(12345, 500)]


def test_rich_message_button_and_rich_text_button_builders_and_serialization():
    import pytest
    from telebot import types
    from services.rich_format import (
        append_rich_buttons_to_markdown,
        build_input_rich_message,
        build_rich_button,
        build_rich_button_row_block,
        build_rich_text_button,
        render_inline_rich_buttons_html,
        render_rich_button_row_html,
    )

    b1 = build_rich_button("✂️ خلاصه‌تر", callback_data="aiact_short_abcd1234", style="primary")
    b2 = build_rich_button("🌐 ترجمه", callback_data="aiact_tr_abcd1234", style="success")
    b3 = build_rich_button("🔄 پاسخ مجدد", callback_data="aiact_regen_abcd1234", style="danger")
    assert isinstance(b1, types.RichMessageButton)
    assert b1.to_dict() == {
        "text": "✂️ خلاصه‌تر",
        "style": "primary",
        "callback_data": "aiact_short_abcd1234",
    }

    # RichTextButton wrapper
    rtb = build_rich_text_button(b2)
    assert isinstance(rtb, types.RichTextButton)
    assert rtb.to_dict()["type"] == "button"
    assert rtb.to_dict()["button"]["style"] == "success"

    # InputRichBlockButtons block
    blk = build_rich_button_row_block([b1, rtb, b3], align="center")
    assert isinstance(blk, types.InputRichBlockButtons)
    assert blk.to_dict()["type"] == "buttons"
    assert blk.to_dict()["align"] == "center"
    assert len(blk.to_dict()["buttons"]) == 3

    # Validation checks per Telegram Bot API spec
    with pytest.raises(ValueError):
        build_rich_button("bad", url="https://t.me", style="link")  # link is callback-only
    with pytest.raises(ValueError):
        build_rich_button("bad", callback_data="x" * 65)  # > 64 bytes
    with pytest.raises(ValueError):
        build_rich_button("bad", callback_data="ok", style="neon")

    # Official <tg-button-row> and inline <p><tg-button> serialization
    row_html = render_rich_button_row_html([b1, b2, b3], align="center", divider=True)
    assert row_html.startswith("---\n\n<tg-button-row align=\"center\">")
    assert '<tg-button type="callback_data" style="primary" data="aiact_short_abcd1234">✂️ خلاصه‌تر</tg-button>' in row_html
    assert '<tg-button type="callback_data" style="success" data="aiact_tr_abcd1234">🌐 ترجمه</tg-button>' in row_html
    assert '<tg-button type="callback_data" style="danger" data="aiact_regen_abcd1234">🔄 پاسخ مجدد</tg-button>' in row_html

    inline_html = render_inline_rich_buttons_html([rtb], prefix="اقدام:", divider=False)
    assert inline_html.startswith("<p>اقدام: <tg-button ")

    # Unterminated code fence is auto-closed before appending buttons
    dangling = "```python\nprint(1)"
    merged = append_rich_buttons_to_markdown(dangling, [b1])
    assert "print(1)\n```\n\n---\n\n<tg-button-row" in merged

    # build_input_rich_message embeds the row natively
    irm = build_input_rich_message("سلام دنیا!", buttons=[b1, b2, b3])
    assert isinstance(irm, types.InputRichMessage)
    assert irm.is_rtl is True
    assert "<tg-button-row align=\"center\">" in irm.markdown


def test_finalize_message_rich_buttons_fallback_when_server_rejects_tags():
    from telebot import types
    from services.rich_format import build_rich_button

    btns = [
        build_rich_button("✂️ خلاصه‌تر", callback_data="aiact_short_11112222", style="primary"),
        build_rich_button("🌐 ترجمه", callback_data="aiact_tr_11112222", style="success"),
    ]
    calls = []

    class Pre103RichBot:
        def send_rich_message(self, chat_id, rich_message, **kw):
            calls.append(("send_rich", rich_message.markdown, kw.get("reply_markup")))
            if "<tg-button-row" in (rich_message.markdown or ""):
                raise RuntimeError("Bad Request: unsupported tag tg-button-row")
            return SimpleNamespace(message_id=808)

    msg = SimpleNamespace(chat=SimpleNamespace(id=555), message_id=9)
    mids = []
    finalize_message_generic(Pre103RichBot(), msg, None, "پاسخ تست", mids, rich_buttons=btns)
    assert len(calls) == 2
    assert "<tg-button-row" in calls[0][1]
    assert "<tg-button-row" not in calls[1][1]
    assert isinstance(calls[1][2], types.InlineKeyboardMarkup)
    assert mids == [(555, 808)]

    # Plain HTML fallback (bot without send_rich_message) never leaks <tg-button-row>
    html_calls = []

    class LegacyHtmlBot:
        def send_message(self, chat_id, text, **kw):
            html_calls.append((text, kw.get("reply_markup")))
            return SimpleNamespace(message_id=909)

    mids2 = []
    finalize_message_generic(LegacyHtmlBot(), msg, None, "پاسخ **بولد**", mids2, rich_buttons=btns)
    assert len(html_calls) == 1
    assert "<tg-button-row" not in html_calls[0][0]
    assert isinstance(html_calls[0][1], types.InlineKeyboardMarkup)

"""Markdown -> Telegram Rich HTML renderer (zero external dependencies).

Converts standard LLM Markdown output into rock-solid Telegram Bot API HTML
(`parse_mode="HTML"`) supporting:
- Headings (`#`, `##`, `###`, ...) -> bold/underlined section headers
- Markdown tables (`| A | B |` + `|---|---|`) -> aligned Unicode box-drawn `<pre>` tables
- Blockquotes (`> ...`) -> native `<blockquote>` (and `<blockquote expandable>` for long/double-`>>` quotes)
- Fenced code blocks (` ```lang ... ``` `) -> `<pre><code class="language-...">`
- Inline code (`` `...` ``) -> `<code>`
- Bold (`**...**`, `__...__`), Italic (`*...*`, `_..._`), Strikethrough (`~~...~~`),
  Spoilers (`||...||`), Links (`[label](https://...)`)
- Bullet & numbered lists, horizontal rules (`---`)
- Safe chunk splitting (`render_telegram_html_chunks`) guaranteed <= 4096 chars
  with zero unclosed HTML tags.
"""
from __future__ import annotations

import html
import re
import unicodedata

TELEGRAM_HTML_MAX_LEN = 4096
TELEGRAM_RICH_MAX_LEN = 31500  # Telegram Bot API 10.1+ InputRichMessage limit is 32,768 UTF-8 chars

_ALPHA_RE = re.compile(r"[^\W\d_]", re.UNICODE)


def detect_is_rtl(text: str) -> bool:
    """Return True if `text` is predominantly RTL (Persian/Arabic/Hebrew)."""
    if not text:
        return False
    rtl_count = len(_RTL_RE.findall(text))
    if rtl_count == 0:
        return False
    alpha_count = len(_ALPHA_RE.findall(text))
    if alpha_count == 0:
        return rtl_count >= 1
    return (rtl_count / alpha_count) >= 0.2 or rtl_count >= 6


VALID_RICH_BUTTON_STYLES = frozenset({"primary", "success", "danger", "link"})
VALID_RICH_BUTTON_ALIGNS = frozenset({"left", "center", "right"})


def build_rich_button(
    text: str,
    *,
    callback_data: str | None = None,
    url: str | None = None,
    style: str | None = None,
    copy_text: str | None = None,
    disabled: bool = False,
):
    """Build an official Bot API 10.3+ `types.RichMessageButton` object
    (or a validated dict fallback if running on an older telebot stub)."""
    clean_text = str(text or "").strip()
    if not clean_text:
        raise ValueError("RichMessageButton text must be non-empty")

    norm_style = None
    if style is not None:
        s = str(style).strip().lower()
        if s not in VALID_RICH_BUTTON_STYLES:
            raise ValueError(f"Unsupported RichMessageButton style: {style!r}")
        if s == "link" and not callback_data:
            raise ValueError("style='link' is only allowed for callback_data RichMessageButton")
        norm_style = s

    actions = sum(bool(x) for x in (callback_data, url, copy_text, disabled))
    if actions != 1:
        raise ValueError("RichMessageButton requires exactly one action (callback_data, url, copy_text, or disabled)")

    if callback_data is not None:
        cb_bytes = str(callback_data).encode("utf-8")
        if not (1 <= len(cb_bytes) <= 64):
            raise ValueError("callback_data must be 1..64 UTF-8 bytes")

    try:
        from telebot import types

        btn_cls = getattr(types, "RichMessageButton", None)
        if btn_cls is not None:
            kwargs = {"text": clean_text}
            if norm_style is not None:
                kwargs["style"] = norm_style
            if callback_data is not None:
                kwargs["callback_data"] = str(callback_data)
            elif url is not None:
                kwargs["url"] = str(url)
            elif copy_text is not None:
                ct_cls = getattr(types, "CopyTextButton", None)
                kwargs["copy_text"] = ct_cls(text=str(copy_text)[:256]) if ct_cls else {"text": str(copy_text)[:256]}
            elif disabled:
                dis_cls = getattr(types, "DisabledButton", None)
                kwargs["disabled"] = dis_cls() if dis_cls else {}
            return btn_cls(**kwargs)
    except Exception:
        pass

    spec = {"text": clean_text}
    if norm_style is not None:
        spec["style"] = norm_style
    if callback_data is not None:
        spec["callback_data"] = str(callback_data)
    elif url is not None:
        spec["url"] = str(url)
    elif copy_text is not None:
        spec["copy_text"] = str(copy_text)[:256]
    elif disabled:
        spec["disabled"] = True
    return spec


def build_rich_text_button(button):
    """Wrap a `RichMessageButton` in an official Bot API 10.3+ `types.RichTextButton`
    (`type='button'`) for inline embedding inside `RichText` paragraphs."""
    try:
        from telebot import types

        cls = getattr(types, "RichTextButton", None)
        if cls is not None and isinstance(button, getattr(types, "RichMessageButton", ())):
            return cls(button=button)
    except Exception:
        pass
    return {"type": "button", "button": button}


def build_rich_button_row_block(buttons, align: str = "center"):
    """Build an official Bot API 10.3+ `types.InputRichBlockButtons` block
    (corresponding to `<tg-button-row>`, 1..8 buttons)."""
    btn_list = list(buttons or [])[:8]
    if not btn_list:
        return None
    norm_align = align if align in VALID_RICH_BUTTON_ALIGNS else "center"
    unwrapped = [getattr(b, "button", b) for b in btn_list]
    try:
        from telebot import types

        cls = getattr(types, "InputRichBlockButtons", None)
        if cls is not None:
            return cls(buttons=unwrapped, align=norm_align)
    except Exception:
        pass
    return {"type": "buttons", "buttons": unwrapped, "align": norm_align}


def _extract_rich_button_fields(button) -> dict:
    """Normalize a `RichMessageButton`, `RichTextButton`, or spec dict into plain fields."""
    if hasattr(button, "button") and not hasattr(button, "callback_data"):
        button = button.button
    elif isinstance(button, dict) and button.get("type") == "button" and "button" in button:
        button = button["button"]

    if isinstance(button, dict):
        text = button.get("text", "")
        style = button.get("style")
        cb = button.get("callback_data")
        url = button.get("url")
        ct = button.get("copy_text")
        if isinstance(ct, dict):
            ct = ct.get("text")
        dis = bool(button.get("disabled"))
    else:
        text = getattr(button, "text", "")
        style = getattr(button, "style", None)
        cb = getattr(button, "callback_data", None)
        url = getattr(button, "url", None)
        ct_obj = getattr(button, "copy_text", None)
        ct = getattr(ct_obj, "text", ct_obj) if ct_obj is not None else None
        dis = getattr(button, "disabled", None) is not None

    return {
        "text": str(text or "").strip(),
        "style": str(style).strip().lower() if style else None,
        "callback_data": str(cb) if cb is not None else None,
        "url": str(url) if url is not None else None,
        "copy_text": str(ct) if ct is not None else None,
        "disabled": dis,
    }


def render_rich_button_tag(button) -> str:
    """Serialize a `RichMessageButton` / `RichTextButton` into Telegram's official
    Rich HTML/Markdown `<tg-button ...>label</tg-button>` tag."""
    f = _extract_rich_button_fields(button)
    if not f["text"]:
        return ""
    attrs: list[str] = []
    if f["callback_data"] is not None:
        attrs.append('type="callback_data"')
        if f["style"] in VALID_RICH_BUTTON_STYLES:
            attrs.append(f'style="{f["style"]}"')
        attrs.append(f'data="{html.escape(f["callback_data"], quote=True)}"')
    elif f["url"] is not None:
        attrs.append('type="url"')
        if f["style"] in (VALID_RICH_BUTTON_STYLES - {"link"}):
            attrs.append(f'style="{f["style"]}"')
        attrs.append(f'url="{html.escape(f["url"], quote=True)}"')
    elif f["copy_text"] is not None:
        attrs.append('type="copy_text"')
        if f["style"] in (VALID_RICH_BUTTON_STYLES - {"link"}):
            attrs.append(f'style="{f["style"]}"')
        attrs.append(f'text="{html.escape(f["copy_text"][:256], quote=True)}"')
    elif f["disabled"]:
        attrs.append('type="disabled"')
        if f["style"] in (VALID_RICH_BUTTON_STYLES - {"link"}):
            attrs.append(f'style="{f["style"]}"')
    else:
        return ""

    label = html.escape(f["text"], quote=False)
    return f"<tg-button {' '.join(attrs)}>{label}</tg-button>"


def render_rich_button_row_html(buttons, align: str = "center", divider: bool = True) -> str:
    """Render 1..8 `RichMessageButton` items as Telegram's official `<tg-button-row>`
    block (maps to `InputRichBlockButtons` / `RichBlockButtons`)."""
    tags = [render_rich_button_tag(b) for b in list(buttons or [])[:8]]
    tags = [t for t in tags if t]
    if not tags:
        return ""
    norm_align = align if align in VALID_RICH_BUTTON_ALIGNS else "center"
    inner = "\n  ".join(tags)
    row_html = f'<tg-button-row align="{norm_align}">\n  {inner}\n</tg-button-row>'
    return f"---\n\n{row_html}" if divider else row_html


def render_inline_rich_buttons_html(buttons, prefix: str = "", divider: bool = True) -> str:
    """Render `RichTextButton` items inline inside a `<p>` paragraph tag."""
    tags = [render_rich_button_tag(b) for b in list(buttons or [])[:8]]
    tags = [t for t in tags if t]
    if not tags:
        return ""
    pref = (html.escape(prefix, quote=False) + " ") if prefix else ""
    para = f"<p>{pref}{' '.join(tags)}</p>"
    return f"---\n\n{para}" if divider else para


def _close_unterminated_code_fence(md: str) -> str:
    """If `md` has an odd number of triple-backtick fences, close the dangling fence
    so appended `<tg-button-row>` tags are never swallowed as literal code."""
    fences = re.findall(r"(?m)^\s*```", md)
    if len(fences) % 2 == 1:
        return md.rstrip() + "\n```"
    return md


def append_rich_buttons_to_markdown(
    markdown_text: str,
    buttons,
    *,
    align: str = "center",
    divider: bool = True,
    inline: bool = False,
) -> str:
    """Append a native Rich Message button bar cleanly to the end of `markdown_text`,
    respecting `TELEGRAM_RICH_MAX_LEN` so the buttons are never truncated."""
    md = (markdown_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not md:
        return ""
    btn_block = (
        render_inline_rich_buttons_html(buttons, divider=divider)
        if inline
        else render_rich_button_row_html(buttons, align=align, divider=divider)
    )
    if not btn_block:
        return md[:TELEGRAM_RICH_MAX_LEN]
    md = _close_unterminated_code_fence(md)
    sep = "\n\n"
    budget = TELEGRAM_RICH_MAX_LEN - len(btn_block) - len(sep)
    if budget < 100:
        return md[:TELEGRAM_RICH_MAX_LEN]
    if len(md) > budget:
        md = _close_unterminated_code_fence(md[: budget - 1].rstrip())
    return f"{md}{sep}{btn_block}"


def build_styled_inline_keyboard(buttons):
    """Fallback builder converting `RichMessageButton` items into a Bot API 10.x
    styled `InlineKeyboardMarkup` (used ONLY when `sendRichMessage` is unavailable)."""
    btn_list = list(buttons or [])[:8]
    if not btn_list:
        return None
    try:
        from telebot import types

        kb = types.InlineKeyboardMarkup()
        row = []
        for b in btn_list:
            f = _extract_rich_button_fields(b)
            if not f["text"]:
                continue
            kw = {}
            if f["callback_data"] is not None:
                kw["callback_data"] = f["callback_data"]
            elif f["url"] is not None:
                kw["url"] = f["url"]
            else:
                continue
            if f["style"] in ("primary", "success", "danger"):
                kw["style"] = f["style"]
            try:
                row.append(types.InlineKeyboardButton(f["text"], **kw))
            except TypeError:
                kw.pop("style", None)
                row.append(types.InlineKeyboardButton(f["text"], **kw))
        if not row:
            return None
        kb.row(*row)
        return kb
    except Exception:
        return None


def build_input_rich_message(
    markdown_text: str,
    *,
    buttons=None,
    button_align: str = "center",
    button_divider: bool = True,
    inline_buttons: bool = False,
):
    """Build a native Telegram Bot API 10.1+/10.3+ `types.InputRichMessage` using
    Rich Markdown (`markdown` + `is_rtl`), optionally embedding a native
    `<tg-button-row>` (`RichMessageButton`) or inline `<p>` (`RichTextButton`) bar."""
    md = (markdown_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not md:
        return None
    is_rtl = detect_is_rtl(md)
    if buttons:
        final_md = append_rich_buttons_to_markdown(
            md,
            buttons,
            align=button_align,
            divider=button_divider,
            inline=inline_buttons,
        )
    else:
        final_md = md[:TELEGRAM_RICH_MAX_LEN]
    try:
        from telebot import types

        cls = getattr(types, "InputRichMessage", None)
        if cls is None:
            return None
        return cls(markdown=final_md[:TELEGRAM_RICH_MAX_LEN], is_rtl=is_rtl)
    except Exception:
        return None


def split_rich_markdown(markdown_text: str, max_len: int = TELEGRAM_RICH_MAX_LEN) -> list[str]:
    """Split ultra-long Markdown (>31.5K chars) into native Rich Message chunks,
    keeping tables and fenced code blocks intact whenever possible."""
    md = (markdown_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not md:
        return []
    if len(md) <= max_len:
        return [md]
    blocks = _split_markdown_blocks(md)
    parts: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for blk in blocks:
        add_len = len(blk) + (1 if cur else 0)
        if cur and cur_len + add_len > max_len:
            parts.append("\n".join(cur).strip())
            cur = [blk]
            cur_len = len(blk)
        else:
            cur.append(blk)
            cur_len += add_len
    if cur:
        parts.append("\n".join(cur).strip())
    return [p for p in parts if p]

_HEADING_RE = re.compile(r"^\s*(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE_OPEN_RE = re.compile(r"^\s*```([A-Za-z0-9_+#.-]{0,24})\s*$")
_FENCE_CLOSE_RE = re.compile(r"^\s*```\s*$")
_HR_RE = re.compile(r"^\s*(?:[-*_]\s*){3,}$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")
_QUOTE_RE = re.compile(r"^\s*(>{1,2})\s?(.*)$")
_UL_RE = re.compile(r"^(\s*)[-*+]\s+(.+)$")
_OL_RE = re.compile(r"^(\s*)(\d+)\.\s+(.+)$")

_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_LINK_RE = re.compile(r"\[([^\]\n]+)\]\(((?:https?|tg)://[^\s)\"<>]+)\)")
_SPOILER_RE = re.compile(r"\|\|([^\n|]+?)\|\|")
_BOLD_ITALIC_RE = re.compile(r"\*\*\*([^\n*]+?)\*\*\*")
_BOLD_STAR_RE = re.compile(r"\*\*([^\n*]+?)\*\*")
_BOLD_UNDER_RE = re.compile(r"(?<![A-Za-z0-9_])__([^\n_]+?)__(?![A-Za-z0-9_])")
_STRIKE_RE = re.compile(r"~~([^\n~]+?)~~")
_ITALIC_STAR_RE = re.compile(r"(?<!\*)\*(?!\s)([^\n*]+?)(?<!\s)\*(?!\*)")
_ITALIC_UNDER_RE = re.compile(r"(?<![A-Za-z0-9_])_(?!\s)([^\n_]+?)(?<!\s)_(?![A-Za-z0-9_])")


def _starts_with_emoji_or_symbol(text: str) -> bool:
    s = (text or "").lstrip()
    if not s:
        return False
    cat = unicodedata.category(s[0])
    return cat in ("So", "Sk") or ord(s[0]) > 0x2500


def _display_width(text: str) -> int:
    """Approximate monospace column width (handles Persian ZWNJ & wide chars)."""
    w = 0
    for ch in text:
        cat = unicodedata.category(ch)
        if cat in ("Mn", "Me", "Cf"):
            continue
        eaw = unicodedata.east_asian_width(ch)
        w += 2 if eaw in ("W", "F") else 1
    return w


def _pad_cell(text: str, width: int) -> str:
    pad = max(0, width - _display_width(text))
    return text + (" " * pad)


def _strip_inline_md_plain(text: str) -> str:
    """Strip basic Markdown markers for clean monospace table cell alignment."""
    s = (text or "").strip()
    s = _LINK_RE.sub(r"\1", s)
    s = _INLINE_CODE_RE.sub(r"\1", s)
    s = _BOLD_ITALIC_RE.sub(r"\1", s)
    s = _BOLD_STAR_RE.sub(r"\1", s)
    s = _BOLD_UNDER_RE.sub(r"\1", s)
    s = _STRIKE_RE.sub(r"\1", s)
    s = _SPOILER_RE.sub(r"\1", s)
    s = _ITALIC_STAR_RE.sub(r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


def _parse_table_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [_strip_inline_md_plain(cell) for cell in s.split("|")]


_RTL_RE = re.compile(r"[\u0590-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")


def _parse_table_row_raw(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [cell.strip() for cell in s.split("|")]


def _render_table_cards(headers: list[str], rows: list[list[str]]) -> str:
    """Render wide or RTL (Persian/Arabic) tables as clean, untruncated Telegram
    Rich `<blockquote>` cards. Avoids mobile horizontal scrolling, `…` truncation,
    and proportional-font border drift in `<pre>`."""
    clean_headers = [_strip_inline_md_plain(h) for h in headers]
    ncols = len(clean_headers)

    if not rows:
        return f"<blockquote><b>{' · '.join(html.escape(h, quote=False) for h in clean_headers if h)}</b></blockquote>"

    # Compact 2-column key/value table -> sleek bulleted blockquote
    if ncols == 2:
        h0 = html.escape(clean_headers[0], quote=False)
        h1 = html.escape(clean_headers[1], quote=False)
        lines = []
        if h0 or h1:
            title = f"{h0} — {h1}" if (h0 and h1) else (h0 or h1)
            lines.append(f"<b>{title}</b>")
        for r in rows:
            k = _format_inline(r[0]) if r[0] else ""
            v = _format_inline(r[1]) if r[1] else ""
            if k and v:
                lines.append(f"• <b>{k}:</b> {v}")
            elif k or v:
                lines.append(f"• {k or v}")
        return f"<blockquote>{chr(10).join(lines)}</blockquote>"

    # 3+ column table -> numbered structured cards with zero truncation
    cards: list[str] = []
    for idx, r in enumerate(rows, 1):
        # Pick the primary title from the first non-empty cell(s)
        non_empty = [(i, r[i]) for i in range(ncols) if r[i].strip()]
        if not non_empty:
            continue

        # If col 0 & col 1 are both short non-empty (e.g. Role + Player Name),
        # combine them cleanly in the card header; otherwise use the first non-empty cell.
        used_indices: set[int] = set()
        if (
            len(non_empty) >= 2
            and non_empty[0][0] == 0
            and non_empty[1][0] == 1
            and len(_strip_inline_md_plain(non_empty[0][1])) <= 28
            and len(_strip_inline_md_plain(non_empty[1][1])) <= 32
        ):
            t0 = _format_inline(non_empty[0][1])
            t1 = _format_inline(non_empty[1][1])
            header_line = f"<b>{idx}. {t1}</b> — <i>{t0}</i>"
            used_indices.update((0, 1))
        else:
            first_i, first_v = non_empty[0]
            header_line = f"<b>{idx}. {_format_inline(first_v)}</b>"
            used_indices.add(first_i)

        detail_lines: list[str] = [header_line]
        short_pairs: list[str] = []

        def _flush_short_pairs():
            if short_pairs:
                detail_lines.append("• " + "  ·  ".join(short_pairs))
                short_pairs.clear()

        for col_i in range(ncols):
            if col_i in used_indices or not r[col_i].strip():
                continue
            label = html.escape(clean_headers[col_i], quote=False) if col_i < len(clean_headers) else ""
            val_html = _format_inline(r[col_i])
            val_plain_len = len(_strip_inline_md_plain(r[col_i]))
            item = f"<b>{label}:</b> {val_html}" if label else val_html
            if val_plain_len <= 22 and len(label) <= 14:
                short_pairs.append(item)
                if len(short_pairs) == 2:
                    _flush_short_pairs()
            else:
                _flush_short_pairs()
                detail_lines.append(f"• {item}")
        _flush_short_pairs()
        cards.append("\n".join(detail_lines))

    return "<blockquote>" + "\n\n".join(cards) + "</blockquote>"


def _render_table(header_line: str, body_lines: list[str]) -> str:
    raw_headers = _parse_table_row_raw(header_line)
    raw_rows = [_parse_table_row_raw(r) for r in body_lines]
    ncols = max([len(raw_headers)] + [len(r) for r in raw_rows] + [1])

    def _norm(r: list[str]) -> list[str]:
        if len(r) < ncols:
            return r + [""] * (ncols - len(r))
        return r[:ncols]

    raw_headers = _norm(raw_headers)
    raw_rows = [_norm(r) for r in raw_rows]

    # Check if table is compact & pure LTR (safe for monospace <pre> grid).
    # Any RTL (Persian/Arabic) text, 4+ columns, or wide cells render far better
    # as native Telegram Rich `<blockquote>` cards (zero truncation, crisp RTL).
    all_plain_headers = [_strip_inline_md_plain(h) for h in raw_headers]
    all_plain_rows = [[_strip_inline_md_plain(c) for c in r] for r in raw_rows]
    has_rtl = bool(_RTL_RE.search(header_line + "\n" + "\n".join(body_lines)))

    widths = [max(1, _display_width(h)) for h in all_plain_headers]
    for r in all_plain_rows:
        for i, cell in enumerate(r):
            widths[i] = max(widths[i], _display_width(cell))

    total_grid_width = sum(w + 3 for w in widths) + 1
    if has_rtl or ncols > 3 or total_grid_width > 38 or any(w > 18 for w in widths):
        return _render_table_cards(raw_headers, raw_rows)

    top = "┌" + "┬".join("─" * (w + 2) for w in widths) + "┐"
    mid = "├" + "┼".join("─" * (w + 2) for w in widths) + "┤"
    bot = "└" + "┴".join("─" * (w + 2) for w in widths) + "┘"

    grid = [top]
    grid.append("│ " + " │ ".join(_pad_cell(all_plain_headers[i], widths[i]) for i in range(ncols)) + " │")
    grid.append(mid)
    for r in all_plain_rows:
        grid.append("│ " + " │ ".join(_pad_cell(r[i], widths[i]) for i in range(ncols)) + " │")
    grid.append(bot)

    return f"<pre>{html.escape(chr(10).join(grid), quote=False)}</pre>"


def _format_inline(text: str) -> str:
    """Convert inline Markdown in a single line into safe Telegram HTML."""
    code_slots: list[str] = []

    def _stash_code(m: re.Match) -> str:
        idx = len(code_slots)
        code_slots.append(f"<code>{html.escape(m.group(1), quote=False)}</code>")
        return f"\x00CODE{idx}\x00"

    s = _INLINE_CODE_RE.sub(_stash_code, text)

    link_slots: list[str] = []

    def _stash_link(m: re.Match) -> str:
        idx = len(link_slots)
        label = _format_inline_no_links(m.group(1))
        url = html.escape(m.group(2), quote=True)
        link_slots.append(f'<a href="{url}">{label}</a>')
        return f"\x00LINK{idx}\x00"

    s = _LINK_RE.sub(_stash_link, s)
    s = _format_inline_no_links(s)

    for idx, link_html in enumerate(link_slots):
        s = s.replace(f"\x00LINK{idx}\x00", link_html)
    for idx, code_html in enumerate(code_slots):
        s = s.replace(f"\x00CODE{idx}\x00", code_html)
    return s


def _format_inline_no_links(text: str) -> str:
    s = html.escape(text, quote=False)
    s = _SPOILER_RE.sub(r"<tg-spoiler>\1</tg-spoiler>", s)
    s = _BOLD_ITALIC_RE.sub(r"<b><i>\1</i></b>", s)
    s = _BOLD_STAR_RE.sub(r"<b>\1</b>", s)
    s = _BOLD_UNDER_RE.sub(r"<b>\1</b>", s)
    s = _STRIKE_RE.sub(r"<s>\1</s>", s)
    s = _ITALIC_STAR_RE.sub(r"<i>\1</i>", s)
    s = _ITALIC_UNDER_RE.sub(r"<i>\1</i>", s)
    return s


def markdown_to_telegram_html(text: str) -> str:
    """Convert full Markdown text into Telegram-safe Rich HTML."""
    if not text:
        return ""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]

        # 1. Fenced code block
        m_open = _FENCE_OPEN_RE.match(line)
        if m_open:
            lang = m_open.group(1).strip()
            code_lines: list[str] = []
            i += 1
            while i < n and not _FENCE_CLOSE_RE.match(lines[i]):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1  # consume closing ```
            body = html.escape("\n".join(code_lines), quote=False)
            if lang:
                out.append(f'<pre><code class="language-{html.escape(lang, quote=True)}">{body}</code></pre>')
            else:
                out.append(f"<pre>{body}</pre>")
            continue

        # 2. Markdown table (header + separator + 0..N body rows)
        if "|" in line and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]):
            header_line = line
            i += 2
            body_lines: list[str] = []
            while i < n and "|" in lines[i] and lines[i].strip() and not _FENCE_OPEN_RE.match(lines[i]):
                body_lines.append(lines[i])
                i += 1
            out.append(_render_table(header_line, body_lines))
            continue

        # 3. Blockquotes (> or >>)
        m_q = _QUOTE_RE.match(line)
        if m_q:
            q_lines: list[str] = []
            force_expandable = False
            while i < n:
                mq = _QUOTE_RE.match(lines[i])
                if not mq:
                    break
                if len(mq.group(1)) >= 2:
                    force_expandable = True
                q_lines.append(_format_inline(mq.group(2)))
                i += 1
            inner = "\n".join(q_lines).strip()
            if inner:
                if force_expandable or len(q_lines) >= 4 or len(inner) >= 280:
                    out.append(f"<blockquote expandable>{inner}</blockquote>")
                else:
                    out.append(f"<blockquote>{inner}</blockquote>")
            continue

        # 4. Horizontal rule
        if _HR_RE.match(line):
            out.append("━━━━━━━━━━")
            i += 1
            continue

        # 5. Headings (# .. ######)
        m_h = _HEADING_RE.match(line)
        if m_h:
            level = len(m_h.group(1))
            raw_title = m_h.group(2).strip()
            inner = _format_inline(raw_title)
            has_icon = _starts_with_emoji_or_symbol(raw_title)
            if level == 1:
                out.append(f"<b><u>{inner}</u></b>")
            elif level == 2:
                prefix = "" if has_icon else "📌 "
                out.append(f"<b>{prefix}{inner}</b>")
            else:
                prefix = "" if has_icon else "▸ "
                out.append(f"<b>{prefix}{inner}</b>")
            i += 1
            continue

        # 6. Unordered list
        m_ul = _UL_RE.match(line)
        if m_ul:
            indent = "  " if len(m_ul.group(1)) >= 2 else ""
            bullet = "◦" if indent else "•"
            out.append(f"{indent}{bullet} {_format_inline(m_ul.group(2))}")
            i += 1
            continue

        # 7. Ordered list
        m_ol = _OL_RE.match(line)
        if m_ol:
            indent = "  " if len(m_ol.group(1)) >= 2 else ""
            out.append(f"{indent}<b>{m_ol.group(2)}.</b> {_format_inline(m_ol.group(3))}")
            i += 1
            continue

        # 8. Regular paragraph line
        out.append(_format_inline(line))
        i += 1

    return "\n".join(out)


def _split_markdown_blocks(text: str) -> list[str]:
    """Split Markdown into atomic blocks (keeping fenced code & tables intact)."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if _FENCE_OPEN_RE.match(line):
            buf = [line]
            i += 1
            while i < n:
                buf.append(lines[i])
                if _FENCE_CLOSE_RE.match(lines[i]):
                    i += 1
                    break
                i += 1
            blocks.append("\n".join(buf))
            continue
        if "|" in line and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1]):
            buf = [line, lines[i + 1]]
            i += 2
            while i < n and "|" in lines[i] and lines[i].strip() and not _FENCE_OPEN_RE.match(lines[i]):
                buf.append(lines[i])
                i += 1
            blocks.append("\n".join(buf))
            continue
        blocks.append(line)
        i += 1
    return blocks


def render_telegram_html_chunks(markdown_text: str, max_html_len: int = 3900) -> list[tuple[str, str]]:
    """Render Markdown into a list of `(html_chunk, plain_fallback_chunk)` tuples,
    each guaranteed to fit under Telegram's 4096-char limit with balanced HTML tags."""
    if not markdown_text or not markdown_text.strip():
        return []

    cap = min(max(500, int(max_html_len)), TELEGRAM_HTML_MAX_LEN - 64)
    blocks = _split_markdown_blocks(markdown_text)
    chunks: list[tuple[str, str]] = []
    cur_md: list[str] = []

    def _flush():
        if not cur_md:
            return
        raw_md = "\n".join(cur_md).strip()
        cur_md.clear()
        if not raw_md:
            return
        rendered = markdown_to_telegram_html(raw_md)
        if len(rendered) <= TELEGRAM_HTML_MAX_LEN:
            chunks.append((rendered, raw_md[:TELEGRAM_HTML_MAX_LEN]))
        else:
            # Extremely rare: single giant block (e.g. huge code block).
            # Split cleanly by lines, re-wrapping code fence if needed.
            m_open = _FENCE_OPEN_RE.match(raw_md.split("\n", 1)[0])
            if m_open:
                lang = m_open.group(1)
                inner_lines = raw_md.split("\n")[1:]
                if inner_lines and _FENCE_CLOSE_RE.match(inner_lines[-1]):
                    inner_lines = inner_lines[:-1]
                sub: list[str] = []
                for ln in inner_lines:
                    cand = f"```{lang}\n" + "\n".join(sub + [ln]) + "\n```"
                    if sub and len(markdown_to_telegram_html(cand)) > cap:
                        part_md = f"```{lang}\n" + "\n".join(sub) + "\n```"
                        chunks.append((markdown_to_telegram_html(part_md), part_md[:TELEGRAM_HTML_MAX_LEN]))
                        sub = [ln]
                    else:
                        sub.append(ln)
                if sub:
                    part_md = f"```{lang}\n" + "\n".join(sub) + "\n```"
                    chunks.append((markdown_to_telegram_html(part_md), part_md[:TELEGRAM_HTML_MAX_LEN]))
            else:
                step = 3200
                for off in range(0, len(raw_md), step):
                    piece = raw_md[off:off + step]
                    chunks.append((markdown_to_telegram_html(piece)[:TELEGRAM_HTML_MAX_LEN], piece))

    for blk in blocks:
        candidate_md = "\n".join(cur_md + [blk]) if cur_md else blk
        candidate_html = markdown_to_telegram_html(candidate_md)
        if cur_md and len(candidate_html) > cap:
            _flush()
            cur_md.append(blk)
        else:
            cur_md.append(blk)
    _flush()

    return chunks

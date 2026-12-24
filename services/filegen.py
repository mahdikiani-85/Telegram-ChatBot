"""Creative PDF Generator (HTML5/CSS3 -> WeasyPrint / Headless Chrome / Pure-Python RTL fpdf2),
Code/Multi-File ZIP Generator, and Natural Creation Intent Classifier (Image / PDF / Code).
"""
from __future__ import annotations

import html as html_mod
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import zipfile

from ai import agnes, llm_usage_context
from config import DATA_DIR
from services.rich_format import detect_is_rtl
from services.streaming import to_fa_digits
from timeutil import JALALI_MONTHS_FA, gregorian_to_jalali, iran_now

log = logging.getLogger("L-bot")
logging.getLogger("fontTools").setLevel(logging.WARNING)
logging.getLogger("fontTools.subset").setLevel(logging.WARNING)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_FONT_VAZIR_REGULAR = os.path.join(_REPO_ROOT, "assets", "fonts", "Vazirmatn-Regular.ttf")
_FONT_VAZIR_BOLD = os.path.join(_REPO_ROOT, "assets", "fonts", "Vazirmatn-Bold.ttf")
_FONT_REGULAR = _FONT_VAZIR_REGULAR if os.path.isfile(_FONT_VAZIR_REGULAR) else os.path.join(_REPO_ROOT, "assets", "fonts", "Persian-Regular.ttf")
_FONT_BOLD = _FONT_VAZIR_BOLD if os.path.isfile(_FONT_VAZIR_BOLD) else os.path.join(_REPO_ROOT, "assets", "fonts", "Persian-Bold.ttf")
_GEN_DIR = os.path.join(DATA_DIR, "generated_files")
os.makedirs(_GEN_DIR, exist_ok=True)


# =========================
# 1. Natural Creation Intent Router (Image -> /pic, PDF -> filegen, Code/ZIP -> filegen)
# =========================
_IMAGE_PREFILTER_RE = re.compile(
    r"(?:عکس|تصویر|لوگو|پوستر|والپیپر|آواتار|نقاشی|طراحی|کاریکاتور|image|picture|photo|logo|poster|wallpaper|draw|paint|sketch)"
    r".{0,120}(?:بساز|بکش|تولید\s*کن|طراحی\s*کن|درست\s*کن|خلق\s*کن|نقاشی\s*کن|بزن|generate|create|make|render|design|draw|paint)"
    r"|(?:بساز|بکش|تولید\s*کن|طراحی\s*کن|درست\s*کن|خلق\s*کن|generate|create|draw|paint|make|render|design)"
    r".{0,120}(?:عکس|تصویر|لوگو|پوستر|والپیپر|آواتار|نقاشی|image|picture|photo|logo|poster|wallpaper)",
    re.IGNORECASE | re.DOTALL,
)

_IMAGE_SEARCH_PREFILTER_RE = re.compile(
    r"(?:عکس(?:\u200c?ها|های|ی)?|تصویر|تصاویر|والپیپر|images?|photos?|pictures?|pics?|wallpapers?)"
    r".{0,120}(?:بفرست|پیدا\s*کن|سرچ\s*کن|جستجو\s*کن|بیار|بده|نشون\s*بده|نشان\s*بده|بگرد|دانلود\s*کن|"
    r"find|search|show|send|get|fetch|google|look\s*up|want|need)"
    r"|(?:بفرست|پیدا\s*کن|سرچ\s*کن|جستجو\s*کن|بیار|بده|نشون\s*بده|نشان\s*بده|"
    r"find|search|show|send|get|fetch|google|give\s+me|want|need)"
    r".{0,120}(?:عکس(?:\u200c?ها|های|ی)?|تصویر|تصاویر|والپیپر|images?|photos?|pictures?|pics?|wallpapers?)",
    re.IGNORECASE | re.DOTALL,
)

_PDF_PREFILTER_RE = re.compile(
    r"(?:pdf|پی[\s\u200c]*دی[\s\u200c]*اف|پیدی[\s\u200c]*اف)"
    r".{0,120}(?:بساز|درست\s*کن|تولید\s*کن|تبدیل|بفرست|بده|بنویس|آماده\s*کن|create|generate|make|export|convert)"
    r"|(?:بساز|درست\s*کن|تولید\s*کن|تبدیل|بفرست|بده|بنویس|create|generate|make|export|convert)"
    r".{0,120}(?:pdf|پی[\s\u200c]*دی[\s\u200c]*اف|پیدی[\s\u200c]*اف)",
    re.IGNORECASE | re.DOTALL,
)

_CODE_FILE_PREFILTER_RE = re.compile(
    r"(?:فایل\s*(?:کد|پایتون|html|css|js|اسکریپت|سورس|برنامه)|پروژه|سورس|زیپ|zip)"
    r".{0,120}(?:بساز|بنویس|درست\s*کن|بفرست|زیپ\s*کن|آماده\s*کن|create|generate|build|zip|send)"
    r"|(?:بفرست|زیپ\s*کن|بده).{0,60}(?:فایل|زیپ|zip)",
    re.IGNORECASE | re.DOTALL,
)

_INTENT_CLASSIFIER_PROMPT = (
    "You classify whether the user's message is an EXPLICIT request for one of these actions:\n"
    "- 'image': user explicitly wants AI IMAGE GENERATION — creating/drawing/designing/painting a NEW "
    "original or artistic image with AI (e.g. 'عکس یک گربه فضانورد بساز', 'لوگو طراحی کن', 'generate/draw/create an image of...'). "
    "Set 'prompt' to a vivid English image-generation prompt and 'count' to 1.\n"
    "- 'image_search': user wants to FIND / SEARCH / FETCH / SEND existing real photos or pictures from Google/the web "
    "(e.g. 'عکس هلو کیتی بفرست', '2 تا عکس از برج میلاد پیدا کن', 'send me 3 photos of Tokyo', 'find pictures of Lionel Messi', "
    "'I want a photo of a red panda'). "
    "CRITICAL DISTINCTION: verbs like 'بفرست/پیدا کن/بیار/سرچ کن/نشون بده/بده/find/send/show/search/get' WITHOUT 'بساز/بکش/طراحی کن/تولید کن/generate/draw/create/paint' "
    "mean 'image_search' (NOT 'image'!). Set 'prompt' to a clean web image search query (keep Persian for Iranian/Persian subjects or English for global subjects) "
    "and 'count' to the exact integer count requested (1..10, default 1; 'چند تا'/'a few'/'some' = 4).\n"
    "- 'pdf': user explicitly wants you to create and send a downloadable PDF document.\n"
    "- 'code': user explicitly wants you to create and send downloadable code file(s) "
    "or a zipped multi-file code project.\n"
    "- 'none': ordinary question, explanation, translation, analysis, or chat.\n\n"
    "Respond ONLY with a single JSON object, no fences:\n"
    '{"intent": "image"|"image_search"|"pdf"|"code"|"none", "prompt": "refined prompt or search query", "title": "short clean title", "count": 1}'
)


_IMAGE_PROMPT_REFINE_SYS = (
    "Convert the user's image-generation request (Persian or English) into ONE vivid, concise "
    "English image-generation prompt suitable for Flux/diffusion models. Preserve every subject, "
    "style, mood, color, and composition detail requested. Respond with ONLY the English prompt "
    "string — no quotes, no JSON, no explanation."
)


def refine_image_prompt(user_text: str) -> str:
    """Turn a user image request into an English Flux-ready prompt (falls back to
    raw `user_text` on any error so generation is never dropped)."""
    text = (user_text or "").strip()
    if not text:
        return ""
    try:
        from services import llm_profiles as llm_prof

        dec_client = llm_prof.resolve_decision_client(fallback=agnes)
        with llm_usage_context(user_id=0, feature="decision_image_prompt"):
            raw = dec_client.generate([
                {"role": "system", "content": _IMAGE_PROMPT_REFINE_SYS},
                {"role": "user", "content": text[:800]},
            ])
        cleaned = re.sub(r"^[\s\"'`«»]+|[\s\"'`«»]+$", "", (raw or "").strip())
        cleaned = cleaned.splitlines()[0].strip() if cleaned else ""
        if cleaned and len(cleaned) >= 4:
            return cleaned[:800]
    except Exception:
        log.debug("refine_image_prompt failed; using raw text", exc_info=True)
    return text[:800]


def detect_generation_intent(user_text: str, *, decision_hint: dict | None = None) -> dict:
    """Fast two-stage intent detector:
      1. If `decision_hint` from Gemini Decision 2 is supplied, route directly
         without a second classification LLM call or regex blind spot.
      2. Otherwise fall back to cheap regex pre-filter -> `agnes_decision` confirmation.
    Returns `{intent, prompt, title, count}` where `intent` is
    `'image' | 'image_search' | 'pdf' | 'code' | 'none'`."""
    from services.image_search import extract_requested_image_count, parse_image_search_query

    text = (user_text or "").strip()
    if not text or len(text) > 1500:
        return {"intent": "none", "prompt": "", "title": "", "count": 1}

    if decision_hint and decision_hint.get("source") == "gemini_decision":
        route = str(decision_hint.get("route") or "chat").strip().lower()
        if route == "image_gen":
            return {"intent": "image", "prompt": refine_image_prompt(text), "title": "", "count": 1}
        if route == "image_search":
            parsed = parse_image_search_query(text)
            hint_cnt = int(decision_hint.get("image_count") or 1)
            regex_cnt = extract_requested_image_count(text, default=hint_cnt)
            cnt = max(1, min(10, regex_cnt if regex_cnt != 1 else hint_cnt))
            if parsed and parsed.get("query"):
                return {"intent": "image_search", "prompt": parsed["query"], "title": "", "count": cnt}
            # Light cleanup when Decision 2 caught a phrasing the regex didn't
            q = re.sub(
                r"(?:لطفا[ً]?|برام|برای\s*من|واسم|چند\s*تا|\d+\s*تا|"
                r"عکس(?:\u200c?ها|های|ی)?(?:\s*از)?|تصویر|تصاویر|"
                r"بفرست|پیدا\s*کن|سرچ\s*کن|جستجو\s*کن|بیار|نشون\s*بده|نشان\s*بده|بده|"
                r"\b(?:send|find|search|show|get|fetch|me|photos?|pictures?|images?|of)\b)",
                " ",
                text,
                flags=re.IGNORECASE,
            )
            q = re.sub(r"\s+", " ", q).strip()[:160] or text[:160]
            return {"intent": "image_search", "prompt": q, "title": "", "count": cnt}
        if route == "pdf":
            return {"intent": "pdf", "prompt": text, "title": "", "count": 1}
        if route == "code":
            return {"intent": "code", "prompt": text, "title": "", "count": 1}
        return {"intent": "none", "prompt": "", "title": "", "count": 1}

    cand_img = bool(_IMAGE_PREFILTER_RE.search(text))
    cand_img_search = bool(_IMAGE_SEARCH_PREFILTER_RE.search(text))
    cand_pdf = bool(_PDF_PREFILTER_RE.search(text))
    cand_code = bool(_CODE_FILE_PREFILTER_RE.search(text))
    if not (cand_img or cand_img_search or cand_pdf or cand_code):
        return {"intent": "none", "prompt": "", "title": "", "count": 1}

    fallback_cnt = extract_requested_image_count(text, default=1)
    try:
        from services import llm_profiles as llm_prof

        dec_client = llm_prof.resolve_decision_client(fallback=agnes)
        with llm_usage_context(user_id=0, feature="decision_intent"):
            raw = dec_client.generate([
                {"role": "system", "content": _INTENT_CLASSIFIER_PROMPT},
                {"role": "user", "content": text[:1000]},
            ])
        raw = (raw or "").strip()
        raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
        data = json.loads(raw)
        intent = str(data.get("intent") or "none").strip().lower()
        if intent not in ("image", "image_search", "pdf", "code", "none"):
            intent = "none"
        try:
            cnt = int(data.get("count") or fallback_cnt)
        except (TypeError, ValueError):
            cnt = fallback_cnt
        cnt = max(1, min(10, cnt))
        return {
            "intent": intent,
            "prompt": str(data.get("prompt") or text).strip()[:800],
            "title": str(data.get("title") or "").strip()[:100],
            "count": cnt,
        }
    except Exception:
        log.debug("detect_generation_intent fallback to regex heuristic", exc_info=True)
        if cand_pdf:
            return {"intent": "pdf", "prompt": text, "title": "", "count": 1}
        if cand_code:
            return {"intent": "code", "prompt": text, "title": "", "count": 1}
        if cand_img:
            return {"intent": "image", "prompt": text, "title": "", "count": 1}
        if cand_img_search:
            parsed = parse_image_search_query(text)
            if parsed:
                return {"intent": "image_search", "prompt": parsed["query"], "title": "", "count": parsed["count"]}
            return {"intent": "image_search", "prompt": text[:120], "title": "", "count": fallback_cnt}
        return {"intent": "none", "prompt": "", "title": "", "count": 1}


# =========================
# 2. Creative Executive HTML -> PDF Generator
# =========================
def _markdown_to_html_body(md: str) -> str:
    """Convert structured Markdown into crisp semantic HTML for PDF rendering."""
    lines = (md or "").replace("\r\n", "\n").split("\n")
    out: list[str] = []
    in_code = False
    code_buf: list[str] = []
    in_ul = False
    in_ol = False
    table_rows: list[list[str]] = []

    def _flush_lists():
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False

    def _flush_table():
        nonlocal table_rows
        if not table_rows:
            return
        out.append("<table><thead><tr>")
        for cell in table_rows[0]:
            out.append(f"<th>{_inline_md(cell)}</th>")
        out.append("</tr></thead><tbody>")
        for row in table_rows[1:]:
            out.append("<tr>" + "".join(f"<td>{_inline_md(c)}</td>" for c in row) + "</tr>")
        out.append("</tbody></table>")
        table_rows = []

    def _inline_md(s: str) -> str:
        esc = html_mod.escape(s)
        esc = re.sub(r"`([^`]+)`", r"<code>\1</code>", esc)
        esc = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", esc)
        esc = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", esc)
        return esc

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            _flush_lists()
            _flush_table()
            if in_code:
                out.append(f"<pre dir='ltr'><code>{html_mod.escape(chr(10).join(code_buf))}</code></pre>")
                code_buf = []
                in_code = False
            else:
                in_code = True
            continue
        if in_code:
            code_buf.append(line)
            continue

        # Markdown table row
        if "|" in stripped and stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells):
                continue
            _flush_lists()
            table_rows.append(cells)
            continue
        _flush_table()

        if not stripped:
            _flush_lists()
            continue

        hm = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if hm:
            _flush_lists()
            lvl = min(4, len(hm.group(1)))
            out.append(f"<h{lvl}>{_inline_md(hm.group(2))}</h{lvl}>")
            continue

        if stripped.startswith("> "):
            _flush_lists()
            out.append(f"<blockquote>{_inline_md(stripped[2:])}</blockquote>")
            continue

        if re.match(r"^[-*•]\s+", stripped):
            if in_ol:
                out.append("</ol>")
                in_ol = False
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            item_txt = re.sub(r"^[-*•]\s+", "", stripped)
            out.append(f"<li>{_inline_md(item_txt)}</li>")
            continue

        om = re.match(r"^\d+[.)]\s+(.+)$", stripped)
        if om:
            if in_ul:
                out.append("</ul>")
                in_ul = False
            if not in_ol:
                out.append("<ol>")
                in_ol = True
            out.append(f"<li>{_inline_md(om.group(1))}</li>")
            continue

        if re.fullmatch(r"[-*_]{3,}", stripped):
            _flush_lists()
            out.append("<hr/>")
            continue

        _flush_lists()
        out.append(f"<p>{_inline_md(stripped)}</p>")

    if in_code and code_buf:
        out.append(f"<pre dir='ltr'><code>{html_mod.escape(chr(10).join(code_buf))}</code></pre>")
    _flush_lists()
    _flush_table()
    return "\n".join(out)


def build_pdf_html(title: str, markdown_body: str, subtitle: str = "") -> str:
    """Build a publication-grade styled HTML5 document (RTL/LTR aware, bundled Persian font)."""
    is_rtl = detect_is_rtl(f"{title}\n{markdown_body}")
    direction = "rtl" if is_rtl else "ltr"
    align = "right" if is_rtl else "left"
    now = iran_now()
    jy, jm, jd = gregorian_to_jalali(now.year, now.month, now.day)
    date_label = (
        f"{to_fa_digits(jd)} {JALALI_MONTHS_FA[jm]} {to_fa_digits(jy)}"
        if is_rtl
        else now.strftime("%Y-%m-%d")
    )

    font_css = ""
    if os.path.isfile(_FONT_REGULAR):
        font_css += f"""
        @font-face {{
            font-family: 'BotPersian';
            src: url('file://{_FONT_REGULAR}') format('truetype');
            font-weight: 400;
            font-style: normal;
        }}"""
    if os.path.isfile(_FONT_BOLD):
        font_css += f"""
        @font-face {{
            font-family: 'BotPersian';
            src: url('file://{_FONT_BOLD}') format('truetype');
            font-weight: 700;
            font-style: normal;
        }}"""

    body_html = _markdown_to_html_body(markdown_body)
    safe_title = html_mod.escape(title or "سند تولیدشده")
    safe_sub = html_mod.escape(subtitle or "")

    return f"""<!DOCTYPE html>
<html lang="{'fa' if is_rtl else 'en'}" dir="{direction}">
<head>
<meta charset="utf-8"/>
<title>{safe_title}</title>
<style>
{font_css}
@page {{
    size: A4;
    margin: 18mm 16mm 18mm 16mm;
}}
* {{ box-sizing: border-box; }}
body {{
    font-family: 'BotPersian', 'Vazirmatn', 'Noto Sans Arabic', 'DejaVu Sans', sans-serif;
    direction: {direction};
    text-align: {align};
    color: #1e293b;
    font-size: 13px;
    line-height: 1.85;
    margin: 0;
    padding: 0;
}}
.hero {{
    background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%);
    color: #ffffff;
    padding: 22px 26px;
    border-radius: 12px;
    margin-bottom: 20px;
}}
.hero h1 {{
    margin: 0 0 6px 0;
    font-size: 21px;
    font-weight: 700;
    color: #ffffff;
    border: none;
    padding: 0;
}}
.hero .meta {{
    font-size: 11px;
    color: #cbd5e1;
}}
h1, h2, h3, h4 {{
    color: #0f172a;
    margin-top: 18px;
    margin-bottom: 8px;
    page-break-after: avoid;
}}
h2 {{
    font-size: 16px;
    border-bottom: 2px solid #e2e8f0;
    padding-bottom: 4px;
}}
h3 {{ font-size: 14px; color: #1e3a8a; }}
p {{ margin: 0 0 10px 0; }}
ul, ol {{ margin: 6px 0 12px 0; padding-{'right' if is_rtl else 'left'}: 22px; }}
li {{ margin-bottom: 4px; }}
blockquote {{
    margin: 12px 0;
    padding: 10px 14px;
    background: #f1f5f9;
    border-{'right' if is_rtl else 'left'}: 4px solid #3b82f6;
    border-radius: 6px;
    color: #334155;
}}
code {{
    font-family: 'DejaVu Sans Mono', 'Consolas', monospace;
    background: #f1f5f9;
    padding: 1px 5px;
    border-radius: 4px;
    font-size: 11.5px;
    direction: ltr;
    unicode-bidi: embed;
}}
pre {{
    background: #0f172a;
    color: #e2e8f0;
    padding: 12px 14px;
    border-radius: 8px;
    overflow-x: auto;
    font-size: 11px;
    line-height: 1.5;
    margin: 10px 0;
    white-space: pre-wrap;
    word-break: break-word;
}}
pre code {{ background: transparent; color: inherit; padding: 0; }}
table {{
    width: 100%;
    border-collapse: collapse;
    margin: 12px 0;
    font-size: 12px;
}}
th {{
    background: #1e293b;
    color: #ffffff;
    padding: 8px 10px;
    text-align: {align};
}}
td {{
    border: 1px solid #cbd5e1;
    padding: 7px 10px;
}}
tr:nth-child(even) td {{ background: #f8fafc; }}
hr {{ border: none; border-top: 1px solid #cbd5e1; margin: 16px 0; }}
.footer {{
    margin-top: 24px;
    padding-top: 8px;
    border-top: 1px solid #e2e8f0;
    font-size: 10px;
    color: #64748b;
    text-align: center;
}}
</style>
</head>
<body>
<div class="hero">
    <h1>{safe_title}</h1>
    <div class="meta">{safe_sub + '  ·  ' if safe_sub else ''}{html_mod.escape(date_label)}</div>
</div>
{body_html}
<div class="footer">Generated by L Bot · {html_mod.escape(date_label)}</div>
</body>
</html>"""


_ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_PAREN_LTR_RE = re.compile(r"\(([A-Za-z0-9][A-Za-z0-9\s.,:;/_=+*%&'\"-]*)\)")
# Strip pictographic color emojis / variation selectors that monochrome TTF fonts lack (prevents tofu boxes)
_EMOJI_STRIP_RE = re.compile(
    r"[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0000FE0E\U0000FE0F\u200d]+"
)
_RESHAPER_SINGLETON = None


def _get_reshaper():
    global _RESHAPER_SINGLETON
    if _RESHAPER_SINGLETON is None:
        import arabic_reshaper

        _RESHAPER_SINGLETON = arabic_reshaper.ArabicReshaper({
            "delete_harakat": False,
            "support_ligatures": True,
        })
    return _RESHAPER_SINGLETON


def _clean_pdf_text(text: str) -> str:
    """Remove unsupported color emojis & normalize whitespace for crisp TTF rendering."""
    if not text:
        return ""
    s = _EMOJI_STRIP_RE.sub("", str(text))
    s = s.replace("\t", "    ")
    return re.sub(r" {2,}", " ", s).strip()


_COMBINING_MARKS_RE = re.compile(r"([\u064B-\u065F\u0670]+)([^\s\u064B-\u065F\u0670])")


def _reshape_rtl(text: str, base_rtl: bool | None = None) -> str:
    """Shape a SINGLE visual line containing Persian/Arabic glyphs cleanly for fpdf2.
    Always reshapes whenever ANY Persian/Arabic character is present (even if Latin
    scientific names make up >50% of the line!) and protects LTR parenthesized tokens."""
    if not text:
        return ""
    cleaned = _clean_pdf_text(text)
    if not cleaned:
        return ""
    if not _ARABIC_CHAR_RE.search(cleaned):
        return cleaned
    try:
        from bidi.algorithm import get_display

        reshaper = _get_reshaper()
        # Protect parenthesized Latin/numeric runs like `(Species)` or `(2n = 34)`
        protected = _PAREN_LTR_RE.sub("\u200e(\\1)\u200e", cleaned)
        reshaped = reshaper.reshape(protected)
        use_rtl = detect_is_rtl(cleaned) if base_rtl is None else bool(base_rtl)
        visual = get_display(reshaped, base_dir="R" if use_rtl else "L")
        visual = visual.replace("\u200e", "").replace("\u200f", "")
        # `python-bidi` reverses combining marks (harakat) so they precede their base letter;
        # swap them back right after their base glyph so fpdf2 renders diacritics cleanly.
        visual = _COMBINING_MARKS_RE.sub(r"\2\1", visual)
        return visual
    except Exception:
        return cleaned


def _strip_inline_md(text: str) -> str:
    """Strip Markdown inline formatting syntax cleanly while preserving text content."""
    s = str(text or "")
    s = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = re.sub(r"\*\*\*([^*]+)\*\*\*", r"\1", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"__([^_]+)__", r"\1", s)
    s = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    return _clean_pdf_text(s)


def _wrap_and_shape_lines(pdf, text: str, max_width: float, is_rtl: bool) -> list[str]:
    """Logically word-wrap `text` to fit `max_width` FIRST, then apply BiDi/Arabic
    shaping to EACH individual line. This guarantees line 1 is always the start of
    a Persian paragraph and prevents reversed words or scrambled line order."""
    cleaned = _clean_pdf_text(text)
    if not cleaned:
        return []
    safe_w = max(12.0, float(max_width) - 0.8)
    words = cleaned.split(" ")
    logical_lines: list[str] = []
    cur = ""

    for word in words:
        if not word:
            continue
        candidate = f"{cur} {word}".strip() if cur else word
        if pdf.get_string_width(_reshape_rtl(candidate, base_rtl=is_rtl)) <= safe_w:
            cur = candidate
        else:
            if cur:
                logical_lines.append(cur)
            # If a single token exceeds max_width (e.g. long URL/code identifier), hard-split it
            if pdf.get_string_width(_reshape_rtl(word, base_rtl=is_rtl)) > safe_w:
                chunk = ""
                for ch in word:
                    cand_ch = chunk + ch
                    if chunk and pdf.get_string_width(_reshape_rtl(cand_ch, base_rtl=is_rtl)) > safe_w:
                        logical_lines.append(chunk)
                        chunk = ch
                    else:
                        chunk = cand_ch
                cur = chunk
            else:
                cur = word
    if cur:
        logical_lines.append(cur)

    return [_reshape_rtl(ln, base_rtl=is_rtl) for ln in logical_lines]


def _split_md_table_row(line: str) -> list[str]:
    """Split a Markdown table row `| a | b |` cleanly without breaking on escaped
    `\\|` or pipes wrapped inside inline backticks like `` `|` ``."""
    inner = line.strip()
    if inner.startswith("|"):
        inner = inner[1:]
    if inner.endswith("|") and not inner.endswith("\\|"):
        inner = inner[:-1]
    cells: list[str] = []
    buf: list[str] = []
    in_code = False
    i = 0
    n = len(inner)
    while i < n:
        ch = inner[i]
        if ch == "\\" and i + 1 < n and inner[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
            buf.append(ch)
            i += 1
            continue
        if ch == "|" and not in_code:
            cells.append("".join(buf).strip())
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    cells.append("".join(buf).strip())
    return cells


def _parse_markdown_blocks(md: str) -> list[dict]:
    """Parse Markdown into structured document blocks for rich PDF layout rendering."""
    lines = (md or "").replace("\r\n", "\n").split("\n")
    blocks: list[dict] = []
    i = 0
    n = len(lines)

    while i < n:
        raw = lines[i]
        stripped = raw.strip()
        if not stripped:
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i].rstrip())
                i += 1
            if i < n:
                i += 1
            if code_lines:
                blocks.append({"type": "code", "lines": code_lines})
            continue

        # Markdown table (lines starting & containing |)
        if "|" in stripped and stripped.startswith("|") and stripped.endswith("|"):
            t_rows: list[list[str]] = []
            while i < n:
                s = lines[i].strip()
                if not ("|" in s and s.startswith("|") and s.endswith("|")):
                    break
                cells = _split_md_table_row(s)
                if not all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells):
                    t_rows.append(cells)
                i += 1
            if len(t_rows) >= 2:
                header_cols = max(1, len(t_rows[0]))
                norm_rows: list[list[str]] = [t_rows[0]]
                for row in t_rows[1:]:
                    if len(row) < header_cols:
                        norm_rows.append(row + [""] * (header_cols - len(row)))
                    elif len(row) > header_cols:
                        norm_rows.append(row[:header_cols - 1] + [" / ".join(c for c in row[header_cols - 1:] if c)])
                    else:
                        norm_rows.append(row)
                blocks.append({"type": "table", "headers": norm_rows[0], "rows": norm_rows[1:]})
            elif len(t_rows) == 1:
                blocks.append({"type": "paragraph", "text": " | ".join(t_rows[0])})
            continue

        # Horizontal rule
        if re.fullmatch(r"[-*_]{3,}", stripped):
            blocks.append({"type": "hr"})
            i += 1
            continue

        # Heading
        hm = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if hm:
            blocks.append({"type": "heading", "level": len(hm.group(1)), "text": _strip_inline_md(hm.group(2))})
            i += 1
            continue

        # Blockquote / Callout (group consecutive `>` lines)
        if stripped.startswith(">"):
            q_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                i += 1
            q_text = " ".join(ln for ln in q_lines if ln).strip()
            if q_text:
                blocks.append({"type": "callout", "text": _strip_inline_md(q_text)})
            continue

        # Unordered list item
        if re.match(r"^[-*•]\s+", stripped):
            items: list[str] = []
            while i < n and re.match(r"^[-*•]\s+", lines[i].strip()):
                items.append(re.sub(r"^[-*•]\s+", "", lines[i].strip()))
                i += 1
            blocks.append({"type": "ul", "items": items})
            continue

        # Ordered list item
        if re.match(r"^\d+[.)]\s+", stripped):
            items_ol: list[tuple[str, str]] = []
            while i < n:
                om = re.match(r"^(\d+)[.)]\s+(.+)$", lines[i].strip())
                if not om:
                    break
                items_ol.append((om.group(1), om.group(2)))
                i += 1
            blocks.append({"type": "ol", "items": items_ol})
            continue

        # Ordinary paragraph (merge consecutive plain lines until blank or structural marker)
        p_lines: list[str] = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith("#")
                or nxt.startswith(">")
                or nxt.startswith("```")
                or (nxt.startswith("|") and nxt.endswith("|"))
                or re.match(r"^[-*•]\s+", nxt)
                or re.match(r"^\d+[.)]\s+", nxt)
                or re.fullmatch(r"[-*_]{3,}", nxt)
            ):
                break
            p_lines.append(nxt)
            i += 1
        blocks.append({"type": "paragraph", "text": _strip_inline_md(" ".join(p_lines))})

    return blocks


def _render_pdf_via_weasyprint(html_str: str, out_path: str) -> bool:
    try:
        import weasyprint  # type: ignore

        weasyprint.HTML(string=html_str).write_pdf(out_path)
        return os.path.isfile(out_path) and os.path.getsize(out_path) > 500
    except Exception:
        return False


def _render_pdf_via_chrome(html_str: str, out_path: str) -> bool:
    chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
    if not chrome:
        return False
    tmp_html = out_path + ".html"
    try:
        with open(tmp_html, "w", encoding="utf-8") as fh:
            fh.write(html_str)
        cmd = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-dev-shm-usage",
            "--no-pdf-header-footer",
            f"--print-to-pdf={out_path}",
            f"file://{tmp_html}",
        ]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=25, check=False)
        return os.path.isfile(out_path) and os.path.getsize(out_path) > 500
    except Exception:
        return False
    finally:
        try:
            if os.path.isfile(tmp_html):
                os.remove(tmp_html)
        except OSError:
            pass


def _render_pdf_via_fpdf(title: str, markdown_body: str, out_path: str, subtitle: str = "") -> bool:
    """Publication-grade pure-Python RTL+Latin PDF renderer using Vazirmatn + fpdf2.
    Works identically on FadeHost / Linux / macOS without Chrome or WeasyPrint:
    - Unified Persian + Latin + Math font (Vazirmatn) — zero missing Latin glyphs
    - Logical-first word wrapping + per-line BiDi shaping — zero reversed words
    - Real styled tables with RTL column order, zebra shading, wrapped cells, repeating headers
    - Hero cover banner, accented section headings, tinted callout cards, dark code blocks,
      running headers, and crisp page numbers + Jalali date footer."""
    try:
        from fpdf import FPDF
    except ImportError:
        return False

    # Extract optional `> Subtitle: ...` from top of markdown if caller didn't pass subtitle
    body_text = (markdown_body or "").replace("\r\n", "\n").strip()
    if not subtitle and body_text:
        first_nl = body_text.find("\n")
        first_line = body_text[:first_nl] if first_nl != -1 else body_text
        sub_m = re.match(r"^>\s*(?:Subtitle|زیرعنوان)\s*[:：]\s*(.+)$", first_line.strip(), re.IGNORECASE)
        if sub_m:
            subtitle = _strip_inline_md(sub_m.group(1))
            body_text = body_text[first_nl + 1:].strip() if first_nl != -1 else ""

    clean_title = _strip_inline_md(title or "سند PDF") or "سند PDF"
    clean_sub = _strip_inline_md(subtitle)
    is_rtl = detect_is_rtl(f"{clean_title}\n{body_text}")
    align = "R" if is_rtl else "L"

    now = iran_now()
    jy, jm, jd = gregorian_to_jalali(now.year, now.month, now.day)
    date_label = (
        f"{to_fa_digits(jd)} {JALALI_MONTHS_FA[jm]} {to_fa_digits(jy)}"
        if is_rtl
        else now.strftime("%Y-%m-%d")
    )

    # Palette (Executive Slate / Indigo Editorial Theme)
    C_NAVY = (15, 23, 42)         # #0F172A
    C_INDIGO = (30, 58, 138)      # #1E3A8A
    C_ACCENT = (37, 99, 235)      # #2563EB
    C_TEXT = (30, 41, 59)         # #1E293B
    C_MUTED = (100, 116, 139)     # #64748B
    C_BORDER = (203, 213, 225)    # #CBD5E1
    C_LIGHT = (248, 250, 252)     # #F8FAFC
    C_CALLOUT_BG = (239, 246, 255)  # #EFF6FF
    C_CODE_BG = (15, 23, 42)      # #0F172A
    C_CODE_FG = (226, 232, 240)   # #E2E8F0

    font_name = "BotVazir"

    class _DocPDF(FPDF):
        def header(self):
            if self.page_no() <= 1:
                return
            self.set_y(8)
            self.set_font(font_name, "", 8)
            self.set_text_color(*C_MUTED)
            hdr_txt = _reshape_rtl(clean_title[:68], base_rtl=is_rtl)
            self.set_x(self.l_margin)
            self.cell(self.epw, 5, hdr_txt, align=align)
            self.set_draw_color(*C_BORDER)
            self.set_line_width(0.25)
            self.line(self.l_margin, 14.5, self.w - self.r_margin, 14.5)
            self.set_y(17.5)

        def footer(self):
            self.set_y(-13.5)
            self.set_draw_color(*C_BORDER)
            self.set_line_width(0.25)
            self.line(self.l_margin, self.get_y() - 1.5, self.w - self.r_margin, self.get_y() - 1.5)
            self.set_font(font_name, "", 8)
            self.set_text_color(*C_MUTED)
            pg_lbl = (
                _reshape_rtl(f"صفحه {to_fa_digits(self.page_no())}", base_rtl=True)
                if is_rtl
                else f"Page {self.page_no()}"
            )
            dt_lbl = _reshape_rtl(date_label, base_rtl=is_rtl)
            brand_lbl = "@TheLLawlietBot"
            col_w = self.epw / 3.0
            self.set_x(self.l_margin)
            if is_rtl:
                self.cell(col_w, 7, brand_lbl, align="L")
                self.cell(col_w, 7, pg_lbl, align="C")
                self.cell(col_w, 7, dt_lbl, align="R")
            else:
                self.cell(col_w, 7, dt_lbl, align="L")
                self.cell(col_w, 7, pg_lbl, align="C")
                self.cell(col_w, 7, brand_lbl, align="R")

    pdf = _DocPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=17)
    pdf.set_margins(16, 16, 16)

    if os.path.isfile(_FONT_REGULAR):
        pdf.add_font(font_name, "", _FONT_REGULAR)
        pdf.add_font(font_name, "B", _FONT_BOLD if os.path.isfile(_FONT_BOLD) else _FONT_REGULAR)
    else:
        font_name = "Helvetica"

    pdf.add_page()

    def _space_left() -> float:
        return (pdf.h - pdf.b_margin) - pdf.get_y()

    def _ensure_space(need_mm: float):
        if _space_left() < need_mm:
            pdf.add_page()

    def _draw_lines(lines_vis: list[str], x: float, width: float, line_h: float, a: str):
        for ln in lines_vis:
            if _space_left() < line_h + 1:
                pdf.add_page()
            pdf.set_x(x)
            pdf.cell(width, line_h, ln, align=a, new_x="LMARGIN", new_y="NEXT")

    # ---- Hero Cover Banner (Page 1) ----
    pdf.set_font(font_name, "B", 17)
    title_lines = _wrap_and_shape_lines(pdf, clean_title, pdf.epw - 16, is_rtl)
    pdf.set_font(font_name, "", 10)
    sub_lines = _wrap_and_shape_lines(pdf, clean_sub, pdf.epw - 16, is_rtl) if clean_sub else []

    banner_x = pdf.l_margin
    banner_y = pdf.get_y()
    banner_h = 12 + len(title_lines) * 9.0 + (len(sub_lines) * 5.8 + 2 if sub_lines else 0) + 8.5

    # Navy backdrop + bright royal-blue accent strip
    pdf.set_fill_color(*C_NAVY)
    pdf.rect(banner_x, banner_y, pdf.epw, banner_h, style="F")
    pdf.set_fill_color(*C_ACCENT)
    accent_x = (banner_x + pdf.epw - 3.2) if is_rtl else banner_x
    pdf.rect(accent_x, banner_y, 3.2, banner_h, style="F")

    inner_x = banner_x + (6.0 if is_rtl else 9.0)
    inner_w = pdf.epw - 15.0
    cur_y = banner_y + 6.5

    pdf.set_font(font_name, "B", 17)
    pdf.set_text_color(255, 255, 255)
    for tl in title_lines:
        pdf.set_xy(inner_x, cur_y)
        pdf.cell(inner_w, 9.0, tl, align=align)
        cur_y += 9.0

    if sub_lines:
        cur_y += 1.2
        pdf.set_font(font_name, "", 10)
        pdf.set_text_color(203, 213, 225)
        for sl in sub_lines:
            pdf.set_xy(inner_x, cur_y)
            pdf.cell(inner_w, 5.8, sl, align=align)
            cur_y += 5.8

    # Meta pill line inside banner
    cur_y += 2.0
    pdf.set_font(font_name, "", 8.5)
    pdf.set_text_color(148, 163, 184)
    meta_str = _reshape_rtl(f"{date_label}   |   L-Bot Document", base_rtl=is_rtl)
    pdf.set_xy(inner_x, cur_y)
    pdf.cell(inner_w, 5.5, meta_str, align=align)

    pdf.set_y(banner_y + banner_h + 7.0)

    # ---- Table Renderer ----
    def _render_table(headers: list[str], rows: list[list[str]]):
        ncols = len(headers)
        if ncols <= 0:
            return
        # Reverse visual column order for RTL Persian tables (Col 1 on RIGHT)
        disp_headers = list(reversed(headers)) if is_rtl else list(headers)
        disp_rows = [list(reversed(r)) for r in rows] if is_rtl else list(rows)

        # Compute proportional column widths from actual text length (clamped)
        col_weights = []
        for c_idx in range(ncols):
            sample_lens = [len(_strip_inline_md(disp_headers[c_idx]))]
            for r in disp_rows[:15]:
                sample_lens.append(len(_strip_inline_md(r[c_idx])))
            # Weighted blend of header + 80th percentile body length
            sample_lens.sort()
            p80 = sample_lens[int(0.8 * (len(sample_lens) - 1))]
            col_weights.append(max(10.0, min(60.0, float(max(p80, len(_strip_inline_md(disp_headers[c_idx])))))))

        total_w = sum(col_weights) or 1.0
        min_col_w = min(26.0, pdf.epw / max(ncols, 1))
        col_widths = [max(min_col_w, (w / total_w) * pdf.epw) for w in col_weights]
        scale = pdf.epw / sum(col_widths)
        col_widths = [w * scale for w in col_widths]

        pad_x = 3.0
        pad_y = 2.6
        hdr_lh = 5.8
        body_lh = 5.6

        def _measure_row(cells: list[str], is_header: bool) -> tuple[list[list[str]], list[str], float]:
            pdf.set_font(font_name, "B" if is_header else "", 9.5 if is_header else 9.2)
            wrapped_cols: list[list[str]] = []
            col_aligns: list[str] = []
            max_lines = 1
            for c_idx, cell_raw in enumerate(cells):
                c_txt = _strip_inline_md(cell_raw)
                # Pure Latin/scientific cells align left or center cleanly; Persian cells align right
                c_has_fa = bool(_ARABIC_CHAR_RE.search(c_txt))
                c_rtl = is_rtl if c_has_fa else False
                c_align = ("R" if is_rtl else "L") if c_has_fa else ("L" if c_txt else align)
                col_aligns.append(c_align)
                wlines = _wrap_and_shape_lines(pdf, c_txt, col_widths[c_idx] - 2 * pad_x, c_rtl)
                wrapped_cols.append(wlines or [""])
                max_lines = max(max_lines, len(wlines) or 1)
            lh = hdr_lh if is_header else body_lh
            return wrapped_cols, col_aligns, max_lines * lh + 2 * pad_y

        def _draw_row(cells: list[str], is_header: bool, row_idx: int):
            wrapped_cols, col_aligns, row_h = _measure_row(cells, is_header)
            if _space_left() < row_h + 2:
                pdf.add_page()
                if not is_header:
                    _draw_row(disp_headers, True, -1)

            y0 = pdf.get_y()
            x_cursor = pdf.l_margin
            lh = hdr_lh if is_header else body_lh

            if is_header:
                fill_rgb = C_NAVY
                txt_rgb = (255, 255, 255)
                pdf.set_font(font_name, "B", 9.5)
            else:
                fill_rgb = C_LIGHT if (row_idx % 2 == 1) else (255, 255, 255)
                txt_rgb = C_TEXT
                pdf.set_font(font_name, "", 9.2)

            pdf.set_draw_color(*C_BORDER)
            pdf.set_line_width(0.25)

            for c_idx in range(ncols):
                cw = col_widths[c_idx]
                pdf.set_fill_color(*fill_rgb)
                pdf.rect(x_cursor, y0, cw, row_h, style="DF")
                pdf.set_text_color(*txt_rgb)
                lines_c = wrapped_cols[c_idx]
                # Vertically center single-line cells nicely
                content_h = len(lines_c) * lh
                ty = y0 + max(pad_y, (row_h - content_h) / 2.0)
                for ln in lines_c:
                    pdf.set_xy(x_cursor + pad_x, ty)
                    pdf.cell(cw - 2 * pad_x, lh, ln, align=col_aligns[c_idx])
                    ty += lh
                x_cursor += cw

            pdf.set_y(y0 + row_h)

        # Keep table header + first data row together on page
        _, _, h_hdr = _measure_row(disp_headers, True)
        _, _, h_first = _measure_row(disp_rows[0], False) if disp_rows else ([], [], 0.0)
        _ensure_space(h_hdr + min(h_first, 25.0) + 4)

        pdf.ln(1.5)
        _draw_row(disp_headers, True, -1)
        for idx_r, r_cells in enumerate(disp_rows):
            _draw_row(r_cells, False, idx_r)
        pdf.ln(4.0)

    # ---- Render Structured Blocks ----
    blocks = _parse_markdown_blocks(body_text)
    for blk in blocks:
        btype = blk["type"]

        if btype == "heading":
            lvl = blk["level"]
            htxt = blk["text"]
            if lvl <= 2:
                _ensure_space(24)
                pdf.ln(3.5)
                pdf.set_font(font_name, "B", 13.5)
                pdf.set_text_color(*C_NAVY)
                h_lines = _wrap_and_shape_lines(pdf, htxt, pdf.epw - 6.5, is_rtl)
                hy0 = pdf.get_y()
                h_total = len(h_lines) * 7.8
                # Vertical accent bar next to H2
                pdf.set_fill_color(*C_ACCENT)
                bar_x = (pdf.l_margin + pdf.epw - 2.4) if is_rtl else pdf.l_margin
                pdf.rect(bar_x, hy0 + 0.8, 2.4, max(6.0, h_total - 1.2), style="F")
                tx = pdf.l_margin if is_rtl else (pdf.l_margin + 5.0)
                _draw_lines(h_lines, tx, pdf.epw - 5.5, 7.8, align)
                # Subtle hairline rule under H2
                pdf.set_draw_color(*C_BORDER)
                pdf.set_line_width(0.3)
                ry = pdf.get_y() + 1.0
                pdf.line(pdf.l_margin, ry, pdf.l_margin + pdf.epw, ry)
                pdf.set_y(ry + 3.2)
            else:
                _ensure_space(16)
                pdf.ln(2.2)
                pdf.set_font(font_name, "B", 11.5)
                pdf.set_text_color(*C_INDIGO)
                h_lines = _wrap_and_shape_lines(pdf, htxt, pdf.epw, is_rtl)
                _draw_lines(h_lines, pdf.l_margin, pdf.epw, 6.8, align)
                pdf.ln(1.5)

        elif btype == "table":
            _render_table(blk["headers"], blk["rows"])

        elif btype == "callout":
            pdf.set_font(font_name, "", 10.2)
            pad_x, pad_y = 5.5, 3.8
            c_lines = _wrap_and_shape_lines(pdf, blk["text"], pdf.epw - 2 * pad_x - 3.0, is_rtl)
            if not c_lines:
                continue
            box_h = len(c_lines) * 6.4 + 2 * pad_y
            _ensure_space(min(box_h + 4, 45))
            y0 = pdf.get_y()
            pdf.set_fill_color(*C_CALLOUT_BG)
            pdf.rect(pdf.l_margin, y0, pdf.epw, box_h, style="F")
            pdf.set_fill_color(*C_ACCENT)
            bar_x = (pdf.l_margin + pdf.epw - 2.6) if is_rtl else pdf.l_margin
            pdf.rect(bar_x, y0, 2.6, box_h, style="F")
            pdf.set_text_color(*C_INDIGO)
            tx = (pdf.l_margin + pad_x) if is_rtl else (pdf.l_margin + pad_x + 2.6)
            tw = pdf.epw - 2 * pad_x - 2.6
            ty = y0 + pad_y
            for ln in c_lines:
                pdf.set_xy(tx, ty)
                pdf.cell(tw, 6.4, ln, align=align)
                ty += 6.4
            pdf.set_y(y0 + box_h + 3.5)

        elif btype == "code":
            code_lines = blk["lines"]
            pdf.set_font(font_name, "", 8.8)
            pad_x, pad_y, lh = 4.5, 3.5, 5.2
            wrapped_code: list[str] = []
            for cl in code_lines:
                clean_cl = _clean_pdf_text(cl) or " "
                if pdf.get_string_width(clean_cl) <= pdf.epw - 2 * pad_x:
                    wrapped_code.append(clean_cl)
                else:
                    # Hard-wrap long code lines cleanly
                    chunk = ""
                    for ch in clean_cl:
                        if chunk and pdf.get_string_width(chunk + ch) > pdf.epw - 2 * pad_x:
                            wrapped_code.append(chunk)
                            chunk = ch
                        else:
                            chunk += ch
                    if chunk:
                        wrapped_code.append(chunk)
            box_h = len(wrapped_code) * lh + 2 * pad_y
            if box_h <= (pdf.h - pdf.t_margin - pdf.b_margin):
                _ensure_space(box_h + 3)
                y0 = pdf.get_y()
                pdf.set_fill_color(*C_CODE_BG)
                pdf.rect(pdf.l_margin, y0, pdf.epw, box_h, style="F")
                pdf.set_text_color(*C_CODE_FG)
                ty = y0 + pad_y
                for ln in wrapped_code:
                    pdf.set_xy(pdf.l_margin + pad_x, ty)
                    pdf.cell(pdf.epw - 2 * pad_x, lh, ln, align="L")
                    ty += lh
                pdf.set_y(y0 + box_h + 3.5)
            else:
                # Multi-page code block: render line-by-line with dark fill
                pdf.set_fill_color(*C_CODE_BG)
                pdf.set_text_color(*C_CODE_FG)
                for ln in wrapped_code:
                    _ensure_space(lh + 1)
                    pdf.set_x(pdf.l_margin)
                    pdf.cell(pdf.epw, lh, "  " + ln, align="L", fill=True, new_x="LMARGIN", new_y="NEXT")
                pdf.ln(3.0)

        elif btype == "ul":
            indent = 6.0
            for raw_item in blk["items"]:
                item_txt = _strip_inline_md(raw_item)
                if not item_txt:
                    continue
                pdf.set_font(font_name, "", 10.5)
                i_lines = _wrap_and_shape_lines(pdf, item_txt, pdf.epw - indent, is_rtl)
                if not i_lines:
                    continue
                _ensure_space(7.2)
                y0 = pdf.get_y()
                # Blue circular bullet marker
                pdf.set_fill_color(*C_ACCENT)
                dot_x = (pdf.l_margin + pdf.epw - 2.6) if is_rtl else (pdf.l_margin + 1.4)
                pdf.ellipse(dot_x, y0 + 2.4, 1.8, 1.8, style="F")
                pdf.set_text_color(*C_TEXT)
                tx = pdf.l_margin if is_rtl else (pdf.l_margin + indent)
                _draw_lines(i_lines, tx, pdf.epw - indent, 6.6, align)
                pdf.ln(1.2)
            pdf.ln(2.0)

        elif btype == "ol":
            indent = 8.0
            for num_s, raw_item in blk["items"]:
                item_txt = _strip_inline_md(raw_item)
                if not item_txt:
                    continue
                pdf.set_font(font_name, "", 10.5)
                i_lines = _wrap_and_shape_lines(pdf, item_txt, pdf.epw - indent, is_rtl)
                if not i_lines:
                    continue
                _ensure_space(7.2)
                y0 = pdf.get_y()
                pdf.set_font(font_name, "B", 10.0)
                pdf.set_text_color(*C_ACCENT)
                badge = f"{to_fa_digits(num_s)}." if is_rtl else f"{num_s}."
                badge_x = (pdf.l_margin + pdf.epw - indent + 0.5) if is_rtl else pdf.l_margin
                pdf.set_xy(badge_x, y0)
                pdf.cell(indent - 1.0, 6.6, _reshape_rtl(badge, base_rtl=is_rtl), align=align)
                pdf.set_font(font_name, "", 10.5)
                pdf.set_text_color(*C_TEXT)
                tx = pdf.l_margin if is_rtl else (pdf.l_margin + indent)
                pdf.set_y(y0)
                _draw_lines(i_lines, tx, pdf.epw - indent, 6.6, align)
                pdf.ln(1.2)
            pdf.ln(2.0)

        elif btype == "hr":
            pdf.ln(2.0)
            pdf.set_draw_color(*C_BORDER)
            pdf.set_line_width(0.35)
            y_hr = pdf.get_y()
            pdf.line(pdf.l_margin + 12, y_hr, pdf.l_margin + pdf.epw - 12, y_hr)
            pdf.ln(4.0)

        else:  # paragraph
            ptxt = blk.get("text") or ""
            if not ptxt:
                continue
            pdf.set_font(font_name, "", 10.6)
            pdf.set_text_color(*C_TEXT)
            p_lines = _wrap_and_shape_lines(pdf, ptxt, pdf.epw, is_rtl)
            _draw_lines(p_lines, pdf.l_margin, pdf.epw, 6.8, align)
            pdf.ln(2.6)

    pdf.output(out_path)
    return os.path.isfile(out_path) and os.path.getsize(out_path) > 300


def render_markdown_to_pdf(title: str, markdown_body: str, out_path: str, subtitle: str = "") -> str | None:
    """Render `markdown_body` into a styled PDF at `out_path`.
    Returns engine name (`'weasyprint' | 'chrome' | 'fpdf2'`) on success, else None."""
    html_str = build_pdf_html(title, markdown_body, subtitle=subtitle)
    if _render_pdf_via_weasyprint(html_str, out_path):
        return "weasyprint"
    if _render_pdf_via_chrome(html_str, out_path):
        return "chrome"
    if _render_pdf_via_fpdf(title, markdown_body, out_path, subtitle=subtitle):
        return "fpdf2"
    return None


def _safe_filename(stem: str, ext: str) -> str:
    clean = re.sub(r"[^\w\u0600-\u06FF.-]+", "_", str(stem or "document")).strip("._")
    if not clean:
        clean = "document"
    return f"{clean[:48]}.{ext.lstrip('.')}"


_PDF_CONTENT_PROMPT = (
    "You are an expert editorial designer and domain specialist writing the body of a "
    "real, publication-ready PDF document in clean, strictly structured Markdown.\n\n"
    "CRITICAL EXECUTION RULES (NEVER VIOLATE):\n"
    "A. **REAL PDF PIPELINE:** Our system AUTOMATICALLY compiles your Markdown output directly "
    "into a real downloadable `.pdf` file and sends it to the user! NEVER claim you cannot "
    "create a PDF, NEVER write disclaimers like 'امکان ساخت فایل PDF برای من وجود ندارد' or "
    "'این متن را در ویرایشگر Markdown چاپ کنید' — just write the finished document!\n"
    "B. **100% COMPLETE COVERAGE:** Fulfill the ENTIRE requested scope completely in THIS single "
    "response. If the user asks for items 11 to 20, chapters 1–5, or a multi-part analysis, "
    "cover EVERY SINGLE ONE of them thoroughly. NEVER stop after 1–2 examples and NEVER ask "
    "the user to 'send the rest of the text' or 'send the poems'.\n"
    "C. **USE VERIFIED REFERENCE MATERIAL:** If `<verified_reference_material>` is provided in "
    "the user message, treat it as the authoritative source of truth — use its exact verses, "
    "numbering, prosodic meters (`وزن و بحر`), and facts without inventing or altering them.\n"
    "D. **TABLES WITHOUT RAW PIPES:** Inside Markdown table cells, NEVER write a literal `|` "
    "character (use `/` or `‖` for dividers/prosodic boundaries so columns never break).\n\n"
    "MANDATORY PDF DESIGN & LAYOUT PRINCIPLES:\n"
    "1. **Document Header (first 2 lines):**\n"
    "   - Line 1 MUST be a crisp `# Title` (3–9 words).\n"
    "   - Line 2 SHOULD be a 1-line subtitle in the exact format `> Subtitle: ...` (or `> زیرعنوان: ...` in Persian).\n"
    "2. **Executive Summary First:** Immediately open with a concise 2–3 sentence overview summarizing the scope and methodology.\n"
    "3. **Visual Hierarchy & Scannability:**\n"
    "   - Organize content into numbered major sections (`## ۱. ...`, `## ۲. ...` in Persian, or `## 1. ...` in English) and focused subsections (`### ...`).\n"
    "   - Keep paragraphs crisp (2–4 sentences max). Use bullet lists and structured tables.\n"
    "   - For long multi-item tasks (e.g., 10 poems/ghazals), make sure EVERY item gets a dedicated, clean, compact section (e.g., compact table per ghazal/couplet rather than wasting pages on one word per row when covering 10 poems).\n"
    "4. **Structured Tables (`| Col 1 | Col 2 | Col 3 |`):**\n"
    "   - Use 2 to 4 columns with concise cell values.\n"
    "   - Include exact scientific/technical/prosodic terms cleanly (`U`, `–`, `Helianthus annuus`, `API`).\n"
    "5. **Callouts & Highlights:** Use blockquotes (`> ...`) for key insights, prosodic meters, formulas, or definitions.\n"
    "6. **Clean Typography:**\n"
    "   - Do NOT use raw HTML tags, ASCII art diagrams, or decorative emojis.\n"
    "   - Write in the user's language (fluent, natural Persian with proper نیم‌فاصله when the request is in Persian).\n"
    "   - Output ONLY the final Markdown document, with no conversational preamble or closing chatter."
)

_PDF_REFUSAL_LINE_RE = re.compile(
    r"(?:"
    r"امکان\s*ساخت\s*فایل\s*pdf"
    r"|نمی‌?توانم\s*فایل\s*pdf"
    r"|قادر\s*به\s*(?:ساخت|تولید)\s*(?:فایل\s*)?pdf\s*نیستم"
    r"|در\s*هر\s*ویرایشگر\s*markdown\s*باز\s*کنید"
    r"|با\s*ابزار\s*چاپ\s*به\s*pdf\s*تبدیل\s*کنید"
    r"|i\s+cannot\s+(?:directly\s+)?(?:create|generate)\s+(?:a\s+)?pdf\s+file"
    r")",
    re.IGNORECASE,
)

_GANJOOR_POETS: tuple[tuple[str, str, str], ...] = (
    ("حافظ", "/hafez/ghazal/sh", "حافظ شیرازی — غزلیات"),
    ("hafez", "/hafez/ghazal/sh", "حافظ شیرازی — غزلیات"),
    ("سعدی", "/saadi/divan/ghazals/sh", "سعدی شیرازی — غزلیات"),
    ("مولوی", "/moulavi/shams/ghazalsh/sh", "مولانا — غزلیات شمس"),
    ("مولانا", "/moulavi/shams/ghazalsh/sh", "مولانا — غزلیات شمس"),
    ("خیام", "/khayyam/robaee/sh", "عمر خیام — رباعیات"),
    ("عطار", "/attar/divana/ghazal-attar/sh", "عطار نیشابوری — غزلیات"),
    ("پروین", "/parvin/divanp/ghazalp/sh", "پروین اعتصامی"),
    ("شهریار", "/shahriar/gozidegh/sh", "شهریار — غزلیات"),
)

_PERSIAN_DIGIT_TRANS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def _extract_ganjoor_request(user_request: str) -> tuple[str, str, list[int]] | None:
    """Detect requests asking for specific numbered Persian poems (e.g. 'غزل ۱۱ تا ۲۰ حافظ').
    Returns `(url_prefix, poet_label, poem_numbers)` or None."""
    norm = str(user_request or "").translate(_PERSIAN_DIGIT_TRANS).replace("\u200c", " ")
    low = norm.lower()
    matched_poet = None
    for kw, prefix, label in _GANJOOR_POETS:
        if kw in low:
            matched_poet = (prefix, label)
            break
    if not matched_poet:
        return None
    if not re.search(r"(?:غزل|رباعی|شماره|شعر|قصیده|ghazal|poem)", low):
        return None

    nums: list[int] = []
    # Match ranges like "11 تا 20" or "11-20" or "11 الی 20"
    range_m = re.search(r"\b(\d{1,3})\s*(?:تا|الی|to|-|–|—)\s*(\d{1,3})\b", low)
    if range_m:
        a, b = int(range_m.group(1)), int(range_m.group(2))
        if 1 <= a <= b <= 900:
            nums = list(range(a, min(b, a + 14) + 1))  # cap at 15 poems per PDF
    else:
        single_m = re.search(r"(?:غزل|رباعی|شماره|شعر|قصیده|ghazal|poem)\s*(?:شماره)?\s*(\d{1,3})\b", low)
        if single_m:
            n = int(single_m.group(1))
            if 1 <= n <= 900:
                nums = [n]
    if not nums:
        return None
    return matched_poet[0], matched_poet[1], nums


def _fetch_single_ganjoor_poem(url_prefix: str, num: int) -> dict | None:
    try:
        from infra import HTTP
        r = HTTP.get(
            "https://api.ganjoor.net/api/ganjoor/poem",
            params={
                "url": f"{url_prefix}{num}",
                "catInfo": "false", "catPoems": "false", "rhymes": "false",
                "recitations": "false", "images": "false", "songs": "false",
                "comments": "false", "verseDetails": "false", "navigation": "false",
            },
            headers={"User-Agent": "L-Bot/1.0", "Accept": "application/json"},
            timeout=6,
        )
        if r.status_code != 200:
            return None
        d = r.json() or {}
        plain = (d.get("plainText") or "").strip()
        if not plain:
            return None
        meter = ""
        sections = d.get("sections") or []
        if isinstance(sections, list) and sections and isinstance(sections[0], dict):
            gm = sections[0].get("ganjoorMetre")
            if isinstance(gm, dict):
                meter = str(gm.get("rhythm") or "").strip()
        return {
            "num": num,
            "title": str(d.get("title") or f"شماره {num}").strip(),
            "meter": meter,
            "plain": plain,
        }
    except Exception:
        return None


def _fetch_pdf_reference_material(user_request: str) -> str:
    """Fetch authoritative reference data before generating a PDF when applicable
    (currently: exact verified Persian poems + prosodic meters from Ganjoor API)."""
    greq = _extract_ganjoor_request(user_request)
    if not greq:
        return ""
    url_prefix, poet_label, nums = greq
    from concurrent.futures import ThreadPoolExecutor

    fetched: list[dict] = []
    try:
        with ThreadPoolExecutor(max_workers=min(5, len(nums))) as pool:
            for item in pool.map(lambda n: _fetch_single_ganjoor_poem(url_prefix, n), nums):
                if item:
                    fetched.append(item)
    except Exception:
        return ""
    if not fetched:
        return ""
    fetched.sort(key=lambda x: x["num"])
    parts = [f"منبع رسمی گنجور ({poet_label}) — متن و وزن دقیق اشعار درخواست‌شده:"]
    for it in fetched:
        lines = [ln.strip() for ln in it["plain"].splitlines() if ln.strip()]
        # Format couplets cleanly (hemistich 1 / hemistich 2)
        couplets = []
        for idx in range(0, len(lines), 2):
            m1 = lines[idx]
            m2 = lines[idx + 1] if idx + 1 < len(lines) else ""
            couplets.append(f"  {idx // 2 + 1}. {m1}  ///  {m2}" if m2 else f"  {idx // 2 + 1}. {m1}")
        meter_line = f"وزن و بحر رسمی گنجور: {it['meter']}" if it["meter"] else ""
        parts.append(f"### {it['title']}\n{meter_line}\n" + "\n".join(couplets))
    log.info("PDF reference grounding: fetched %d verified poems from Ganjoor (%s)", len(fetched), poet_label)
    return "\n\n".join(parts)


def _strip_pdf_refusal_lines(md: str) -> str:
    """Remove any stray LLM disclaimer claiming it cannot build a real PDF."""
    cleaned_lines: list[str] = []
    for ln in (md or "").splitlines():
        if _PDF_REFUSAL_LINE_RE.search(ln):
            continue
        cleaned_lines.append(ln)
    return "\n".join(cleaned_lines).strip()


def generate_pdf_artifact(user_request: str, title_hint: str = "", client=None) -> dict | None:
    """Generate a complete styled PDF document for `user_request`.
    Automatically grounds Persian classical poetry requests via Ganjoor API and
    uses a generous output token budget so multi-item PDFs are never cut short.
    Returns `{path, filename, title, engine, outdir}` or None."""
    llm = client or agnes
    ref_block = _fetch_pdf_reference_material(user_request)
    user_payload = user_request[:3000]
    if ref_block:
        user_payload = (
            f"{user_payload}\n\n"
            f"<verified_reference_material>\n{ref_block[:18000]}\n</verified_reference_material>\n\n"
            "از متن و وزن دقیق موجود در <verified_reference_material> استفاده کن و همه موارد درخواست‌شده را کامل (بدون حذف و بدون درخواست ارسال متن از کاربر) در همین سند پیاده‌سازی کن."
        )

    messages = [
        {"role": "system", "content": _PDF_CONTENT_PROMPT},
        {"role": "user", "content": user_payload},
    ]
    with llm_usage_context(user_id=0, feature="filegen_pdf"):
        try:
            md = (llm.generate(messages, max_tokens=12000) or "").strip()
        except TypeError:
            md = (llm.generate(messages) or "").strip()
    md = _strip_pdf_refusal_lines(md)
    if not md:
        return None

    lines = md.splitlines()
    title = title_hint.strip()
    if lines and lines[0].lstrip().startswith("# "):
        title = lines[0].lstrip()[2:].strip()
        md = "\n".join(lines[1:]).strip()
    if not title:
        title = "سند PDF"

    req_dir = os.path.join(_GEN_DIR, f"pdf_{uuid.uuid4().hex[:10]}")
    os.makedirs(req_dir, exist_ok=True)
    fname = _safe_filename(title, "pdf")
    out_path = os.path.join(req_dir, fname)
    engine = render_markdown_to_pdf(title, md, out_path)
    if not engine:
        shutil.rmtree(req_dir, ignore_errors=True)
        return None
    return {"path": out_path, "filename": fname, "title": title, "engine": engine, "outdir": req_dir}


# =========================
# 3. Code File & Multi-File ZIP Generator
# =========================
_CODE_GEN_PROMPT = (
    "You are a senior software engineer generating downloadable code files for a user.\n"
    "Output ONLY a single valid JSON object (no markdown fences, no commentary) in this exact format:\n"
    '{"project_name": "short_ascii_slug", "summary": "concise Persian summary & quick run steps", '
    '"files": [{"path": "relative/path.ext", "content": "full file source code"}]}\n'
    "Rules:\n"
    "- Generate complete, clean, runnable, bug-free source files.\n"
    "- Use relative paths only (no leading /, no ..). At most 15 files.\n"
    "- If the user asks for a single script/file, return 1 item in 'files'; "
    "if they ask for a multi-file project (e.g. HTML+CSS+JS or multi-module app), return all needed files."
)


def _sanitize_rel_path(raw_path: str) -> str | None:
    p = str(raw_path or "").replace("\\", "/").strip().lstrip("/")
    if not p or "\x00" in p or len(p) > 120:
        return None
    parts = [seg for seg in p.split("/") if seg and seg != "."]
    if not parts or any(seg == ".." for seg in parts):
        return None
    return "/".join(parts)


def generate_code_artifact(user_request: str, client=None) -> dict | None:
    """Generate 1 code file (sent directly) or 2+ files packed into a `.zip` archive.
    Returns `{path, filename, is_zip, file_list, summary, outdir}` or None."""
    llm = client or agnes
    with llm_usage_context(user_id=0, feature="filegen_code"):
        raw = (llm.generate([
            {"role": "system", "content": _CODE_GEN_PROMPT},
            {"role": "user", "content": user_request[:3000]},
        ]) or "").strip()
    if not raw:
        return None

    # Robust JSON extraction even if wrapped in ```json ... ```
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()
    m = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except Exception:
        return None

    raw_files = data.get("files")
    if not isinstance(raw_files, list) or not raw_files:
        return None

    valid_files: list[tuple[str, str]] = []
    total_bytes = 0
    for item in raw_files[:15]:
        if not isinstance(item, dict):
            continue
        rel = _sanitize_rel_path(item.get("path"))
        content = str(item.get("content") or "")
        if not rel or not content.strip():
            continue
        enc_len = len(content.encode("utf-8"))
        if total_bytes + enc_len > 512 * 1024:
            break
        total_bytes += enc_len
        valid_files.append((rel, content))

    if not valid_files:
        return None

    summary = str(data.get("summary") or "").strip()[:800]
    proj_slug = re.sub(r"[^A-Za-z0-9_-]+", "_", str(data.get("project_name") or "project")).strip("_") or "project"

    req_dir = os.path.join(_GEN_DIR, f"code_{uuid.uuid4().hex[:10]}")
    os.makedirs(req_dir, exist_ok=True)

    if len(valid_files) == 1:
        rel, content = valid_files[0]
        fname = os.path.basename(rel)
        out_path = os.path.join(req_dir, fname)
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(content)
        return {
            "path": out_path,
            "filename": fname,
            "is_zip": False,
            "file_list": [rel],
            "summary": summary,
            "outdir": req_dir,
        }

    zip_name = f"{proj_slug[:40]}.zip"
    zip_path = os.path.join(req_dir, zip_name)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel, content in valid_files:
            zf.writestr(rel, content.encode("utf-8"))

    return {
        "path": zip_path,
        "filename": zip_name,
        "is_zip": True,
        "file_list": [rel for rel, _ in valid_files],
        "summary": summary,
        "outdir": req_dir,
    }



def run_image_generation(bot_instance, message, prompt: str, agnes_client=None, http_client=None):
    """Shared image-generation pipeline used when natural-language chat auto-routes
    an image-creation request to the `/pic` engine."""
    from bots import admin_notifier
    from infra import HTTP as _default_http
    from metrics import METRICS
    from services import panel_settings as ps
    from services.streaming import _safe_reply_to, rate_limited_reply, sanitize_backtick_span
    import traceback

    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        return False
    if not rate_limited_reply(message, "pic"):
        return True
    if not ps.feature_gate_message(bot_instance, message, "pic", explicit=True):
        return True

    llm = agnes_client or agnes
    http = http_client or _default_http
    processing_msg = None
    try:
        bot_instance.send_chat_action(message.chat.id, "upload_photo")
        processing_msg = _safe_reply_to(bot_instance, message, "🎨 در حال ساخت تصویر")

        response = llm.generate_image(clean_prompt)
        if response.status_code != 200:
            log.warning("Auto /pic image API non-200: %d — %s", response.status_code, (response.text or "")[:300])
            from ai import AgnesClient
            user_err, is_bug = AgnesClient.format_image_api_error(response)
            if not is_bug:
                if processing_msg:
                    try:
                        bot_instance.edit_message_text(
                            text=user_err,
                            chat_id=message.chat.id,
                            message_id=processing_msg.message_id,
                            parse_mode="Markdown",
                        )
                    except Exception:
                        try:
                            bot_instance.edit_message_text(
                                text=user_err,
                                chat_id=message.chat.id,
                                message_id=processing_msg.message_id,
                            )
                        except Exception:
                            pass
                return True
            raise RuntimeError(f"Image API returned {response.status_code}: {(response.text or '')[:180]}")

        image_bytes = (
            llm.extract_image_bytes(response, http_client=http)
            if hasattr(llm, "extract_image_bytes")
            else agnes.extract_image_bytes(response, http_client=http)
        )
        if image_bytes:
            try:
                bot_instance.delete_message(message.chat.id, processing_msg.message_id)
            except Exception:
                try:
                    bot_instance.edit_message_text(
                        text="✅ تصویر آماده شد.",
                        chat_id=message.chat.id,
                        message_id=processing_msg.message_id,
                    )
                except Exception:
                    pass
            display_prompt = clean_prompt if len(clean_prompt) <= 900 else clean_prompt[:900] + "..."
            caption_text = f"🎨 خروجی ساخت تصویر:\n\n`{sanitize_backtick_span(display_prompt)}`"
            sent_p = bot_instance.send_photo(
                chat_id=message.chat.id,
                photo=image_bytes,
                reply_to_message_id=message.message_id,
                caption=caption_text,
                parse_mode="Markdown",
            )
            from services.reactions import mark_non_chat_message

            mark_non_chat_message(sent_p, kind="pic")
            return True
        if processing_msg:
            bot_instance.edit_message_text(
                text="❌ خطا در سرور ساخت تصویر. امکان تولید تصویر وجود ندارد.",
                chat_id=message.chat.id,
                message_id=processing_msg.message_id,
            )
        return True
    except Exception:
        log.error("AUTO IMAGE GENERATION ERROR", exc_info=True)
        METRICS["llm_errors"] += 1
        admin_notifier.notify("image_generation_error", traceback.format_exc(limit=5))
        if processing_msg:
            try:
                bot_instance.edit_message_text(
                    text="❌ خطا در ساخت یا ارسال تصویر رخ داد.",
                    chat_id=message.chat.id,
                    message_id=processing_msg.message_id,
                )
            except Exception:
                pass
        else:
            _safe_reply_to(bot_instance, message, "❌ خطا در ساخت تصویر رخ داد.")
        return True

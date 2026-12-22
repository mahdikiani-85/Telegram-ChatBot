"""Web Image Search Service (Bing Images -> Tavily Images -> Wikimedia Commons).

Finds and downloads 1..10 validated real photos from the web for natural Persian
& English requests (e.g., `2 تا عکس از هلو کیتی بفرست`, `عکس گربه پیدا کن`,
`find 3 photos of Tokyo at night`, `/img <query>`).

Explicitly distinguishes web image search ("پیدا کن / بفرست / بیار / find / send")
from AI image generation ("بساز / بکش / طراحی کن / generate / draw" -> `/pic`).
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import html
import io
import logging
import re
from urllib.parse import quote_plus

from PIL import Image
from telebot import types

from config import TAVILY_API_KEY, TAVILY_SEARCH_URL
from infra import HTTP

log = logging.getLogger("L-bot")

_PERSIAN_DIGITS_MAP = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")

_WORD_NUMS = {
    "یه": 1, "یک": 1, "یکی": 1, "a": 1, "an": 1, "one": 1,
    "دو": 2, "two": 2, "couple": 2,
    "سه": 3, "three": 3,
    "چهار": 4, "four": 4, "چند": 4, "چندتا": 4, "few": 4, "some": 4, "several": 4,
    "پنج": 5, "five": 5,
    "شش": 6, "شیش": 6, "six": 6,
    "هفت": 7, "seven": 7,
    "هشت": 8, "eight": 8,
    "نه": 9, "nine": 9,
    "ده": 10, "ten": 10,
}

# Verbs that explicitly mean AI IMAGE GENERATION (must NEVER hijack to web search)
_GEN_VERB_RE = re.compile(
    r"(?:بساز|بکش|تولید\s*کن|طراحی\s*کن|درست\s*کن|خلق\s*کن|نقاشی\s*کن|بزن\s*برام|"
    r"generate|create|draw|paint|sketch|render|design|imagine|ai\s+image|ai\s+art)",
    re.IGNORECASE,
)

# Verbs that explicitly mean WEB IMAGE SEARCH / FETCH
_SEARCH_VERB_RE = re.compile(
    r"(?:بفرست|پیدا\s*کن|سرچ\s*کن|جستجو\s*کن|جست\s*و\s*جو\s*کن|بیار|بده|نشون\s*بده|نشان\s*بده|بگرد|"
    r"برام\s*بفرست|برام\s*پیدا|برام\s*بیار|دانلود\s*کن|"
    r"\bfind\b|\bsearch\b|\bshow\b|\bsend\b|\bget\b|\bfetch\b|\bgoogle\b|\blook\s*up\b)",
    re.IGNORECASE,
)

_IMAGE_NOUN_RE = re.compile(
    r"(?:عکس(?:\u200c?ها|های|ی)?|تصویر|تصاویر|والپیپر|پس[\s\u200c]*زمینه|"
    r"\bimages?\b|\bphotos?\b|\bpictures?\b|\bpics?\b|\bwallpapers?\b)",
    re.IGNORECASE,
)

_COUNT_EXTRACT_RE = re.compile(
    r"(?:^|\s)(\d{1,2}|یه|یک|یکی|دو|سه|چهار|پنج|شش|شیش|هفت|هشت|نه|ده|چند|چندتا|"
    r"one|two|three|four|five|six|seven|eight|nine|ten|few|some|several|couple)"
    r"(?:\s*(?:تا|عدد|دونه|دانه|مورد))?\s+"
    r"(?:عکس(?:\u200c?ها|های|ی)?|تصویر|تصاویر|والپیپر|images?|photos?|pictures?|pics?|wallpapers?)",
    re.IGNORECASE,
)

_BAD_IMG_URL_RE = re.compile(
    r"(?:\.svg(?:$|\?)|\.ico(?:$|\?)|\.gif(?:$|\?)|favicon|logo-small|sprite|pixel|1x1|blank\.)",
    re.IGNORECASE,
)

_HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/128.0 Safari/537.36",
    "Accept-Language": "en-US,en;q=0.9,fa;q=0.8",
}


def extract_requested_image_count(text: str, default: int = 1) -> int:
    """Extract requested image count (1..10) from Persian or English text."""
    norm = str(text or "").translate(_PERSIAN_DIGITS_MAP).replace("\u200c", " ").strip()
    m = _COUNT_EXTRACT_RE.search(norm)
    if m:
        tok = m.group(1).strip().lower()
        if tok.isdigit():
            return max(1, min(10, int(tok)))
        if tok in _WORD_NUMS:
            return max(1, min(10, _WORD_NUMS[tok]))
    # Standalone leading number like "3 hello kitty" (for `/img 3 hello kitty`)
    m2 = re.match(r"^(\d{1,2})\s+(?:تا\s+)?(.+)$", norm)
    if m2:
        val = int(m2.group(1))
        if 1 <= val <= 10:
            return val
    return max(1, min(10, int(default)))


def parse_image_search_query(text: str) -> dict | None:
    """Parse an explicit natural-language web image search request.

    Examples:
      - `2 تا عکس از هلو کیتی بفرست` -> `{query: "هلو کیتی", count: 2}`
      - `عکس برج میلاد پیدا کن` -> `{query: "برج میلاد", count: 1}`
      - `send 3 photos of Tokyo at night` -> `{query: "Tokyo at night", count: 3}`
      - `عکس گربه فضانورد بساز` -> `None` (generation verb -> `/pic`, not search!)
    """
    if not text:
        return None
    s = str(text).strip()
    if not s or len(s) > 140 or "\n" in s or s.startswith("/"):
        return None
    if "http://" in s.lower() or "https://" in s.lower():
        return None

    norm = s.translate(_PERSIAN_DIGITS_MAP).replace("\u200c", " ").replace("ي", "ی").replace("ك", "ک")
    norm = re.sub(r"\s+", " ", norm).strip()

    # Never hijack AI image generation requests
    if _GEN_VERB_RE.search(norm):
        return None
    if not _IMAGE_NOUN_RE.search(norm):
        return None
    if not _SEARCH_VERB_RE.search(norm):
        return None

    count = extract_requested_image_count(norm, default=1)

    # Strip boilerplate command words & count tokens to isolate the clean subject query
    q = norm
    q = re.sub(
        r"^(?:لطف[اً]?|لطفا|میشه|می\s*شه|می\s*تونی|برام|برای\s*من|توی?\s*گوگل|از\s*گوگل|از\s*اینترنت|"
        r"please|can\s+you|could\s+you|hey|find|search|show|send|get|fetch|google)\s+",
        "", q, flags=re.IGNORECASE,
    )
    q = re.sub(
        r"(?:^|\s)(?:\d{1,2}|یه|یک|یکی|دو|سه|چهار|پنج|شش|شیش|هفت|هشت|نه|ده|چند|چندتا|"
        r"a|an|one|two|three|four|five|six|seven|eight|nine|ten|few|some|several|couple)"
        r"(?:\s*(?:تا|عدد|دونه|دانه|مورد))?\s+(?=(?:عکس|تصویر|تصاویر|والپیپر|images?|photos?|pictures?|pics?|wallpapers?))",
        " ", q, flags=re.IGNORECASE,
    )
    q = re.sub(
        r"(?:عکس(?:\s*ها|های|ی)?|تصویر|تصاویر|والپیپر|پس\s*زمینه|"
        r"\bimages?\b|\bphotos?\b|\bpictures?\b|\bpics?\b|\bwallpapers?\b)",
        " ", q, flags=re.IGNORECASE,
    )
    q = re.sub(
        r"(?:\bfrom\s+google\b|\bon\s+google\b|\bme\b|\bfor\s+me\b|\bof\b|"
        r"از\s*گوگل|تو\s*گوگل|توی\s*گوگل|در\s*گوگل|از\s*اینترنت|"
        r"رو\s+|را\s+|برام|برای\s*من|لطف[اً]?|لطفا|"
        r"بفرست|پیدا\s*کن|سرچ\s*کن|جستجو\s*کن|جست\s*و\s*جو\s*کن|بیار|بده|نشون\s*بده|نشان\s*بده|بگرد|دانلود\s*کن|"
        r"\bfind\b|\bsearch\b|\bshow\b|\bsend\b|\bget\b|\bfetch\b)",
        " ", q, flags=re.IGNORECASE,
    )
    q = re.sub(r"^(?:از|در\s*مورد|درباره|مربوط\s*به)\s+", "", q.strip())
    q = re.sub(r"[?؟!.,،]+$", "", q).strip()
    q = re.sub(r"\s+", " ", q).strip()
    if len(q) < 2:
        return None
    return {"query": q[:100], "count": count}


def _search_bing_images(query: str, limit: int = 20) -> list[dict]:
    """Tier 1: Bing Images async endpoint — fast, high-res direct URLs, no API key needed."""
    results: list[dict] = []
    seen: set[str] = set()
    try:
        r = HTTP.get(
            "https://www.bing.com/images/async",
            params={"q": query, "first": 1, "count": max(15, limit), "adlt": "moderate"},
            headers=_HTTP_HEADERS,
            timeout=10,
        )
        if r.status_code != 200 or not r.text:
            return results
        # Bing embeds JSON metadata inside HTML-escaped `m="{&quot;murl&quot;:...}"` attributes
        for m in re.finditer(r"murl&quot;:&quot;(https?://[^&]+?)&quot;", r.text):
            url = html.unescape(m.group(1)).strip()
            if not url or url in seen or _BAD_IMG_URL_RE.search(url):
                continue
            seen.add(url)
            results.append({"url": url, "source": "bing"})
            if len(results) >= limit:
                break
    except Exception:
        log.debug("Bing image search failed for %r", query, exc_info=True)
    return results


def _search_tavily_images(query: str, limit: int = 10) -> list[dict]:
    """Tier 2: Tavily web search with `include_images=True` (when TAVILY_API_KEY is set)."""
    if not TAVILY_API_KEY:
        return []
    results: list[dict] = []
    seen: set[str] = set()
    try:
        r = HTTP.post(
            TAVILY_SEARCH_URL,
            json={
                "api_key": TAVILY_API_KEY,
                "query": query,
                "search_depth": "basic",
                "include_images": True,
                "max_results": min(10, max(5, limit)),
            },
            timeout=10,
        )
        if r.status_code != 200:
            return []
        data = r.json() or {}
        for item in (data.get("images") or []):
            url = item.get("url") if isinstance(item, dict) else (item if isinstance(item, str) else "")
            url = str(url or "").strip()
            if not url.startswith("http") or url in seen or _BAD_IMG_URL_RE.search(url):
                continue
            seen.add(url)
            results.append({"url": url, "source": "tavily"})
            if len(results) >= limit:
                break
    except Exception:
        log.debug("Tavily image search failed for %r", query, exc_info=True)
    return results


def _search_wikimedia_images(query: str, limit: int = 10) -> list[dict]:
    """Tier 3: Wikimedia Commons API fallback (reliable for landmarks, science, public figures)."""
    results: list[dict] = []
    try:
        r = HTTP.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": f"filetype:bitmap {query}",
                "gsrnamespace": 6,
                "gsrlimit": min(15, max(5, limit)),
                "prop": "imageinfo",
                "iiprop": "url|mime|size",
                "iiurlwidth": 1280,
                "format": "json",
            },
            headers={"User-Agent": "L-Bot/1.0 (Telegram Image Search)"},
            timeout=8,
        )
        if r.status_code != 200:
            return []
        pages = ((r.json() or {}).get("query") or {}).get("pages") or {}
        for pg in pages.values():
            infos = pg.get("imageinfo") or []
            if not infos:
                continue
            info = infos[0]
            mime = str(info.get("mime") or "").lower()
            if not mime.startswith("image/") or "svg" in mime:
                continue
            url = str(info.get("thumburl") or info.get("url") or "").strip()
            if url.startswith("http"):
                results.append({"url": url, "source": "wikimedia"})
            if len(results) >= limit:
                break
    except Exception:
        log.debug("Wikimedia image search failed for %r", query, exc_info=True)
    return results


def search_web_images(query: str, count: int = 1) -> list[dict]:
    """Return candidate image URLs from Bing Images -> Tavily -> Wikimedia Commons."""
    q = (query or "").strip()
    if not q:
        return []
    want = max(1, min(10, int(count or 1)))
    target_pool = max(want * 4, 12)

    candidates = _search_bing_images(q, limit=target_pool)
    seen = {c["url"] for c in candidates}

    if len(candidates) < want * 2:
        for item in _search_tavily_images(q, limit=target_pool):
            if item["url"] not in seen:
                seen.add(item["url"])
                candidates.append(item)

    if len(candidates) < want:
        for item in _search_wikimedia_images(q, limit=target_pool):
            if item["url"] not in seen:
                seen.add(item["url"])
                candidates.append(item)

    return candidates


def _download_and_validate_image(url: str) -> bytes | None:
    """Fetch `url`, verify it is a valid non-tiny image with Pillow, and return
    Telegram-ready JPEG/PNG bytes (max 10MB)."""
    try:
        r = HTTP.get(
            url,
            headers={**_HTTP_HEADERS, "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8"},
            timeout=10,
            allow_redirects=True,
        )
        if r.status_code != 200 or not r.content:
            return None
        if len(r.content) < 2500 or len(r.content) > 10 * 1024 * 1024:
            return None
        with Image.open(io.BytesIO(r.content)) as im:
            w, h = im.size
            if w < 120 or h < 120:
                return None
            # Telegram rejects extreme aspect ratios (> 20:1) or exotic color modes
            ratio = max(w / max(h, 1), h / max(w, 1))
            if ratio > 8.0:
                return None
            fmt = (im.format or "").upper()
            if fmt in ("JPEG", "PNG") and w <= 2560 and h <= 2560 and len(r.content) <= 5 * 1024 * 1024:
                return r.content
            rgb = im.convert("RGB")
            if max(w, h) > 2048:
                rgb.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            rgb.save(buf, format="JPEG", quality=88, optimize=True)
            return buf.getvalue()
    except Exception:
        return None


def fetch_web_images(query: str, count: int = 1) -> list[dict]:
    """Search and download `count` (1..10) validated Telegram-ready images for `query`."""
    want = max(1, min(10, int(count or 1)))
    candidates = search_web_images(query, count=want)
    if not candidates:
        return []

    # Probe candidates in parallel batches so broken hotlinks never stall delivery
    picked: list[dict] = []
    batch = candidates[: max(want * 3, 12)]
    with ThreadPoolExecutor(max_workers=min(5, len(batch))) as pool:
        fut_map = {pool.submit(_download_and_validate_image, item["url"]): idx for idx, item in enumerate(batch)}
        ordered: dict[int, tuple[dict, bytes]] = {}
        for fut in as_completed(fut_map):
            idx = fut_map[fut]
            try:
                raw = fut.result()
                if raw:
                    ordered[idx] = (batch[idx], raw)
            except Exception:
                pass
            if len(ordered) >= want * 2:
                break
        for idx in sorted(ordered):
            meta, raw = ordered[idx]
            picked.append({"bytes": raw, "url": meta["url"], "source": meta.get("source", "web")})
            if len(picked) >= want:
                break
    return picked


def run_image_search(bot_instance, message, query: str, count: int = 1) -> bool:
    """End-to-end Telegram handler helper: search, download, and deliver 1..10 images."""
    from db import repo
    from metrics import METRICS
    from services import panel_settings as ps
    from services.streaming import _safe_reply_to, rate_limited_reply, to_fa_digits

    clean_q = (query or "").strip()
    if not clean_q:
        return False
    want = max(1, min(10, int(count or 1)))
    if not ps.feature_gate_message(bot_instance, message, "chat", explicit=True, chat_id=str(message.chat.id)):
        return True
    if not rate_limited_reply(message, "chat"):
        return True

    status = None
    try:
        try:
            bot_instance.send_chat_action(message.chat.id, "upload_photo")
        except Exception:
            pass
        cnt_lbl = f" ({to_fa_digits(want)} تصویر)" if want > 1 else ""
        status = _safe_reply_to(bot_instance, message, f"🔍 در حال جستجوی تصویر برای «{clean_q[:60]}»{cnt_lbl}")

        images = fetch_web_images(clean_q, count=want)
        if not images:
            err = f"❌ تصویر مناسبی برای «{clean_q[:60]}» در وب پیدا نشد. با عبارت دیگری امتحان کنید."
            if status:
                try:
                    bot_instance.edit_message_text(err, chat_id=message.chat.id, message_id=status.message_id)
                except Exception:
                    _safe_reply_to(bot_instance, message, err)
            else:
                _safe_reply_to(bot_instance, message, err)
            return True

        if status:
            try:
                bot_instance.delete_message(message.chat.id, status.message_id)
            except Exception:
                pass

        cap = f"🖼 {clean_q[:120]}" + (f" ({to_fa_digits(len(images))} تصویر)" if len(images) > 1 else "")
        if len(images) == 1:
            sent = bot_instance.send_photo(
                chat_id=message.chat.id,
                photo=images[0]["bytes"],
                caption=cap,
                reply_to_message_id=message.message_id,
            )
            if sent is not None:
                try:
                    repo.mark_bot_media_message(message.chat.id, sent.message_id, kind="image_search")
                except Exception:
                    pass
        else:
            media_group = []
            for idx, img in enumerate(images[:10]):
                kw = {"caption": cap} if idx == 0 else {}
                media_group.append(types.InputMediaPhoto(img["bytes"], **kw))
            sent_msgs = bot_instance.send_media_group(
                chat_id=message.chat.id,
                media=media_group,
                reply_to_message_id=message.message_id,
            )
            for sm in (sent_msgs or []):
                try:
                    repo.mark_bot_media_message(message.chat.id, sm.message_id, kind="image_search")
                except Exception:
                    pass
        METRICS["handled"] += 1
        return True
    except Exception:
        log.error("WEB IMAGE SEARCH HANDLER ERROR", exc_info=True)
        if status:
            try:
                bot_instance.edit_message_text(
                    "❌ خطایی در دریافت یا ارسال تصویر از وب رخ داد.",
                    chat_id=message.chat.id,
                    message_id=status.message_id,
                )
            except Exception:
                pass
        else:
            _safe_reply_to(bot_instance, message, "❌ خطایی در جستجوی تصویر رخ داد.")
        return True

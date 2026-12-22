import asyncio
import contextlib
import html
import http.cookiejar
import json
import logging
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from urllib.parse import quote, urlparse

import yt_dlp

from config import (
    INSTAGRAM_COOKIES_FILE,
    INSTAGRAM_DL_DIR,
    SESSION_TTL_SECONDS,
    TELEGRAM_UPLOAD_MAX_BYTES,
    TG_API_HASH,
    TG_API_ID,
    TG_SESSION_DIR,
    TG_SESSION_NAME,
    YOUTUBE_COOKIES_FILE,
    YOUTUBE_DL_DIR,
    YOUTUBE_MAX_HEIGHT,
)
from infra import HTTP
from sessions import TTLSessionStore, _register_late_session_store

log = logging.getLogger("L-bot")


def inspect_cookies_file(path: str, required_names: tuple[str, ...] = ()) -> dict:
    """Return non-secret metadata about a Netscape cookies.txt file.
    Never reads or returns cookie values — only counts, expiry state, and key names."""
    info = {
        "exists": False,
        "total": 0,
        "active": 0,
        "expired": 0,
        "missing_required": list(required_names),
    }
    if not path or not os.path.isfile(path):
        return info
    info["exists"] = True
    now = int(time.time())
    present_names: set[str] = set()
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                s = raw.strip()
                if not s or s.startswith("#"):
                    continue
                parts = raw.rstrip("\r\n").split("\t")
                if len(parts) < 7:
                    continue
                info["total"] += 1
                exp_s = parts[4].strip()
                exp = int(exp_s) if exp_s.isdigit() else 0
                name = parts[5].strip()
                if exp == 0 or exp >= now:
                    info["active"] += 1
                    present_names.add(name)
                else:
                    info["expired"] += 1
    except OSError:
        return info
    info["missing_required"] = [k for k in required_names if k not in present_names]
    return info


@contextlib.contextmanager
def _temp_cookie_copy(cookie_path: str | None):
    """Yield an isolated per-call copy of `cookie_path` so yt-dlp's exit-time
    cookiejar.save() never mutates, truncates, or races on the bundled file."""
    if not cookie_path or not os.path.isfile(cookie_path):
        yield None
        return
    with tempfile.TemporaryDirectory(prefix="lbot_ck_") as td:
        tmp_path = os.path.join(td, "cookies.txt")
        shutil.copyfile(cookie_path, tmp_path)
        yield tmp_path


class _YtDlpWarningTracker:
    """Lightweight yt-dlp logger that keeps routine output quiet while surfacing
    actionable warnings (rotated/invalid cookies, missing JS runtime)."""

    def __init__(self):
        self.cookies_invalid = False
        self.warnings: list[str] = []

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        text = str(msg or "").strip()
        if not text:
            return
        low = text.lower()
        if (
            "cookies are no longer valid" in low
            or "rotated in the browser" in low
            or "cookies have expired" in low
        ):
            self.cookies_invalid = True
            self.warnings.append(text)
            log.warning("yt-dlp: %s", text[:300])
        elif "no supported javascript runtime" in low:
            self.warnings.append(text)
            log.warning("yt-dlp: %s", text[:300])

    def error(self, msg):
        text = str(msg or "").strip()
        if not text:
            return
        low = text.lower()
        if "cookies are no longer valid" in low or "rotated in the browser" in low:
            self.cookies_invalid = True
        self.warnings.append(text)


# =========================
# Instagram Downloader (yt-dlp based) — auto-detects post/reel/IGTV/carousel,
# story/highlight, AND share-shortlink (/s/...) links pasted anywhere in a
# message, and re-uploads the media + caption directly into the chat.
# Stories/highlights always require a logged-in session (Instagram platform
# rule, not a limitation of this code) — see INSTAGRAM_COOKIES_FILE.
# =========================
INSTAGRAM_URL_RE = re.compile(
    r"https?://(?:www\.)?instagram\.com/(?:"
    r"(?:[^/?#\s]+/)?(?:p|tv|reels?)/[^/?#\s]+"   # posts / reels / IGTV, optional /username/ prefix
    r"|stories/[^/?#\s]+(?:/\d+)?"                # stories AND highlights (/stories/highlights/<id>/)
    r"|s/[^/?#\s]+"                                # share shortlinks (e.g. "Copy Link" on a highlight)
    r")\S*",
    re.IGNORECASE,
)

def extract_instagram_urls(text):
    if not text:
        return []
    return INSTAGRAM_URL_RE.findall(text)

def _pick_media_url(entry):
    """Best-effort extraction of a direct, fetchable media URL from a
    yt-dlp info entry — handling video entries (formats list) and photo
    entries (flat url/thumbnail) the same way, by resolving to a URL and
    fetching it ourselves with `requests` instead of letting yt-dlp's own
    downloader touch it. Returns (url, is_video) or (None, False).

    Format selection detail (this is what was causing silent video sends):
    verified in yt-dlp's InstagramIE._extract_product_media source — every
    Instagram video's `formats` list starts with its `video_versions`
    entries, which are already pre-muxed (single file, video+audio
    together). But if the post also has a `video_dash_manifest`, yt-dlp
    EXTENDS that same list with DASH-parsed formats, which — like YouTube —
    are split into separate video-only and audio-only streams meant to be
    merged with ffmpeg. Blindly taking formats[-1] ("last = best") can
    silently land on one of those video-only DASH streams once a post has
    a DASH manifest, which plays back with no sound. We don't want to
    depend on ffmpeg being available on the host, so we explicitly prefer a
    pre-muxed, non-DASH format (identifiable by yt-dlp tagging DASH-parsed
    formats' format_id with the "dash" mpd_id) and only fall back to DASH
    formats if literally nothing else is available."""
    formats = entry.get("formats") or []
    if formats:
        def has_declared_audio(f):
            # acodec is None ("unspecified") for Instagram's pre-muxed
            # video_versions formats — that does NOT mean no audio, it
            # means yt-dlp didn't get an explicit per-format signal (the
            # post-level has_audio flag only gets attached when it's
            # explicitly False). Only the literal string "none" (set by
            # yt-dlp's DASH/MPD parser for a genuine video-only stream)
            # means "confirmed no audio".
            return f.get("acodec") != "none"

        def is_dash(f):
            return str(f.get("format_id") or "").lower().startswith("dash")

        premuxed_with_audio = [f for f in formats if not is_dash(f) and has_declared_audio(f)]
        candidates = premuxed_with_audio or [f for f in formats if has_declared_audio(f)] or formats

        best = max(candidates, key=lambda f: ((f.get("height") or 0), (f.get("width") or 0), (f.get("tbr") or 0)))
        if best.get("url"):
            return best["url"], True
    if entry.get("url"):
        is_video = (entry.get("vcodec") or "none") not in (None, "none") or bool(formats)
        return entry["url"], is_video
    if entry.get("thumbnail"):
        return entry["thumbnail"], False
    return None, False

_INSTAGRAM_FETCH_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Referer": "https://www.instagram.com/",
    "Accept-Language": "en-US,en;q=0.9",
}

_OG_VIDEO_RE = re.compile(r'property=["\']og:video(?::secure_url)?["\']\s+content=["\']([^"\']+)["\']', re.IGNORECASE)

_OG_IMAGE_RE = re.compile(r'property=["\']og:image["\']\s+content=["\']([^"\']+)["\']', re.IGNORECASE)

_OG_DESC_RE = re.compile(r'property=["\']og:description["\']\s+content=["\']([^"\']+)["\']', re.IGNORECASE)

_instagram_cookiejar_cache = {"loaded": False, "jar": None}

def _get_instagram_cookiejar():
    """Lazily load INSTAGRAM_COOKIES_FILE (Netscape format) into a stdlib
    CookieJar, cached after the first successful/failed attempt. Used for
    the raw OG-tag fallback fetch below — previously that fetch went out
    completely anonymous even when a logged-in cookies file was configured
    for yt-dlp, which is a likely reason it was finding nothing (Instagram
    login-walls most anonymous page loads)."""
    if not _instagram_cookiejar_cache["loaded"]:
        _instagram_cookiejar_cache["loaded"] = True
        if INSTAGRAM_COOKIES_FILE and os.path.isfile(INSTAGRAM_COOKIES_FILE):
            try:
                jar = http.cookiejar.MozillaCookieJar(INSTAGRAM_COOKIES_FILE)
                jar.load(ignore_discard=True, ignore_expires=True)
                _instagram_cookiejar_cache["jar"] = jar
                log.info("OG-tag fallback: loaded %d Instagram cookies from %s", len(list(jar)), INSTAGRAM_COOKIES_FILE)
            except Exception:
                log.warning("OG-tag fallback: failed to load Instagram cookies file", exc_info=True)
    return _instagram_cookiejar_cache["jar"]

def _fetch_instagram_via_og_tags(url):
    """Last-resort fallback for whenever yt-dlp's structured extraction
    fails or doesn't apply.

    HONESTY NOTE: this isn't covering a bug in our code — it's yt-dlp's
    Instagram extractor being video-first BY DESIGN. Verified directly in
    its source (including the latest nightly build, checked the same day
    this was written): a single (non-carousel) photo post always has an
    empty `formats` list — video and photo data live in completely
    different fields internally (`video_versions` vs `image_versions2`) —
    and InstagramIE._real_extract deliberately raises "There is no video in
    this post" whenever a non-playlist entry has no formats. Two upstream
    issues about exactly this (yt-dlp#7569, yt-dlp#12439) were closed by
    the maintainers as intended behavior, not bugs. So this will not get
    fixed by updating yt-dlp — a different approach is needed for photos.

    This fetches the public post page ourselves (WITH the same logged-in
    cookies used for yt-dlp, if configured) and reads the Open Graph
    video/image + description meta tags, which Instagram server-renders
    for link-preview crawlers (Facebook/Twitter cards) independent of
    yt-dlp entirely. Also the best bet for share-shortlinks
    (instagram.com/s/...) since no yt-dlp extractor claims that URL shape
    at all. Public content only — Instagram won't render these tags on a
    login-walled page.
    """
    try:
        r = HTTP.get(
            url, headers=_INSTAGRAM_FETCH_HEADERS, cookies=_get_instagram_cookiejar(),
            timeout=20, allow_redirects=True,
        )
        if r.status_code != 200:
            log.info("OG-tag fallback: non-200 (%d) for %s (final url after redirects: %s)", r.status_code, url, r.url)
            return None

        page = r.text
        desc_match = _OG_DESC_RE.search(page)
        caption = html.unescape(desc_match.group(1)) if desc_match else ""

        video_match = _OG_VIDEO_RE.search(page)
        if video_match:
            return {"media_url": html.unescape(video_match.group(1)), "is_video": True, "caption": caption}

        image_match = _OG_IMAGE_RE.search(page)
        if image_match:
            return {"media_url": html.unescape(image_match.group(1)), "is_video": False, "caption": caption}

        title_match = re.search(r"<title[^>]*>([^<]*)</title>", page, re.IGNORECASE)
        log.info(
            "OG-tag fallback: page loaded (200, final url=%s, %d bytes) but no og:video/og:image found — "
            "page <title>: %r. Likely a login-wall or bot-challenge page rather than the real post.",
            r.url, len(page), (title_match.group(1).strip() if title_match else None),
        )
        return None
    except Exception:
        log.warning("OG-tag fallback failed for %s", url, exc_info=True)
        return None

def _save_remote_media(media_url, is_video, dest_path):
    """Fetch `media_url` and save it to `dest_path`. Returns True/False."""
    try:
        r = HTTP.get(media_url, headers=_INSTAGRAM_FETCH_HEADERS, timeout=30, stream=True)
        if r.status_code != 200:
            return False
        with open(dest_path, "wb") as fh:
            for chunk in r.iter_content(chunk_size=256 * 1024):
                if chunk:
                    fh.write(chunk)
        return True
    except Exception:
        log.warning("Instagram media fetch failed for %s", media_url, exc_info=True)
        return False

_IG_SHORTCODE_RE = re.compile(
    r"instagram\.com/(?:[^/?#\s]+/)?(?:p|tv|reels?)/([A-Za-z0-9_-]+)",
    re.IGNORECASE,
)


def _extract_instagram_shortcode(url: str) -> str | None:
    m = _IG_SHORTCODE_RE.search(str(url or ""))
    return m.group(1) if m else None


def _walk_json_for_sidecar(obj, items_out: list[tuple[str, bool]], caption_out: list[str]):
    """Recursively inspect decoded Instagram embed/GraphQL JSON to extract ALL
    carousel slides (`edge_sidecar_to_children` / `carousel_media`) preserving order."""
    if isinstance(obj, dict):
        # Caption
        if not caption_out:
            edges = (obj.get("edge_media_to_caption") or {}).get("edges")
            if isinstance(edges, list) and edges:
                txt = ((edges[0] or {}).get("node") or {}).get("text")
                if isinstance(txt, str) and txt.strip():
                    caption_out.append(txt.strip())
            cap_obj = obj.get("caption")
            if isinstance(cap_obj, dict) and isinstance(cap_obj.get("text"), str) and cap_obj["text"].strip():
                caption_out.append(cap_obj["text"].strip())

        # GraphQL sidecar carousel: edge_sidecar_to_children.edges[].node
        sidecar = obj.get("edge_sidecar_to_children")
        if isinstance(sidecar, dict) and isinstance(sidecar.get("edges"), list) and sidecar["edges"]:
            for edge in sidecar["edges"]:
                node = (edge or {}).get("node") if isinstance(edge, dict) else None
                if not isinstance(node, dict):
                    continue
                if node.get("is_video") and node.get("video_url"):
                    items_out.append((str(node["video_url"]), True))
                elif node.get("display_url"):
                    items_out.append((str(node["display_url"]), False))
            if items_out:
                return

        # Private/v1 API style carousel_media[]
        cmedia = obj.get("carousel_media")
        if isinstance(cmedia, list) and cmedia:
            for item in cmedia:
                if not isinstance(item, dict):
                    continue
                vvs = item.get("video_versions")
                if isinstance(vvs, list) and vvs and vvs[0].get("url"):
                    items_out.append((str(vvs[0]["url"]), True))
                    continue
                ivs = (item.get("image_versions2") or {}).get("candidates")
                if isinstance(ivs, list) and ivs and ivs[0].get("url"):
                    items_out.append((str(ivs[0]["url"]), False))
            if items_out:
                return

        for v in obj.values():
            if items_out:
                return
            _walk_json_for_sidecar(v, items_out, caption_out)
    elif isinstance(obj, list):
        for el in obj:
            if items_out:
                return
            _walk_json_for_sidecar(el, items_out, caption_out)


def _fetch_instagram_carousel_slides(url: str) -> dict | None:
    """Extract multi-slide Instagram carousel (photos + videos) + caption via
    Instagram's public `/embed/captioned/` endpoint. Solves yt-dlp's by-design
    omission of photo slides in Instagram posts & mixed carousels."""
    shortcode = _extract_instagram_shortcode(url)
    if not shortcode:
        return None
    embed_url = f"https://www.instagram.com/p/{shortcode}/embed/captioned/"
    try:
        r = HTTP.get(
            embed_url,
            headers=_INSTAGRAM_FETCH_HEADERS,
            cookies=_get_instagram_cookiejar(),
            timeout=20,
            allow_redirects=True,
        )
        if r.status_code != 200 or not r.text:
            return None
        page = r.text
        items: list[tuple[str, bool]] = []
        captions: list[str] = []

        # Pattern 1: escaped JSON inside `"gql_data":"{...}"` or `window.__additionalDataLoaded`
        gql_m = re.search(r'"gql_data"\s*:\s*"((?:\\.|[^"\\])+)"', page)
        if gql_m:
            try:
                unescaped = json.loads('"' + gql_m.group(1) + '"')
                parsed = json.loads(unescaped)
                _walk_json_for_sidecar(parsed, items, captions)
            except Exception:
                pass

        # Pattern 2: inline JSON containing edge_sidecar_to_children
        if not items and "edge_sidecar_to_children" in page:
            for m in re.finditer(r'"edge_sidecar_to_children"\s*:\s*\{"edges"\s*:\s*\[', page):
                idx = m.start()
                brace_start = page.rfind("{", max(0, idx - 500), idx + 1)
                if brace_start < 0:
                    continue
                snippet = page[brace_start : brace_start + 120000]
                # Direct regex extraction of slide display_url / video_url pairs in order
                for node_m in re.finditer(
                    r'"is_video"\s*:\s*(true|false).*?"display_url"\s*:\s*"([^"]+)"(?:.*?"video_url"\s*:\s*"([^"]+)")?',
                    snippet,
                    re.DOTALL,
                ):
                    is_v = node_m.group(1) == "true"
                    d_url = node_m.group(2).replace("\\u0026", "&").replace("\\/", "/")
                    v_url = (node_m.group(3) or "").replace("\\u0026", "&").replace("\\/", "/")
                    if is_v and v_url:
                        items.append((v_url, True))
                    elif d_url:
                        items.append((d_url, False))
                    if len(items) >= 10:
                        break
                if items:
                    break

        # Pattern 3: single EmbeddedMediaImage fallback on embed page
        if not items:
            img_m = re.search(r'class="EmbeddedMediaImage"[^>]+src="([^"]+)"', page)
            if img_m:
                items.append((html.unescape(img_m.group(1)), False))

        # Caption fallback from embed DOM
        if not captions:
            cap_m = re.search(r'<div class="Caption"[^>]*>(.*?)</div>', page, re.DOTALL | re.IGNORECASE)
            if cap_m:
                cap_txt = re.sub(r"<[^>]+>", " ", cap_m.group(1))
                cap_txt = re.sub(r"\s+", " ", html.unescape(cap_txt)).strip()
                if cap_txt:
                    captions.append(cap_txt[:1000])

        # Deduplicate preserving order (cap at 10 for Telegram media group)
        deduped: list[tuple[str, bool]] = []
        seen_urls = set()
        for murl, is_v in items:
            if murl and murl not in seen_urls:
                seen_urls.add(murl)
                deduped.append((murl, is_v))
                if len(deduped) >= 10:
                    break
        if not deduped:
            return None
        return {"items": deduped, "caption": captions[0] if captions else ""}
    except Exception:
        log.debug("Instagram carousel embed scrape failed for %s", url, exc_info=True)
        return None


def download_instagram_post(url):
    """Download an Instagram post/reel/IGTV/carousel/story/highlight/share-
    link. Returns {"files": [{"path", "is_video"}, ...], "caption": str,
    "outdir": str} on success, or None on any failure.

    Strategy:
    1. Try `yt-dlp` first (best resolution for videos, reels, and video carousels).
    2. For `/p/` posts where `yt-dlp` failed OR returned <2 items (since `yt-dlp`
       skips photo slides in carousels by design!), run `_fetch_instagram_carousel_slides`
       to retrieve ALL photo+video slides (up to 10) in exact order.
    3. Final fallback: `_fetch_instagram_via_og_tags` (covers share shortlinks `/s/...`).
    """
    request_dir = os.path.join(INSTAGRAM_DL_DIR, uuid.uuid4().hex[:12])
    os.makedirs(request_dir, exist_ok=True)

    files = []
    caption = ""

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": False,  # carousels/highlights come back as multi-entry "playlists"
        "socket_timeout": 30,
        "retries": 2,
    }
    ig_ck_src = INSTAGRAM_COOKIES_FILE if (INSTAGRAM_COOKIES_FILE and os.path.isfile(INSTAGRAM_COOKIES_FILE)) else None

    try:
        with _temp_cookie_copy(ig_ck_src) as tmp_ig_ck:
            if tmp_ig_ck:
                ydl_opts["cookiefile"] = tmp_ig_ck
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
        if info is None:
            raise ValueError("yt-dlp returned no info")

        raw_entries = info.get("entries") if info.get("_type") == "playlist" else [info]
        entries = [e for e in (list(raw_entries) if raw_entries is not None else []) if e]
        caption = (info.get("description") or info.get("title") or "").strip()

        for idx, entry in enumerate(entries[:10]):
            media_url, is_video = _pick_media_url(entry)
            if not media_url:
                continue
            dest = os.path.join(request_dir, f"{idx}.{'mp4' if is_video else 'jpg'}")
            if _save_remote_media(media_url, is_video, dest):
                files.append({"path": dest, "is_video": is_video})
    except Exception as e:
        log.info("yt-dlp extraction failed for %s (%s) — trying carousel/OG fallback", url, str(e)[:200])

    # Multi-slide carousel fix: if yt-dlp returned 0 items OR only 1 item on a `/p/` post
    # (mixed photo+video carousels where yt-dlp skips photo slides), check embed sidecar!
    if (not files or (len(files) == 1 and "/p/" in url.lower())) and _extract_instagram_shortcode(url):
        carousel = _fetch_instagram_carousel_slides(url)
        if carousel and carousel.get("items") and len(carousel["items"]) > len(files):
            c_files = []
            for idx, (murl, is_v) in enumerate(carousel["items"][:10]):
                dest = os.path.join(request_dir, f"slide_{idx}.{'mp4' if is_v else 'jpg'}")
                if _save_remote_media(murl, is_v, dest):
                    c_files.append({"path": dest, "is_video": is_v})
            if len(c_files) > len(files):
                files = c_files
                if carousel.get("caption") and not caption:
                    caption = carousel["caption"]

    if not files:
        fallback = _fetch_instagram_via_og_tags(url)
        if fallback and fallback.get("media_url"):
            dest = os.path.join(request_dir, f"0.{'mp4' if fallback['is_video'] else 'jpg'}")
            if _save_remote_media(fallback["media_url"], fallback["is_video"], dest):
                files.append({"path": dest, "is_video": fallback["is_video"]})
                if not caption:
                    caption = fallback.get("caption", "")

    if not files:
        shutil.rmtree(request_dir, ignore_errors=True)
        return None

    return {"files": files, "caption": caption, "outdir": request_dir}

def _is_standalone_media_link(text, url_re):
    """True only when `text` contains matching URL(s) and NO extra question or
    commentary text — so `https://youtu.be/... این ویدیو چیه؟` falls through
    to the AI URL-inspection pipeline instead of triggering the downloader."""
    if not text or not url_re.search(text):
        return False
    remainder = url_re.sub("", text).strip()
    return remainder == ""


def _is_instagram_link_message(message):
    return _is_standalone_media_link(getattr(message, "text", None), INSTAGRAM_URL_RE)

# =========================
# Large-file delivery via a dedicated userbot (Pyrogram/MTProto)
# =========================
# Bypasses the Bot API's 50MB upload cap by sending through a REAL Telegram
# account instead of the bot token — up to 2GB (4GB with Premium). This is
# deliberately NOT wired through the main bot's file_id: file_ids are only
# valid for the bot that issued them, so a file uploaded by the userbot
# account cannot be handed to `bot.send_video(file_id=...)` — it has to
# send the file into the chat directly. That means the userbot account
# must actually be a MEMBER of any group where this is needed.
#
# Bridges sync (telebot/threading) and async (Pyrogram) code: a dedicated
# thread owns its own asyncio event loop and the Pyrogram client for the
# whole process lifetime; sync code calls into it via
# asyncio.run_coroutine_threadsafe(...).result(timeout=...), which safely
# blocks the calling (telebot worker) thread until the async send finishes.
_userbot_loop = None

_userbot_client = None

_userbot_ready = threading.Event()

def _userbot_thread_main():
    """Runs for the whole process lifetime in its own daemon thread. Does
    nothing (feature stays disabled, rest of the bot unaffected) unless
    TG_API_ID/TG_API_HASH are set AND a valid .session file already exists
    — first-time interactive phone/SMS-code login can't happen on a
    non-interactive server process, so that must be done locally first."""
    global _userbot_loop, _userbot_client

    if not (TG_API_ID and TG_API_HASH):
        log.info("Userbot large-file delivery disabled (TG_API_ID/TG_API_HASH not set).")
        return

    session_path = os.path.join(TG_SESSION_DIR, f"{TG_SESSION_NAME}.session")
    if not os.path.isfile(session_path):
        log.warning(
            "Userbot large-file delivery disabled: no session file at %s. "
            "Authenticate locally first and upload the .session file (see setup notes).",
            session_path,
        )
        return

    try:
        from pyrogram import Client
    except ImportError:
        log.warning("Userbot large-file delivery disabled: pyrogram not installed.")
        return

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    client = Client(TG_SESSION_NAME, api_id=TG_API_ID, api_hash=TG_API_HASH, workdir=TG_SESSION_DIR)

    async def _startup():
        await client.start()
        me = await client.get_me()
        log.info("Userbot connected as @%s (id=%s) — large-file delivery enabled.", me.username, me.id)

    try:
        loop.run_until_complete(_startup())
    except Exception:
        log.error("Userbot failed to start — large-file delivery disabled.", exc_info=True)
        return

    _userbot_loop = loop
    _userbot_client = client
    _userbot_ready.set()
    loop.run_forever()

def userbot_available():
    return _userbot_ready.is_set() and _userbot_loop is not None and _userbot_client is not None

def send_large_file_via_userbot(chat_id, file_path, caption=None, is_video=True, reply_to_message_id=None, timeout=180):
    """Send a local file into `chat_id` directly as the userbot account —
    NOT via the main bot. Returns the sent message's id on success, or None
    on any failure (userbot not configured/started, not a member of that
    chat, network error, timeout, etc.) — this never raises, so callers can
    treat None as "delivery unavailable" and fall back to the normal
    size-limit message."""
    if not userbot_available():
        return None
    try:
        async def _send():
            kwargs = {"caption": caption}
            if reply_to_message_id:
                kwargs["reply_to_message_id"] = reply_to_message_id
            if is_video:
                return await _userbot_client.send_video(chat_id, file_path, supports_streaming=True, **kwargs)
            return await _userbot_client.send_audio(chat_id, file_path, **kwargs)

        future = asyncio.run_coroutine_threadsafe(_send(), _userbot_loop)
        sent = future.result(timeout=timeout)
        return sent.id if sent else None
    except Exception:
        log.warning("Userbot large-file send failed for chat %s", chat_id, exc_info=True)
        return None


def delete_message_via_userbot(chat_ref, message_id, timeout=20):
    """Delete a message via the optional Pyrogram userbot account — works even
    in groups where the Bot API bot is not a member, provided the userbot
    account itself has access (message author or group admin).
    Returns (True, "") on success or (False, error_str) on failure. Never raises."""
    if not userbot_available():
        return False, "userbot_unavailable"
    try:
        async def _delete():
            return await _userbot_client.delete_messages(chat_ref, int(message_id))

        future = asyncio.run_coroutine_threadsafe(_delete(), _userbot_loop)
        deleted = future.result(timeout=timeout)
        if deleted:
            return True, ""
        return False, "not_deleted"
    except Exception as e:
        log.warning("Userbot delete_messages failed for %s/%s: %s", chat_ref, message_id, e)
        return False, str(e)[:180]

# =========================
# YouTube Downloader (yt-dlp based) — auto-detects links, lets the person
# pick a quality via inline buttons, then downloads+sends that exact format.
# =========================
# No ffmpeg on this host (confirmed — no sudo access to install it), so
# only PROGRESSIVE formats are offered: video+audio already muxed into one
# file by YouTube itself, no merge step needed. This caps out at whatever
# progressive quality YouTube still serves for a given video — historically
# up to 720p for many videos, but YouTube has been reducing progressive
# availability over time, so some videos may only offer 360p. We show
# exactly what's actually available, never a fake/upscaled option.
#
# The "audio only" option sends the raw best audio stream as-is (typically
# .m4a or .webm/opus) — NOT converted to literal .mp3, since that
# conversion needs ffmpeg too. It's a normal playable audio file either
# way; Telegram's audio player handles both fine.
YOUTUBE_URL_RE = re.compile(
    r"https?://(?:(?:www|m|music)\.)?youtube\.com/(?:watch\?v=|shorts/|embed/|live/|clip/)[\w-]+\S*"
    r"|https?://(?:www\.)?youtube-nocookie\.com/embed/[\w-]+\S*"
    r"|https?://youtu\.be/[\w-]+\S*",
    re.IGNORECASE,
)

_youtube_quality_sessions = TTLSessionStore(SESSION_TTL_SECONDS)  # token -> {url, title, options, user_id}


def clear_user_yt_sessions(user_id):
    """Drop YT picker sessions belonging to this user (Stage 2C reset).
    Never raises."""
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return
    _youtube_quality_sessions.discard_where(
        value_pred=lambda v: isinstance(v, dict) and v.get("user_id") == uid)

_ffmpeg_path_cache = {"checked": False, "path": None}

def _ffmpeg_location():
    """Locate an ffmpeg binary. Prefers a real system-installed ffmpeg on
    PATH (e.g. apt-installed in the Railway/Docker image, where root access
    makes that possible) — that's a properly linked, battle-tested build.
    Falls back to the portable binary from `pip install imageio-ffmpeg`
    (no root needed) for hosts without one, e.g. the old no-root Alwaysdata
    setup. That portable binary is a reasonable fallback but has shown
    real "Postprocessing: Conversion failed!" errors merging YouTube's
    separate video/audio streams in at least one container environment, so
    it's deliberately not the first choice anymore. Cached after first
    check since it does a bit of I/O. Returns a path, or None if neither is
    available — callers must fall back to progressive-only formats in that
    case, never assume it exists."""
    if not _ffmpeg_path_cache["checked"]:
        _ffmpeg_path_cache["checked"] = True

        system_ffmpeg = shutil.which("ffmpeg")
        if system_ffmpeg:
            _ffmpeg_path_cache["path"] = system_ffmpeg
            log.info("YouTube downloader: using system ffmpeg (%s) — HD/merged qualities enabled.", system_ffmpeg)
        else:
            try:
                import imageio_ffmpeg
                _ffmpeg_path_cache["path"] = imageio_ffmpeg.get_ffmpeg_exe()
                log.info(
                    "YouTube downloader: no system ffmpeg found — using portable imageio-ffmpeg (%s) — "
                    "HD/merged qualities enabled, but see chat notes on this fallback's known issues.",
                    _ffmpeg_path_cache["path"],
                )
            except Exception:
                log.info("YouTube downloader: no ffmpeg available at all — progressive-only qualities.")
    return _ffmpeg_path_cache["path"]

def extract_youtube_urls(text):
    if not text:
        return []
    return YOUTUBE_URL_RE.findall(text)

def _is_youtube_link_message(message):
    return _is_standalone_media_link(getattr(message, "text", None), YOUTUBE_URL_RE)

# Remembers which extraction mode (with/without cookies) and player client
# last succeeded, so a request that hits YouTube's anti-bot gate doesn't pay
# the failing attempts' latency on every single link. The android player
# client doesn't face the web client's JS-challenge/sign-in gate, so once it
# proves working it becomes the first attempt until the web path recovers.
_yt_last_good_mode = {"use_cookies": None, "player_client": "default"}

def _youtube_gate_error(exc):
    """True if `exc` looks like a YouTube anti-bot, JS-challenge (e.g., host
    without `deno` such as FadeHost), stale-cookie, or client-specific format
    restriction — cases where retrying with mobile/TV player clients succeeds."""
    msg = str(exc).lower()
    if "video unavailable" in msg or "private video" in msg or "removed by the uploader" in msg:
        return False
    return any(
        s in msg
        for s in (
            "needs to be reloaded",
            "sign in",
            "not a bot",
            "confirm you're not",
            "cookies",
            "consent",
            "n challenge",
            "js challenge",
            "deno",
            "player response",
            "requested format is not available",
            "no video formats",
            "po token",
            "http error 403",
            "403: forbidden",
            "failed to extract",
        )
    )

def _youtube_base_ydl_opts(use_cookies=True, player_client="default"):
    """Base yt-dlp options shared by every YouTube extraction/download call.
    Cookies are attached only when requested AND the file actually exists —
    a stale/flagged cookie jar served from a datacenter IP actively triggers
    YouTube's reload/bot gate, so callers fall back to anonymous requests
    when the cookie'd attempt failed that way (see _youtube_gate_error).
    player_client selects the YouTube player API client: "default" is the
    web client; "android"/"visionos"/"android_vr" bypass the web client's
    JS-challenge/sign-in gate."""
    opts = {
        "quiet": True, "no_warnings": True, "noprogress": True,
        "socket_timeout": 30, "retries": 2,
        "source_address": "0.0.0.0",  # Force IPv4 — datacenter IPv6 /64 ranges are heavily YouTube-gated
        "js_runtimes": {"deno": {}},  # EJS challenge solving — required since yt-dlp 2026.x
    }
    yt_proxy = (os.getenv("YOUTUBE_PROXY") or "").strip()
    if yt_proxy:
        opts["proxy"] = yt_proxy
    if use_cookies and YOUTUBE_COOKIES_FILE and os.path.isfile(YOUTUBE_COOKIES_FILE):
        opts["cookiefile"] = YOUTUBE_COOKIES_FILE
    if player_client != "default":
        opts["extractor_args"] = {"youtube": {"player_client": [player_client]}}
    return opts


@contextlib.contextmanager
def _youtube_ydl(use_cookies=True, player_client="default", extra_opts=None):
    """Open a yt_dlp.YoutubeDL with an isolated temp copy of YOUTUBE_COOKIES_FILE
    (so yt-dlp never overwrites the bundled cookie file on exit) and a warning
    tracker that detects rotated/invalidated Google cookies."""
    opts = _youtube_base_ydl_opts(use_cookies=use_cookies, player_client=player_client)
    if extra_opts:
        opts.update(extra_opts)
    tracker = _YtDlpWarningTracker()
    opts["no_warnings"] = False
    opts["logger"] = tracker
    ck_src = opts.get("cookiefile")
    with _temp_cookie_copy(ck_src) as tmp_ck:
        if tmp_ck:
            opts["cookiefile"] = tmp_ck
        with yt_dlp.YoutubeDL(opts) as ydl:
            yield ydl, tracker


_YT_VIDEO_ID_RE = re.compile(
    r"(?:youtu\.be/|youtube(?:-nocookie)?\.com/(?:watch\?(?:[^#\s]*&)?v=|shorts/|embed/|live/))([A-Za-z0-9_-]{11})",
    re.IGNORECASE,
)
_invidious_cache = {"instances": [], "expires": 0.0}


def _extract_youtube_video_id(url: str) -> str | None:
    m = _YT_VIDEO_ID_RE.search(str(url or ""))
    return m.group(1) if m else None


def _get_invidious_instances() -> list[str]:
    """Return cached healthy HTTPS API-enabled Invidious instance base URLs."""
    now = time.time()
    if _invidious_cache["instances"] and _invidious_cache["expires"] > now:
        return list(_invidious_cache["instances"])
    found: list[str] = []
    custom = (os.getenv("INVIDIOUS_INSTANCE") or "").strip().rstrip("/")
    if custom:
        found.append(custom)
    try:
        r = HTTP.get(
            "https://api.invidious.io/instances.json?sort_by=api,health",
            headers={"User-Agent": "L-Bot/1.0"},
            timeout=6,
        )
        if r.status_code == 200:
            rows = r.json()
            if isinstance(rows, list):
                for row in rows:
                    if not isinstance(row, list) or len(row) < 2 or not isinstance(row[1], dict):
                        continue
                    meta = row[1]
                    if meta.get("type") == "https" and meta.get("api") and meta.get("uri"):
                        uri = str(meta["uri"]).rstrip("/")
                        if uri not in found:
                            found.append(uri)
                    if len(found) >= 8:
                        break
    except Exception:
        log.debug("Invidious instance discovery failed", exc_info=True)
    if found:
        _invidious_cache["instances"] = found
        _invidious_cache["expires"] = now + 600.0
    return found


def _fetch_invidious_video_info(video_id: str) -> dict | None:
    """Fallback metadata + direct stream extractor via public Invidious API when
    every direct yt-dlp client is blocked by YouTube's datacenter IP bot wall."""
    if not video_id:
        return None
    instances = _get_invidious_instances()[:5]
    if not instances:
        log.warning("YouTube Invidious fallback skipped for %s: no public instances returned", video_id)
        return None
    for base in instances:
        try:
            r = HTTP.get(
                f"{base}/api/v1/videos/{video_id}",
                headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
                timeout=8,
            )
            if r.status_code != 200:
                log.warning("YouTube Invidious fallback HTTP %s for %s on %s", r.status_code, video_id, base)
                continue
            data = r.json()
            if not isinstance(data, dict) or data.get("error"):
                log.warning(
                    "YouTube Invidious fallback error for %s on %s: %s",
                    video_id, base, str(data.get("error") if isinstance(data, dict) else "invalid json")[:160],
                )
                continue
            formats = []
            for fs in (data.get("formatStreams") or []):
                if not isinstance(fs, dict) or not fs.get("url"):
                    continue
                q_m = re.search(r"(\d+)p", str(fs.get("qualityLabel") or fs.get("resolution") or ""))
                h = int(q_m.group(1)) if q_m else 0
                if h <= 0:
                    continue
                formats.append({
                    "url": str(fs["url"]),
                    "vcodec": "avc1",
                    "acodec": "mp4a",
                    "height": h,
                    "tbr": int(fs.get("bitrate") or h * 2),
                    "filesize": int(fs.get("clen") or 0) or None,
                })
            for af in (data.get("adaptiveFormats") or []):
                if not isinstance(af, dict) or not af.get("url"):
                    continue
                mime = str(af.get("type") or "").lower()
                clen = int(af.get("clen") or 0) or None
                if mime.startswith("audio/"):
                    abr = int(af.get("bitrate") or 128000) / 1000.0
                    # Prefer m4a/mp4a for clean mp4 muxing
                    bonus = 50.0 if "mp4" in mime else 0.0
                    formats.append({
                        "url": str(af["url"]),
                        "vcodec": "none",
                        "acodec": "mp4a" if "mp4" in mime else "opus",
                        "abr": abr + bonus,
                        "filesize": clen,
                    })
                elif mime.startswith("video/"):
                    q_m = re.search(r"(\d+)p", str(af.get("qualityLabel") or af.get("resolution") or ""))
                    h = int(q_m.group(1)) if q_m else 0
                    if h <= 0:
                        continue
                    formats.append({
                        "url": str(af["url"]),
                        "vcodec": "avc1" if "avc" in mime or "mp4" in mime else "vp9",
                        "acodec": "none",
                        "height": h,
                        "tbr": int(af.get("bitrate") or h * 3),
                        "filesize": clen,
                    })
            if formats:
                log.info("YouTube Invidious fallback OK for %s via %s (%d formats)", video_id, base, len(formats))
                return {
                    "title": (data.get("title") or "").strip(),
                    "formats": formats,
                    "_invidious_base": base,
                }
        except Exception as e:
            log.warning("YouTube Invidious fallback failed for %s on %s: %s", video_id, base, str(e)[:180])
    return None

def _extract_youtube_qualities(url):
    """Extract video info and build the set of downloadable options.

    Without ffmpeg: only progressive formats (video+audio already muxed by
    YouTube) are offered, capped at YOUTUBE_MAX_HEIGHT — whatever heights
    YouTube actually still serves progressively for this specific video
    (can be as low as just 360p; that's a YouTube-side reduction over the
    years, not something we can work around without merging).

    With ffmpeg (imageio-ffmpeg): ANY available height up to
    YOUTUBE_MAX_HEIGHT is offered — for heights with no progressive format,
    the best video-only + best audio-only streams get merged into one file
    at download time via yt-dlp's own ffmpeg-backed merger.

    Returns (title, options, reason) — options_dict maps a short key ("v360",
    "v1080", "audio") to {"height", "is_audio", "label", "filesize",
    "needs_merge"}. Returns (None, None, reason) on failure, where reason is
    "gate" (YouTube demanded sign-in on every path — operational: refresh
    cookies / check IP standing) or "unavailable" (private/deleted/etc.).
    No raw URLs are stored here — download time re-resolves via a fresh
    yt-dlp call using a format-selector string, since extraction-time URLs
    can be short-lived and HD extraction/download takes longer."""
    ffmpeg_path = _ffmpeg_location()

    # Attempt order: last-known-good combo first; otherwise cookies first
    # (fresh cookies unlock age-gated/HD content) with an anonymous retry —
    # a stale cookie jar replayed from a datacenter IP is exactly what
    # triggers YouTube's "The page needs to be reloaded" / "Sign in to
    # confirm you're not a bot" gate, and a cookie-less attempt gets past it.
    # If every web-client attempt hits the gate, one last attempt goes out
    # over the android player client, which doesn't face the web gate.
    if _yt_last_good_mode["use_cookies"] is not None:
        first = _yt_last_good_mode["use_cookies"]
        modes = [first]
        if first and YOUTUBE_COOKIES_FILE:
            modes.append(False)  # stale-cookie gate fallback (symmetric)
        elif not first and YOUTUBE_COOKIES_FILE:
            modes.append(True)
    elif YOUTUBE_COOKIES_FILE:
        modes = [True, False]
    else:
        modes = [False]

    remembered_client = _yt_last_good_mode.get("player_client", "default")
    attempts = []
    for i, use_cookies in enumerate(modes):
        attempts.append((use_cookies, remembered_client if i == 0 else "default"))

    info = None
    last_exc = None
    cookies_rotated = False
    for use_cookies, player_client in attempts:
        if use_cookies and cookies_rotated:
            continue
        mode_name = ("cookies" if use_cookies else "anonymous") + (
            f"+{player_client}" if player_client != "default" else "")
        try:
            with _youtube_ydl(use_cookies=use_cookies, player_client=player_client) as (ydl, tracker):
                info = ydl.extract_info(url, download=False)
                if tracker.cookies_invalid:
                    cookies_rotated = True
            _yt_last_good_mode["use_cookies"] = use_cookies
            _yt_last_good_mode["player_client"] = player_client
            log.info("YouTube extraction OK for %s (mode=%s)", url, mode_name)
            break
        except Exception as e:
            last_exc = e
            if use_cookies and locals().get("tracker") and tracker.cookies_invalid:
                cookies_rotated = True
                log.warning(
                    "YouTube cookies (%s) were rejected as rotated/expired by Google — "
                    "re-export from an Incognito tab and close it immediately!",
                    YOUTUBE_COOKIES_FILE,
                )
            log.warning("YouTube extraction failed for %s (mode=%s): %s", url, mode_name, str(e)[:200])
            if not _youtube_gate_error(e):
                break  # ordinary failure (private/deleted video etc.) — switching modes won't help
            if use_cookies:
                log.info("YouTube anti-bot gate hit with cookies — retrying anonymously for %s", url)
    if not info and last_exc is not None and _youtube_gate_error(last_exc):
        # First, if a cookie file exists AND was not already flagged rotated/expired,
        # try cookie-compatible non-default clients (`tv`, `mweb`, `web_safari`).
        tried_pairs = set(attempts)
        if not cookies_rotated and YOUTUBE_COOKIES_FILE and os.path.isfile(YOUTUBE_COOKIES_FILE):
            for ck_client in ("tv", "mweb", "web_safari"):
                if (True, ck_client) in tried_pairs:
                    continue
                try:
                    with _youtube_ydl(use_cookies=True, player_client=ck_client) as (ydl, tracker):
                        info = ydl.extract_info(url, download=False)
                    _yt_last_good_mode["use_cookies"] = True
                    _yt_last_good_mode["player_client"] = ck_client
                    log.info("YouTube extraction OK for %s (mode=cookies+%s fallback)", url, ck_client)
                    break
                except Exception as e:
                    last_exc = e
                    if locals().get("tracker") and tracker.cookies_invalid:
                        cookies_rotated = True
                        log.warning(
                            "YouTube cookies (%s) rejected as rotated/expired — skipping remaining cookie clients",
                            YOUTUBE_COOKIES_FILE,
                        )
                        break
                    log.warning("YouTube extraction failed for %s (mode=cookies+%s): %s", url, ck_client, str(e)[:200])
                    if not _youtube_gate_error(e):
                        break

    if not info and last_exc is not None and _youtube_gate_error(last_exc):
        # Web player clients are gated or host lacks `deno` (e.g. FadeHost) —
        # walk mobile/TV/VR player clients that bypass JS challenges and sign-in gates.
        tried_clients = {c for _, c in attempts}
        for fallback_client in ("android", "visionos", "android_vr", "ios", "tv_simply", "web_embedded", "web_safari", "mweb"):
            if fallback_client in tried_clients:
                continue
            try:
                with _youtube_ydl(use_cookies=False, player_client=fallback_client) as (ydl, _tracker):
                    info = ydl.extract_info(url, download=False)
                _yt_last_good_mode["use_cookies"] = False
                _yt_last_good_mode["player_client"] = fallback_client
                log.info("YouTube extraction OK for %s (mode=anonymous+%s fallback)", url, fallback_client)
                break
            except Exception as e:
                last_exc = e
                log.warning("YouTube extraction failed for %s (mode=anonymous+%s): %s", url, fallback_client, str(e)[:200])
                if not _youtube_gate_error(e):
                    break
    if not info and last_exc is not None and _youtube_gate_error(last_exc):
        vid_id = _extract_youtube_video_id(url)
        if vid_id:
            info = _fetch_invidious_video_info(vid_id)
    if not info:
        if last_exc is not None:
            log.warning("YouTube extraction failed for %s (all modes)", url, exc_info=last_exc)
        if cookies_rotated:
            reason = "cookies_invalid"
        elif last_exc is not None and _youtube_gate_error(last_exc):
            reason = "gate"
        else:
            reason = "unavailable"
        return None, None, reason

    title = (info.get("title") or "").strip()
    all_formats = info.get("formats") or []
    via_invidious = bool(info.get("_invidious_base"))

    audio_candidates = [
        f for f in all_formats
        if (f.get("vcodec") or "none") == "none" and (f.get("acodec") or "none") != "none" and f.get("url")
    ]
    best_audio = max(audio_candidates, key=lambda f: f.get("abr") or 0) if audio_candidates else None
    best_audio_size = (best_audio.get("filesize") or best_audio.get("filesize_approx") or 0) if best_audio else 0

    available_heights = sorted({
        f.get("height") for f in all_formats
        if f.get("height") and (f.get("vcodec") or "none") != "none" and f.get("url")
        and 0 < f["height"] <= YOUTUBE_MAX_HEIGHT
    })

    options = {}
    for h in available_heights:
        candidates_at_h = [f for f in all_formats if f.get("height") == h and (f.get("vcodec") or "none") != "none" and f.get("url")]
        if not candidates_at_h:
            continue
        best_video = max(candidates_at_h, key=lambda f: f.get("tbr") or 0)
        is_progressive = (best_video.get("acodec") or "none") != "none"

        if not is_progressive and not ffmpeg_path:
            continue  # would need a merge we can't do — don't offer it

        est_size = best_video.get("filesize") or best_video.get("filesize_approx") or 0
        if not is_progressive:
            est_size += best_audio_size

        opt_entry = {
            "height": h, "is_audio": False, "label": f"🎬 {h}p",
            "filesize": est_size or None, "needs_merge": not is_progressive,
        }
        if via_invidious:
            opt_entry["direct_url"] = best_video["url"]
            if not is_progressive and best_audio and best_audio.get("url"):
                opt_entry["direct_audio_url"] = best_audio["url"]
        options[f"v{h}"] = opt_entry

    if best_audio:
        if ffmpeg_path:
            a_opt = {
                "height": None, "is_audio": True, "label": "🎵 فقط صدا (MP3)",
                "filesize": best_audio_size or None, "needs_merge": False,
            }
        else:
            # No ffmpeg -> can't transcode to mp3, send the raw best audio
            # stream as-is (still a normal playable file, just not literally .mp3).
            a_opt = {
                "height": None, "is_audio": True, "label": "🎵 فقط صدا",
                "filesize": best_audio_size or None, "needs_merge": False,
            }
        if via_invidious and best_audio.get("url"):
            a_opt["direct_url"] = best_audio["url"]
        options["audio"] = a_opt

    return title, options, None

def _download_direct_youtube_option(opt: dict, dest_dir: str, ffmpeg_path: str | None) -> str | None:
    """Download a direct stream option obtained via the Invidious API fallback
    (progressive video, audio-only, or adaptive video+audio merged via ffmpeg)."""
    import subprocess

    direct_url = opt.get("direct_url")
    if not direct_url:
        return None
    if opt.get("is_audio"):
        raw_audio = os.path.join(dest_dir, "audio_raw.m4a")
        if not _download_url_to_file(direct_url, raw_audio):
            return None
        if ffmpeg_path:
            mp3_out = os.path.join(dest_dir, "file.mp3")
            try:
                subprocess.run(
                    [ffmpeg_path, "-y", "-i", raw_audio, "-vn", "-b:a", "192k", mp3_out],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120, check=False,
                )
                if os.path.isfile(mp3_out) and os.path.getsize(mp3_out) > 1024:
                    return mp3_out
            except Exception:
                pass
        return raw_audio

    audio_url = opt.get("direct_audio_url")
    if not audio_url:
        vid_out = os.path.join(dest_dir, "file.mp4")
        return vid_out if _download_url_to_file(direct_url, vid_out) else None

    if not ffmpeg_path:
        return None
    vid_raw = os.path.join(dest_dir, "v_raw.mp4")
    aud_raw = os.path.join(dest_dir, "a_raw.m4a")
    if not _download_url_to_file(direct_url, vid_raw) or not _download_url_to_file(audio_url, aud_raw):
        return None
    merged_mp4 = os.path.join(dest_dir, "file.mp4")
    try:
        subprocess.run(
            [ffmpeg_path, "-y", "-i", vid_raw, "-i", aud_raw, "-c", "copy", merged_mp4],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180, check=False,
        )
        if os.path.isfile(merged_mp4) and os.path.getsize(merged_mp4) > 1024:
            return merged_mp4
        merged_mkv = os.path.join(dest_dir, "file.mkv")
        subprocess.run(
            [ffmpeg_path, "-y", "-i", vid_raw, "-i", aud_raw, "-c", "copy", merged_mkv],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180, check=False,
        )
        if os.path.isfile(merged_mkv) and os.path.getsize(merged_mkv) > 1024:
            return merged_mkv
    except Exception:
        log.debug("Invidious adaptive ffmpeg merge failed", exc_info=True)
    return None


def _download_youtube_quality(url, opt, dest_dir):
    """Download (and merge via ffmpeg if needed) the chosen quality using
    yt-dlp's own downloader (or direct Invidious streams when extracted via fallback)."""
    ffmpeg_path = _ffmpeg_location()
    if opt.get("direct_url"):
        direct_got = _download_direct_youtube_option(opt, dest_dir, ffmpeg_path)
        if direct_got:
            return direct_got
    outtmpl = os.path.join(dest_dir, "file.%(ext)s")

    if opt["is_audio"]:
        format_attempts = ["bestaudio/best"]
    else:
        h = opt["height"]
        format_attempts = [
            f"best[height={h}][vcodec!=none][acodec!=none]/bestvideo[height={h}]+bestaudio/best[height<={h}]",
            f"best[height<={h}]/bestvideo[height<={h}]+bestaudio/best",  # looser fallback
        ]

    cookies_usable = bool(YOUTUBE_COOKIES_FILE and os.path.isfile(YOUTUBE_COOKIES_FILE))
    preferred = _yt_last_good_mode["use_cookies"]  # extraction usually just succeeded with this mode

    for attempt_num, fmt in enumerate(format_attempts, 1):
        # Clear out anything left behind by any failed earlier attempt
        # (partial merges, orphaned video-only/audio-only fragments) so
        # the directory-scan fallback below can't pick up stale output.
        for fn in os.listdir(dest_dir):
            try:
                os.remove(os.path.join(dest_dir, fn))
            except OSError:
                pass

        # Merging needs room for the downloaded streams PLUS the merged
        # output (~2x total); bail out early with a clear reason instead of
        # failing cryptically inside ffmpeg when the volume is nearly full.
        est_bytes = opt.get("filesize") or 0
        need_mb = max(200, (est_bytes * 2) // (1024 * 1024) + 50)
        try:
            free_mb = shutil.disk_usage(dest_dir).free // (1024 * 1024)
            if free_mb < need_mb:
                log.error(
                    "YouTube download aborted for %s (%s): only %dMB free on %s, need ~%dMB "
                    "(volume nearly full? old botapi/upload caches may need pruning).",
                    url, opt.get("label"), free_mb, dest_dir, need_mb,
                )
                return None
        except OSError:
            pass

        cookie_modes = [preferred, not preferred] if preferred is not None else [True, False]
        cookie_modes = cookie_modes if cookies_usable else [False]

        # Try the last-known-good (cookies, player-client) combo first, then
        # the standard fallbacks — at most one extra attempt, and usually the
        # first one succeeds since extraction just proved the combo.
        remembered_client = _yt_last_good_mode.get("player_client", "default")
        pairs = []
        if preferred is not None:
            pairs.append((preferred, remembered_client))
        for c in cookie_modes:
            if (c, "default") not in pairs:
                pairs.append((c, "default"))
        if cookies_usable:
            for ck_client in ("tv", "mweb", "web_safari"):
                if (True, ck_client) not in pairs:
                    pairs.append((True, ck_client))
        for alt_client in ("android", "visionos", "android_vr", "ios", "tv_simply", "web_embedded", "web_safari"):
            if (False, alt_client) not in pairs:
                pairs.append((False, alt_client))

        next_selector = False  # generic failures skip remaining variants entirely (original behaviour)

        for use_cookies, player_client in pairs:
            if next_selector:
                break
            mode_name = ("cookies" if use_cookies else "anonymous") + (
                f"+{player_client}" if player_client != "default" else "")
            # Telegram-friendliest container first; fall back to mkv only if
            # ffmpeg's mp4 muxing actually fails (it accepts any codecs).
            merge_exts = ["mp4", "matroska"] if not opt["is_audio"] else [None]

            for merge_ext in merge_exts:
                extra = {
                    "format": fmt,
                    "outtmpl": outtmpl,
                }
                if merge_ext:
                    extra["merge_output_format"] = merge_ext
                if ffmpeg_path:
                    extra["ffmpeg_location"] = ffmpeg_path
                    if opt["is_audio"]:
                        extra["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]

                try:
                    with _youtube_ydl(use_cookies=use_cookies, player_client=player_client, extra_opts=extra) as (ydl, _tracker):
                        info = ydl.extract_info(url, download=True)
                    requested = (info.get("requested_downloads") or [None])[0] if info else None
                    if requested and requested.get("filepath") and os.path.isfile(requested["filepath"]):
                        _yt_last_good_mode["use_cookies"] = use_cookies
                        _yt_last_good_mode["player_client"] = player_client
                        return requested["filepath"]
                    for fn in os.listdir(dest_dir):
                        fp = os.path.join(dest_dir, fn)
                        if os.path.isfile(fp):
                            _yt_last_good_mode["use_cookies"] = use_cookies
                            _yt_last_good_mode["player_client"] = player_client
                            return fp
                    next_selector = True  # yt-dlp succeeded but no file appeared — no variant will change that
                    break
                except Exception as e:
                    err_str = str(e)[:800]
                    log.warning(
                        "YouTube quality download attempt %d/%d failed for %s (%s, format=%r, mode=%s, merge=%s): %s",
                        attempt_num, len(format_attempts), url, opt.get("label"), fmt,
                        mode_name, merge_ext or "-", err_str,
                    )
                    lowered = err_str.lower()
                    if _youtube_gate_error(e):
                        log.info("YouTube anti-bot/format gate hit during download (mode=%s) — trying next client", mode_name)
                        break  # advance to next (cookies, player_client) pair
                    if "postprocessing" in lowered and merge_ext == "mp4":
                        log.info("ffmpeg could not produce mp4 — retrying same quality as matroska")
                        continue
                    next_selector = True  # anything else — next selector attempt
                    break

    return None



# =========================
# Multi-Platform Social Media Downloaders
# (TikTok, X/Twitter, SoundCloud, Spotify, Pinterest — standalone links only, with caption)
# =========================
TIKTOK_URL_RE = re.compile(
    r"https?://(?:(?:www|m|vm|vt)\.)?tiktok\.com/\S+",
    re.IGNORECASE,
)
TWITTER_URL_RE = re.compile(
    r"https?://(?:(?:www|mobile)\.)?(?:twitter\.com|x\.com|fxtwitter\.com|vxtwitter\.com)/[^/\s]+/status/\d+\S*",
    re.IGNORECASE,
)
SOUNDCLOUD_URL_RE = re.compile(
    r"https?://(?:(?:www|m|on)\.)?soundcloud\.com/\S+",
    re.IGNORECASE,
)
SPOTIFY_URL_RE = re.compile(
    r"https?://open\.spotify\.com/(?:intl-[a-z]{2}/)?track/[A-Za-z0-9]+\S*",
    re.IGNORECASE,
)
PINTEREST_URL_RE = re.compile(
    r"https?://(?:(?:www|[a-z]{2})\.)?pinterest\.[a-z.]+/pin/\d+\S*|https?://pin\.it/[A-Za-z0-9]+\S*",
    re.IGNORECASE,
)


def extract_tiktok_urls(text):
    return TIKTOK_URL_RE.findall(text) if text else []


def extract_twitter_urls(text):
    return TWITTER_URL_RE.findall(text) if text else []


def extract_soundcloud_urls(text):
    return SOUNDCLOUD_URL_RE.findall(text) if text else []


def extract_spotify_urls(text):
    return SPOTIFY_URL_RE.findall(text) if text else []


def extract_pinterest_urls(text):
    return PINTEREST_URL_RE.findall(text) if text else []


def detect_social_media_link(text):
    """If `text` is a STANDALONE link for TikTok, X/Twitter, SoundCloud, Spotify,
    or Pinterest (no accompanying question text), return `(platform, url)` else None."""
    if not text:
        return None
    for platform, regex in (
        ("tiktok", TIKTOK_URL_RE),
        ("twitter", TWITTER_URL_RE),
        ("soundcloud", SOUNDCLOUD_URL_RE),
        ("spotify", SPOTIFY_URL_RE),
        ("pinterest", PINTEREST_URL_RE),
    ):
        if _is_standalone_media_link(text, regex):
            urls = regex.findall(text)
            if urls:
                return platform, urls[0]
    return None


def _is_social_media_link_message(message):
    return detect_social_media_link(getattr(message, "text", None)) is not None


def _download_url_to_file(url: str, dest_path: str, headers: dict | None = None) -> bool:
    hdrs = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/128.0 Safari/537.36",
    }
    if headers:
        hdrs.update(headers)
    try:
        r = HTTP.get(url, headers=hdrs, timeout=30, stream=True, allow_redirects=True)
        if r.status_code != 200:
            return False
        total = 0
        with open(dest_path, "wb") as fh:
            for chunk in r.iter_content(chunk_size=256 * 1024):
                if chunk:
                    total += len(chunk)
                    if total > TELEGRAM_UPLOAD_MAX_BYTES + 2 * 1024 * 1024:
                        return False
                    fh.write(chunk)
        return total > 200
    except Exception:
        log.debug("Remote media download failed for %s", url[:80], exc_info=True)
        return False


def download_tiktok_media(url: str) -> dict | None:
    """Download TikTok video (watermark-free via TikWM API) or photo slideshow + caption.
    Falls back to yt-dlp. Returns `{files: [{path, is_video}], caption, outdir}`."""
    request_dir = os.path.join(INSTAGRAM_DL_DIR, f"tt_{uuid.uuid4().hex[:10]}")
    os.makedirs(request_dir, exist_ok=True)
    files = []
    caption = ""

    # Path 1: TikWM public API (fast, watermark-free, handles photo slideshows)
    try:
        r = HTTP.get(
            "https://www.tikwm.com/api/",
            params={"url": url, "hd": 1},
            headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
            timeout=15,
        )
        if r.status_code == 200:
            payload = r.json() or {}
            data = payload.get("data") if payload.get("code") == 0 else None
            if isinstance(data, dict):
                author = ((data.get("author") or {}).get("nickname") or (data.get("author") or {}).get("unique_id") or "").strip()
                title = (data.get("title") or "").strip()
                caption = f"{title}\n\n— {author}" if (title and author) else (title or author)

                images = data.get("images")
                if isinstance(images, list) and images:
                    for idx, img_url in enumerate(images[:10]):
                        dest = os.path.join(request_dir, f"tt_{idx}.jpg")
                        if _download_url_to_file(str(img_url), dest):
                            files.append({"path": dest, "is_video": False})
                else:
                    vid_url = data.get("hdplay") or data.get("play") or data.get("wmplay")
                    if vid_url:
                        dest = os.path.join(request_dir, "tt_0.mp4")
                        if _download_url_to_file(str(vid_url), dest):
                            files.append({"path": dest, "is_video": True})
    except Exception:
        log.debug("TikWM API failed for %s — falling back to yt-dlp", url[:80], exc_info=True)

    # Path 2: yt-dlp fallback
    if not files:
        try:
            outtmpl = os.path.join(request_dir, "tt_ydl.%(ext)s")
            opts = {
                "quiet": True, "no_warnings": True, "noprogress": True,
                "outtmpl": outtmpl, "socket_timeout": 30,
                "max_filesize": TELEGRAM_UPLOAD_MAX_BYTES,
            }
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
            if isinstance(info, dict):
                if not caption:
                    caption = (info.get("description") or info.get("title") or "").strip()
                for fn in sorted(os.listdir(request_dir)):
                    fp = os.path.join(request_dir, fn)
                    if os.path.isfile(fp) and os.path.getsize(fp) > 500:
                        files.append({"path": fp, "is_video": True})
        except Exception:
            log.debug("TikTok yt-dlp fallback failed for %s", url[:80], exc_info=True)

    if not files:
        shutil.rmtree(request_dir, ignore_errors=True)
        return None
    return {"files": files, "caption": caption, "outdir": request_dir}


def download_twitter_media(url: str) -> dict | None:
    """Download X/Twitter photos/videos + full tweet caption via FxTwitter API (yt-dlp fallback).
    For text-only tweets (no media attached to the tweet itself), returns
    `{files: [], caption, text_only: True, outdir: None}` instead of falling
    through to yt-dlp and accidentally downloading a huge quoted video."""
    request_dir = os.path.join(INSTAGRAM_DL_DIR, f"tw_{uuid.uuid4().hex[:10]}")
    os.makedirs(request_dir, exist_ok=True)
    files = []
    caption = ""
    fx_ok = False
    fx_had_media = False

    m = re.search(r"/(?:[^/\s]+)/status/(\d+)", url)
    user_m = re.search(r"(?:twitter\.com|x\.com|fxtwitter\.com|vxtwitter\.com)/([^/\s]+)/status/(\d+)", url, re.IGNORECASE)
    if user_m:
        tw_user, tw_id = user_m.group(1), user_m.group(2)
        try:
            r = HTTP.get(
                f"https://api.fxtwitter.com/{quote(tw_user)}/status/{tw_id}",
                headers={"User-Agent": "L-Bot/1.0", "Accept": "application/json"},
                timeout=15,
            )
            if r.status_code == 200:
                tweet = (r.json() or {}).get("tweet") or {}
                if isinstance(tweet, dict) and tweet:
                    fx_ok = True
                    author_name = ((tweet.get("author") or {}).get("name") or tw_user).strip()
                    author_handle = ((tweet.get("author") or {}).get("screen_name") or tw_user).strip()
                    tw_text = (tweet.get("text") or "").strip()
                    caption = f"{tw_text}\n\n— {author_name} (@{author_handle})" if tw_text else f"— {author_name} (@{author_handle})"
                    quote_obj = tweet.get("quote")
                    if isinstance(quote_obj, dict) and quote_obj.get("text"):
                        q_author = ((quote_obj.get("author") or {}).get("screen_name") or "").strip()
                        q_text = str(quote_obj.get("text") or "").strip()[:350]
                        if q_text:
                            q_hdr = f"@{q_author}: " if q_author else ""
                            caption += f"\n\n💬 نقل‌قول {q_hdr}{q_text}"

                    media = tweet.get("media") or {}
                    all_media = media.get("all") or []
                    if not all_media:
                        all_media = (media.get("videos") or []) + (media.get("photos") or [])
                    if all_media:
                        fx_had_media = True
                    for idx, item in enumerate(all_media[:10]):
                        if not isinstance(item, dict):
                            continue
                        mtype = (item.get("type") or "").lower()
                        murl = item.get("url")
                        if not murl:
                            continue
                        is_v = mtype in ("video", "gif")
                        dest = os.path.join(request_dir, f"tw_{idx}.{'mp4' if is_v else 'jpg'}")
                        if _download_url_to_file(str(murl), dest):
                            files.append({"path": dest, "is_video": is_v})
        except Exception:
            log.debug("FxTwitter API failed for %s — trying yt-dlp", url[:80], exc_info=True)

    # Text-only tweet confirmed by FxTwitter: deliver its text cleanly without
    # running yt-dlp (which would otherwise grab a quoted tweet's 150MB+ video).
    if fx_ok and not fx_had_media and caption:
        shutil.rmtree(request_dir, ignore_errors=True)
        return {"files": [], "caption": caption, "text_only": True, "outdir": None}

    if not files and m and (not fx_ok or fx_had_media):
        try:
            outtmpl = os.path.join(request_dir, "tw_ydl.%(ext)s")
            opts = {
                "quiet": True, "no_warnings": True, "noprogress": True,
                "outtmpl": outtmpl, "socket_timeout": 30,
                "format": "best[filesize<48M]/bestvideo[height<=720][filesize<40M]+bestaudio/best[height<=720]/best",
                "max_filesize": TELEGRAM_UPLOAD_MAX_BYTES,
            }
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
            if isinstance(info, dict) and not caption:
                caption = (info.get("description") or info.get("title") or "").strip()
            for fn in sorted(os.listdir(request_dir)):
                fp = os.path.join(request_dir, fn)
                if os.path.isfile(fp) and os.path.getsize(fp) > 500:
                    files.append({"path": fp, "is_video": not fn.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))})
        except Exception:
            log.debug("Twitter yt-dlp fallback failed for %s", url[:80], exc_info=True)

    if not files:
        shutil.rmtree(request_dir, ignore_errors=True)
        return None
    return {"files": files, "caption": caption, "outdir": request_dir}


def download_soundcloud_audio(url: str) -> dict | None:
    """Download a SoundCloud track via yt-dlp. Returns `{path, title, performer, duration, caption, outdir}`."""
    request_dir = os.path.join(YOUTUBE_DL_DIR, f"sc_{uuid.uuid4().hex[:10]}")
    os.makedirs(request_dir, exist_ok=True)
    ffmpeg_path = _ffmpeg_location()
    outtmpl = os.path.join(request_dir, "sc_track.%(ext)s")
    opts = {
        "quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True,
        "format": "http_mp3_1_0/bestaudio[protocol^=http][ext=mp3]/bestaudio/best",
        "concurrent_fragment_downloads": 6,
        "outtmpl": outtmpl, "socket_timeout": 30,
    }
    if ffmpeg_path:
        opts["ffmpeg_location"] = ffmpeg_path
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}]
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
        path = None
        req = (info.get("requested_downloads") or [None])[0] if isinstance(info, dict) else None
        if req and req.get("filepath") and os.path.isfile(req["filepath"]):
            path = req["filepath"]
        if not path:
            for fn in os.listdir(request_dir):
                fp = os.path.join(request_dir, fn)
                if os.path.isfile(fp) and os.path.getsize(fp) > 1000:
                    path = fp
                    break
        if not path:
            shutil.rmtree(request_dir, ignore_errors=True)
            return None
        title = (info.get("title") or "SoundCloud Track").strip()[:120] if isinstance(info, dict) else "SoundCloud Track"
        performer = (info.get("uploader") or "").strip()[:120] or None if isinstance(info, dict) else None
        desc = (info.get("description") or "").strip() if isinstance(info, dict) else ""
        caption = f"☁️ {title}" + (f" — {performer}" if performer else "")
        if desc:
            caption = f"{caption}\n\n{desc[:700]}"
        return {
            "path": path,
            "title": title,
            "performer": performer,
            "duration": int(info.get("duration") or 0) or None if isinstance(info, dict) else None,
            "caption": caption[:1024],
            "outdir": request_dir,
        }
    except Exception:
        log.debug("SoundCloud download failed for %s", url[:80], exc_info=True)
        shutil.rmtree(request_dir, ignore_errors=True)
        return None


def download_spotify_track(url: str) -> dict | None:
    """Resolve Spotify track metadata (title + artist) via oEmbed/OG tags, then
    fetch the matching audio track via `services.music.search_and_download_song`."""
    title = ""
    artist = ""
    try:
        r = HTTP.get(
            "https://open.spotify.com/oembed",
            params={"url": url},
            timeout=10,
        )
        if r.status_code == 200:
            data = r.json() or {}
            title = (data.get("title") or "").strip()
    except Exception:
        pass

    try:
        r2 = HTTP.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; Googlebot/2.1)"},
            timeout=12,
        )
        if r2.status_code == 200 and r2.text:
            page = r2.text
            if not title:
                og_t = re.search(r'property=["\']og:title["\']\s+content=["\']([^"\']+)["\']', page, re.IGNORECASE)
                if og_t:
                    title = html.unescape(og_t.group(1)).strip()
            og_d = re.search(r'property=["\']og:description["\']\s+content=["\']([^"\']+)["\']', page, re.IGNORECASE)
            if og_d:
                desc = html.unescape(og_d.group(1)).strip()
                # Spotify og:description is typically "Artist · Song · 2024" or "Listen to X on Spotify. Artist · Song"
                parts = [p.strip() for p in re.split(r"[·•|]", desc) if p.strip()]
                if parts:
                    cand = re.sub(r"^Listen to .*? on Spotify\.\s*", "", parts[0], flags=re.IGNORECASE).strip()
                    if cand and cand.lower() not in ("song", "track", "single"):
                        artist = cand[:80]
    except Exception:
        pass

    if not title:
        return None

    from services.music import search_and_download_song

    query = f"{title} {artist}".strip()
    res = search_and_download_song(query, title_override=title, performer_override=artist or None)
    if not res:
        return None
    cap = f"🎧 {res['title']}" + (f" — {res['performer']}" if res.get("performer") else "")
    res["caption"] = cap[:1024]
    return res


def _pick_best_pinterest_image(obj: dict) -> str | None:
    """Return the highest-resolution image URL from a Pinterest pin/slot/block dict."""
    if not isinstance(obj, dict):
        return None
    # Direct Relay fields (images_orig, imageSpec_orig, imageLargeUrl, images_736x)
    for k in ("images_orig", "imageSpec_orig", "images_1200x", "images_736x", "images_564x"):
        v = obj.get(k)
        if isinstance(v, dict) and v.get("url"):
            return str(v["url"])
    if isinstance(obj.get("imageLargeUrl"), str) and obj["imageLargeUrl"].startswith("http"):
        return obj["imageLargeUrl"]
    # Nested images dict ({"orig": {"url": ...}, "originals": {"url": ...}, "736x": ...})
    imgs = obj.get("images")
    if isinstance(imgs, dict):
        for k in ("orig", "originals", "1200x", "736x", "564x", "474x"):
            v = imgs.get(k)
            if isinstance(v, dict) and v.get("url"):
                return str(v["url"])
        best_url, best_w = None, -1
        for v in imgs.values():
            if isinstance(v, dict) and v.get("url"):
                w = int(v.get("width") or 0)
                if w > best_w:
                    best_w, best_url = w, str(v["url"])
        if best_url:
            return best_url
    return None


def _pick_best_pinterest_video(obj) -> str | None:
    """Recursively pick the best video URL from any Pinterest video container
    (`videos`, `video`, `videoDataV2`, `videoList720P`, `videoListMobile`, `video_list`, etc.).
    Prefers highest-resolution direct `.mp4`; falls back to `.m3u8` HLS stream so
    video slides in carousels/story pins are NEVER misclassified as static photos."""
    if not isinstance(obj, (dict, list)):
        return None
    best_mp4, best_mp4_score = None, -1
    best_hls, best_hls_score = None, -1

    def _walk(node, key_hint: str = ""):
        nonlocal best_mp4, best_mp4_score, best_hls, best_hls_score
        if isinstance(node, dict):
            u = node.get("url")
            if isinstance(u, str) and u.startswith("http"):
                ul = u.lower()
                w = int(node.get("width") or 0)
                h = int(node.get("height") or 0)
                kh = key_hint.lower()
                if ".mp4" in ul:
                    score = max(w, h) + (500 if "720" in kh or "1080" in kh else 0) + (200 if "exp7" in kh else 0)
                    if score > best_mp4_score:
                        best_mp4_score, best_mp4 = score, u
                elif ".m3u8" in ul:
                    score = max(w, h) + (500 if "v4" in kh or "720" in kh else 0)
                    if score > best_hls_score:
                        best_hls_score, best_hls = score, u
            for k, v in node.items():
                if isinstance(v, (dict, list)):
                    _walk(v, str(k))
        elif isinstance(node, list):
            for el in node:
                if isinstance(el, (dict, list)):
                    _walk(el, key_hint)

    _walk(obj)
    return best_mp4 or best_hls


def _download_pinterest_video(murl: str, dest_mp4: str) -> bool:
    """Download a Pinterest video slide (direct MP4 or HLS `.m3u8` remuxed cleanly to MP4)."""
    import subprocess

    if ".m3u8" not in (murl or "").lower():
        return _download_url_to_file(murl, dest_mp4, headers={"Referer": "https://www.pinterest.com/"})

    ffmpeg_path = _ffmpeg_location()
    if ffmpeg_path:
        for extra in (["-bsf:a", "aac_adtstoasc"], []):
            try:
                if os.path.isfile(dest_mp4):
                    os.remove(dest_mp4)
                cmd = [
                    ffmpeg_path, "-y",
                    "-headers", "Referer: https://www.pinterest.com/\r\n",
                    "-i", murl,
                    "-c", "copy", *extra,
                    "-movflags", "+faststart",
                    dest_mp4,
                ]
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90, check=False)
                if os.path.isfile(dest_mp4) and 1024 < os.path.getsize(dest_mp4) <= TELEGRAM_UPLOAD_MAX_BYTES:
                    return True
            except Exception:
                log.debug("Pinterest HLS ffmpeg remux failed for %s", murl[:80], exc_info=True)

    # Fallback: yt-dlp direct HLS download
    try:
        opts = {
            "quiet": True, "no_warnings": True, "noprogress": True,
            "outtmpl": dest_mp4, "socket_timeout": 30,
            "max_filesize": TELEGRAM_UPLOAD_MAX_BYTES,
            "http_headers": {"Referer": "https://www.pinterest.com/"},
        }
        if ffmpeg_path:
            opts["ffmpeg_location"] = ffmpeg_path
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.extract_info(murl, download=True)
        return os.path.isfile(dest_mp4) and 1024 < os.path.getsize(dest_mp4) <= TELEGRAM_UPLOAD_MAX_BYTES
    except Exception:
        log.debug("Pinterest HLS yt-dlp fallback failed for %s", murl[:80], exc_info=True)
        return False


def _extract_slide_video(container: dict) -> str | None:
    """Inspect all video fields on a Pinterest pin/slot/page/block."""
    if not isinstance(container, dict):
        return None
    for vk in ("videos", "video", "videoDataV2", "video_data_v2", "videoData", "video_data", "videoList", "video_list"):
        sub = container.get(vk)
        if sub:
            found = _pick_best_pinterest_video(sub)
            if found:
                return found
    return None


def _extract_media_from_pin_dict(pin: dict) -> tuple[list[tuple[str, bool]], str]:
    """Extract ordered `[(url, is_video), ...]` + caption from a single Pinterest Pin JSON object."""
    items: list[tuple[str, bool]] = []
    seen: set[str] = set()

    def _add(u: str | None, is_v: bool):
        if u and u.startswith("http") and u not in seen:
            seen.add(u)
            items.append((u, is_v))

    # Caption
    t_s = str(pin.get("title") or pin.get("gridTitle") or pin.get("grid_title") or "").strip()
    d_s = str(pin.get("description") or pin.get("gridDescription") or pin.get("seoDescription") or "").strip()
    caption = f"{t_s}\n{d_s}".strip() if (t_s and d_s and d_s not in t_s) else (t_s or d_s)

    # 1. Multi-slide Carousel Pin (`carouselData.carouselSlots` / `carousel_data.carousel_slots`)
    car = pin.get("carouselData") or pin.get("carousel_data")
    if isinstance(car, dict):
        slots = car.get("carouselSlots") or car.get("carousel_slots") or []
        if isinstance(slots, list):
            for slot in slots:
                if not isinstance(slot, dict):
                    continue
                vurl = _extract_slide_video(slot)
                if vurl:
                    _add(vurl, True)
                    continue
                iurl = _pick_best_pinterest_image(slot)
                if iurl:
                    _add(iurl, False)

    # 2. Multi-page Idea / Story Pin (`storyPinData.pages` / `story_pin_data.pages`)
    story = pin.get("storyPinData") or pin.get("story_pin_data")
    if not items and isinstance(story, dict):
        pages = story.get("pages") or []
        if isinstance(pages, list):
            for pg in pages:
                if not isinstance(pg, dict):
                    continue
                added_page = False
                # Check page-level video first, then blocks (prefer video blocks over cover image blocks!)
                pv = _extract_slide_video(pg)
                if pv:
                    _add(pv, True)
                    added_page = True
                blocks = pg.get("blocks") or []
                if not added_page and isinstance(blocks, list):
                    # Pass 1: Look for ANY video block on this slide first (so cover thumbnail blocks don't shadow it)
                    for blk in blocks:
                        if not isinstance(blk, dict):
                            continue
                        bv = _extract_slide_video(blk)
                        if bv:
                            _add(bv, True)
                            added_page = True
                            break
                    # Pass 2: No video on this slide -> extract image block
                    if not added_page:
                        for blk in blocks:
                            if not isinstance(blk, dict):
                                continue
                            bimg = blk.get("image") if isinstance(blk.get("image"), dict) else blk
                            bi = _pick_best_pinterest_image(bimg)
                            if bi:
                                _add(bi, False)
                                added_page = True
                                break
                if not added_page:
                    pimg = pg.get("image") if isinstance(pg.get("image"), dict) else pg
                    pi = _pick_best_pinterest_image(pimg)
                    if pi:
                        _add(pi, False)

    # 3. Single video pin
    if not items:
        vurl = _extract_slide_video(pin)
        if vurl:
            _add(vurl, True)

    # 4. Single image pin
    if not items:
        iurl = _pick_best_pinterest_image(pin)
        if iurl:
            _add(iurl, False)

    return items, caption


def _find_target_pin_dict(obj, target_pin_id: str | None) -> dict | None:
    """Locate the exact target Pinterest Pin object inside Relay / PWS JSON."""
    if isinstance(obj, dict):
        # Fast path: Relay `v3GetPinQueryv2.data` / `v3GetPinQuery.data`
        for rk in ("v3GetPinQueryv2", "v3GetPinQuery"):
            sub = obj.get(rk)
            if isinstance(sub, dict) and isinstance(sub.get("data"), dict):
                pin_d = sub["data"]
                pid = str(pin_d.get("entityId") or pin_d.get("id") or "")
                if not target_pin_id or not pid or pid == target_pin_id:
                    return pin_d
        # Classic PWS `initialReduxState.pins[pin_id]`
        pins_map = obj.get("pins")
        if isinstance(pins_map, dict) and target_pin_id and isinstance(pins_map.get(target_pin_id), dict):
            return pins_map[target_pin_id]
        # Direct pin dict match by ID + media keys
        pid = str(obj.get("entityId") or obj.get("id") or "")
        if target_pin_id and pid == target_pin_id and any(
            k in obj for k in ("carouselData", "carousel_data", "storyPinData", "story_pin_data", "images_orig", "images", "videos")
        ):
            return obj
        for v in obj.values():
            found = _find_target_pin_dict(v, target_pin_id)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for el in obj:
            found = _find_target_pin_dict(el, target_pin_id)
            if found is not None:
                return found
    return None


def _extract_pinterest_pin_media(page_html: str, target_pin_id: str | None = None) -> tuple[list[tuple[str, bool]], str]:
    """Parse Pinterest HTML Relay / __PWS_DATA__ JSON to extract ALL carousel/story slides
    or exact single-pin media, never picking unrelated recommended pins."""
    if not page_html:
        return [], ""

    decoder = json.JSONDecoder()
    candidates: list[dict] = []

    # 1. Relay completed-request scripts (modern Pinterest)
    for m in re.finditer(r"<script[^>]*data-relay-completed-request[^>]*>(.*?)</script>", page_html, re.DOTALL | re.IGNORECASE):
        body = m.group(1)
        if "v3GetPinQuery" not in body and (not target_pin_id or target_pin_id not in body):
            continue
        pos = body.find('{"data":')
        if pos != -1:
            try:
                obj, _ = decoder.raw_decode(body[pos:])
                pin_d = _find_target_pin_dict(obj, target_pin_id)
                if pin_d:
                    candidates.append(pin_d)
            except Exception:
                pass

    # 2. Classic `<script type="application/json">` (__PWS_DATA__ etc.)
    if not candidates:
        for m in re.finditer(r'<script[^>]*type=["\']application/json["\'][^>]*>(.*?)</script>', page_html, re.DOTALL | re.IGNORECASE):
            body = m.group(1).strip()
            if not body.startswith("{"):
                continue
            if target_pin_id and target_pin_id not in body and "carousel" not in body.lower():
                continue
            try:
                obj = json.loads(body)
                pin_d = _find_target_pin_dict(obj, target_pin_id)
                if pin_d:
                    candidates.append(pin_d)
            except Exception:
                pass

    # Prefer candidate with carousel/story data if multiple matched
    best_items: list[tuple[str, bool]] = []
    best_cap = ""
    for pin_d in candidates:
        items, cap = _extract_media_from_pin_dict(pin_d)
        if len(items) > len(best_items):
            best_items, best_cap = items, cap
        elif not best_cap and cap:
            best_cap = cap

    if best_items:
        return best_items, best_cap

    # 3. Safe OG fallback (strictly og:video / og:image for the pin itself, never scanning random page pinimg URLs)
    og_t = re.search(r'property=["\']og:title["\']\s+content=["\']([^"\']+)["\']', page_html, re.IGNORECASE)
    og_d = re.search(r'property=["\']og:description["\']\s+content=["\']([^"\']+)["\']', page_html, re.IGNORECASE)
    t_s = html.unescape(og_t.group(1)).strip() if og_t else ""
    d_s = html.unescape(og_d.group(1)).strip() if og_d else ""
    cap = best_cap or (f"{t_s}\n{d_s}".strip() if (t_s and d_s and d_s not in t_s) else (t_s or d_s))
    og_v = re.search(r'property=["\']og:video(?::secure_url)?["\']\s+content=["\']([^"\']+)["\']', page_html, re.IGNORECASE)
    if og_v:
        return [(html.unescape(og_v.group(1)), True)], cap
    og_i = re.search(r'property=["\']og:image["\']\s+content=["\']([^"\']+)["\']', page_html, re.IGNORECASE)
    if og_i:
        return [(html.unescape(og_i.group(1)), False)], cap
    return [], cap


def download_pinterest_media(url: str) -> dict | None:
    """Download Pinterest single image, video, or multi-slide carousel/idea pin + caption
    (supports `pin.it` shortlinks)."""
    request_dir = os.path.join(INSTAGRAM_DL_DIR, f"pin_{uuid.uuid4().hex[:10]}")
    os.makedirs(request_dir, exist_ok=True)
    files = []
    caption = ""

    # Resolve pin.it shortlinks & fetch pin HTML with realistic desktop headers
    final_url = url
    page = ""
    try:
        r_head = HTTP.get(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                              "(KHTML, like Gecko) Chrome/128.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
            },
            timeout=15,
            allow_redirects=True,
        )
        if r_head.url:
            final_url = r_head.url
        page = r_head.text if r_head.status_code == 200 else ""
    except Exception:
        page = ""

    pin_id_m = re.search(r"/pin/(\d+)", final_url)
    target_pin_id = pin_id_m.group(1) if pin_id_m else None

    # Path 1: Structured Relay / PWS JSON extraction (accurately extracts multi-slide
    # carousels & idea pins in order, plus exact single-pin originals)
    if page:
        parsed_items, parsed_cap = _extract_pinterest_pin_media(page, target_pin_id=target_pin_id)
        if parsed_cap:
            caption = parsed_cap
        for idx, (murl, is_v) in enumerate(parsed_items[:10]):
            ext = "mp4" if is_v else "jpg"
            dest = os.path.join(request_dir, f"pin_{idx}.{ext}")
            ok_dl = (
                _download_pinterest_video(murl, dest)
                if is_v
                else _download_url_to_file(murl, dest, headers={"Referer": "https://www.pinterest.com/"})
            )
            if ok_dl:
                files.append({"path": dest, "is_video": is_v})

    # Path 2: yt-dlp fallback (handles HLS video pins that don't expose direct MP4s)
    if not files:
        try:
            outtmpl = os.path.join(request_dir, "pin_vid.%(ext)s")
            opts = {
                "quiet": True, "no_warnings": True, "noprogress": True,
                "outtmpl": outtmpl, "socket_timeout": 25,
                "max_filesize": TELEGRAM_UPLOAD_MAX_BYTES,
            }
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(final_url, download=True)
            if isinstance(info, dict) and not caption:
                caption = (info.get("description") or info.get("title") or "").strip()
            for fn in sorted(os.listdir(request_dir)):
                fp = os.path.join(request_dir, fn)
                if os.path.isfile(fp) and os.path.getsize(fp) > 500:
                    files.append({"path": fp, "is_video": not fn.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))})
        except Exception:
            log.debug("Pinterest yt-dlp fallback failed for %s", final_url[:80])

    if not files:
        shutil.rmtree(request_dir, ignore_errors=True)
        return None
    return {"files": files, "caption": caption[:1024], "outdir": request_dir}

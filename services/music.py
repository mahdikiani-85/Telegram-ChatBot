"""Song Search & Audio Downloader (`آهنگ X از Y`, `اهنگ X`, `/song`, `/music`, Spotify tracks).

Precision original-track 3-tier FadeHost-resilient music engine:
0. Canonical metadata anchor via Deezer public API (exact artist, title, studio
   duration, and high-res official album cover) — lets us reject slowed/sped-up
   edits, beats, remixes, covers, and loops accurately.
1. SoundCloud (`scsearch10:` via `yt-dlp`) — great Persian & indie catalog,
   strictly rejects Go+ 30s previews AND derivative remixes/beats/instrumentals
   unless the user explicitly asked for them; falls through if no clean original
   track scores >= 15.
2. YouTube (`ytsearch8:` via `_youtube_ydl`) — supports valid `cookies/youtube.txt`
   + 2026 IPv4 client ladder (`visionos`, `android_vr`, `android`, `ios`, `tv_simply`,
   `default`), prioritizing official `- Topic` / `VEVO` / `Official Audio` masters.
3. Public Invidious API search + direct audio download — escape hatch when
   datacenter IP ranges are hard-blocked by YouTube.

Returns ready-to-send metadata + thumbnail bytes for `bot.send_audio`.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import uuid

import yt_dlp

from config import YOUTUBE_COOKIES_FILE, YOUTUBE_DL_DIR
from infra import HTTP

log = logging.getLogger("L-bot")

_SONG_CMD_RE = re.compile(
    r"^(?:(?:دانلود|پیدا\s*کن|بفرست|پخش)\s+)?"
    r"(?:آهنگ|اهنگ|موزیک|ترانه|song|music)\s+(.+)$",
    re.IGNORECASE,
)

# Phrases that indicate ordinary conversation ABOUT a song rather than a download request
_SONG_CHAT_REJECT_RE = re.compile(
    r"(خیلی\s*(قشنگ|خوب|بد|عالی)|چطوره|نظرت|به\s*نظرت|کی\s*خونده|مال\s*کیه|"
    r"معنی|ترجمه|متن\s*(آهنگ|اهنگ)|لیریکس|lyrics|توضیح|تاریخچه|چند\s*ساله|کدوم\s*آلبوم)",
    re.IGNORECASE,
)

# Derivative / non-original track patterns, grouped by intent category so if a user
# EXPLICITLY asks for e.g. "ریمیکس" or "بیت" or "اجرای زنده", that category is allowed!
_DERIVATIVE_CATEGORIES: tuple[tuple[str, re.Pattern, re.Pattern], ...] = (
    (
        "remix",
        re.compile(
            r"(?:\b(?:remix|rmx|rework|bootleg|flip|mashup|megamix|mixtape|dj\s*mix|remake|"
            r"hardstyle|techno\s*mix|club\s*mix|vip\s*mix|extended\s*mix|house\s*mix|phonk|"
            r"lofi|lo-fi|lo\s+fi)\b|(?<!radio\s)\bedit\b|"
            r"رمیکس|ریمیکس|میشاپ|میکس\s*دی\s*جی|ریمیک)",
            re.IGNORECASE,
        ),
        re.compile(r"(?:\b(?:remix|rmx|mashup|bootleg|lofi|lo-fi|phonk|dj|mix|edit|extended)\b|رمیکس|ریمیکس|میکس|میشاپ|لوفای)", re.IGNORECASE),
    ),
    (
        "instrumental",
        re.compile(
            r"(?:\b(?:instrumental|type\s*beat|free\s*beat|beat|karaoke|backing\s*track|"
            r"acapella|a\s*capella|vocals?\s*only|no\s*vocals?|minus\s*one|prod\.?\s*by)\b|"
            r"\binst\.(?:\s|$)|بی\s*کلام|بیکلام|بیت|کارائوکه|آکاپلا|پلی\s*بک)",
            re.IGNORECASE,
        ),
        re.compile(r"(?:\b(?:instrumental|beat|karaoke|acapella|backing)\b|بی\s*کلام|بیکلام|بیت|کارائوکه|آکاپلا)", re.IGNORECASE),
    ),
    (
        "speed_fx",
        re.compile(
            r"(?:\b(?:slowed|reverb|reverbed|sped\s*up|speed\s*up|nightcore|8d|16d|bass\s*boosted|"
            r"pitched|chipmunk)\b|اسلو|تند\s*شده|ریورب|بیس\s*دار)",
            re.IGNORECASE,
        ),
        re.compile(r"(?:\b(?:slowed|reverb|sped\s*up|speed\s*up|nightcore|8d|bass)\b|اسلو|تند\s*شده|ریورب)", re.IGNORECASE),
    ),
    (
        "cover_live",
        re.compile(
            r"(?:\b(?:cover|tribute|piano\s*version|guitar\s*version|violin\s*version|acoustic|"
            r"unplugged|live\s*(?:at|in|from|performance|session|concert|version)|concert|"
            r"reaction|reacts|tutorial|lesson|how\s*to\s*play|teaser|trailer|snippet|demo|"
            r"ringtone|1\s*hour|10\s*hours|full\s*album|podcast|interview|loop)\b|"
            r"کاور|اجرای\s*زنده|لایو|کنسرت|آنپلاگد|آکوستیک|تیزر|دمو|زنگ\s*خور|آموزش|پادکست|تقلید)",
            re.IGNORECASE,
        ),
        re.compile(r"(?:\b(?:cover|acoustic|unplugged|live|concert|piano|guitar|demo)\b|کاور|اجرای\s*زنده|لایو|کنسرت|آنپلاگد|آکوستیک|پیانو|گیتار)", re.IGNORECASE),
    ),
)

_MASHUP_X_RE = re.compile(r"\s+[x×]\s+", re.IGNORECASE)
_PERSIAN_CHAR_RE = re.compile(r"[\u0600-\u06FF]")


def _norm_music_text(text: str) -> str:
    """Normalize Persian/Arabic/Latin music titles for fair token matching."""
    s = str(text or "").lower()
    s = s.replace("\u200c", " ").replace("\u0640", "")  # strip ZWNJ & tatweel (عقیلـی -> عقیلی)
    s = s.replace("ي", "ی").replace("ك", "ک").replace("ة", "ه").replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    s = re.sub(r"[^\w\u0600-\u06FF\s]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _has_unwanted_derivative(title: str, uploader: str = "", query: str = "") -> bool:
    """True if candidate looks like a remix, beat, instrumental, slowed/sped-up edit,
    cover, live recording, or mashup that the user did NOT ask for."""
    q_norm = _norm_music_text(query)
    t_raw = str(title or "")
    u_raw = str(uploader or "")
    combined = f"{t_raw} {u_raw}"

    for _cat, cand_re, user_re in _DERIVATIVE_CATEGORIES:
        if user_re.search(query or "") or user_re.search(q_norm):
            continue
        if cand_re.search(t_raw):
            return True
        # Also catch beat-maker / remix-only uploaders like "Prod. By X" or "DJ X Remixes"
        if _cat in ("remix", "instrumental") and re.search(
            r"\b(?:type\s*beat|beats|remixes|karaoke|instrumental|prod\.?\s*by)\b", u_raw, re.IGNORECASE
        ):
            return True

    # Catch mashups like "BLINDING LIGHTS x FLASHING LIGHTS" when user didn't write " x "
    if _MASHUP_X_RE.search(t_raw) and not _MASHUP_X_RE.search(query or ""):
        # Allow legitimate artist collaborations only if "feat" or query contains both parts
        if "feat" not in t_raw.lower() and "ft." not in t_raw.lower():
            return True
    return False


def _user_wants_long_audio(query: str) -> bool:
    return bool(re.search(r"(?:\b(?:mix|mixtape|concert|live|album|set|podcast|hour)\b|میکس|کنسرت|آلبوم|پادکست)", query or "", re.IGNORECASE))


def _lookup_canonical_track(clean_q: str) -> dict | None:
    """Query Deezer's free public API for canonical studio metadata (exact title,
    artist, studio duration in seconds, and official album cover). Never raises."""
    if not clean_q or len(clean_q) < 2:
        return None
    try:
        r = HTTP.get(
            "https://api.deezer.com/search",
            params={"q": clean_q, "limit": 6},
            headers={"User-Agent": "L-Bot/1.0", "Accept": "application/json"},
            timeout=4,
        )
        if r.status_code != 200:
            return None
        rows = (r.json() or {}).get("data") or []
        if not isinstance(rows, list) or not rows:
            return None
        q_tokens = [t for t in _norm_music_text(clean_q).split() if len(t) >= 2]
        best_hit = None
        best_score = -999.0
        for row in rows:
            if not isinstance(row, dict):
                continue
            title = str(row.get("title") or "").strip()
            artist = str((row.get("artist") or {}).get("name") or "").strip()
            dur = int(row.get("duration") or 0)
            if not title or dur < 45 or dur > 720:
                continue
            sc = 0.0
            if _has_unwanted_derivative(title, artist, clean_q):
                sc -= 200.0
            hay = _norm_music_text(f"{title} {artist}")
            if q_tokens:
                matched = sum(1 for t in q_tokens if t in hay)
                if matched == 0:
                    continue
                sc += (matched / len(q_tokens)) * 60.0
            rank = int(row.get("rank") or 0)
            if rank > 100_000:
                sc += 15.0
            if sc > best_score:
                best_score = sc
                alb = row.get("album") or {}
                best_hit = {
                    "title": title,
                    "artist": artist,
                    "duration": dur,
                    "cover_url": str(alb.get("cover_xl") or alb.get("cover_big") or alb.get("cover_medium") or ""),
                }
        if best_hit and best_score >= 25.0:
            log.info(
                "Canonical track matched for %r -> %s - %s (%ds)",
                clean_q, best_hit["artist"], best_hit["title"], best_hit["duration"],
            )
            return best_hit
    except Exception:
        log.debug("Canonical Deezer lookup skipped for %r", clean_q, exc_info=True)
    return None


def parse_song_query(text: str) -> str | None:
    """Parse natural Persian/English song download queries.

    Examples:
      - `آهنگ خلیج فارس از ابی` -> `خلیج فارس ابی`
      - `اهنگ blinding lights` -> `blinding lights`
      - `دانلود آهنگ شادمهر عقیلی تقدیر` -> `شادمهر عقیلی تقدیر`
    Returns normalized search query string, or None if not a song request.
    """
    if not text:
        return None
    s = str(text).strip()
    if not s or len(s) > 100 or "\n" in s or s.startswith("/"):
        return None
    s_norm = s.replace("\u200c", " ").replace("ي", "ی").replace("ك", "ک")
    m = _SONG_CMD_RE.match(s_norm)
    if not m:
        return None
    body = m.group(1).strip()
    body = re.sub(r"\s+(?:رو\s+)?(?:دانلود\s*کن|بفرست|بده|پیدا\s*کن)\s*$", "", body).strip()
    body = re.sub(r"[?؟!]+$", "", body).strip()
    if not body or len(body) < 2 or len(body) > 80:
        return None
    if _SONG_CHAT_REJECT_RE.search(body):
        return None
    # Clean connectors like "از" / "by" / "-" so search engines match cleanly
    cleaned = re.sub(r"\s+(?:از|by)\s+", " ", body, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or None


def _score_candidate(entry: dict, query: str = "", canonical: dict | None = None) -> float:
    """Rank search candidates strictly: favor official full-length studio masters
    matching the query & canonical duration, while heavily disqualifying remixes,
    beats, instrumentals, covers, slowed/sped-up edits, and 30s Go+ previews."""
    dur = int(entry.get("duration") or entry.get("lengthSeconds") or 0)
    max_dur = 1800 if _user_wants_long_audio(query) else 600
    if dur and (dur < 45 or dur > max_dur):
        return -1000.0

    raw_title = str(entry.get("title") or "")
    raw_uploader = str(entry.get("uploader") or entry.get("channel") or entry.get("author") or "")
    title = raw_title.lower()
    uploader = raw_uploader.lower()

    score = 0.0
    if 90 <= dur <= 420:
        score += 25.0
    elif 45 <= dur <= 600:
        score += 10.0

    # Strict anti-derivative rejection (remixes, beats, instrumentals, slowed, covers, mashups)
    if _has_unwanted_derivative(raw_title, raw_uploader, query):
        score -= 260.0

    # Official / original master signals
    if uploader.endswith("- topic") or " - topic" in uploader:
        score += 55.0
    elif "vevo" in uploader:
        score += 40.0
    if "official audio" in title or "official lyric" in title:
        score += 35.0
    elif "official music video" in title or "official video" in title:
        score += 22.0
    elif "official" in title or "audio" in title or "lyric" in title:
        score += 14.0

    # Canonical duration & artist/title alignment (from Deezer)
    if canonical:
        c_dur = int(canonical.get("duration") or 0)
        if dur and c_dur:
            diff = abs(dur - c_dur)
            if diff <= 12:
                score += 55.0
            elif diff <= 25:
                score += 25.0
            elif diff > 45:
                score -= 75.0
        c_artist = _norm_music_text(canonical.get("artist") or "")
        c_title = _norm_music_text(canonical.get("title") or "")
        up_norm = _norm_music_text(raw_uploader)
        ti_norm = _norm_music_text(raw_title)
        if c_artist and c_artist in up_norm:
            score += 35.0
        if c_title and c_title in ti_norm:
            score += 30.0

    # Query token coverage (normalized for Persian ي/ك/tatweel/ZWNJ)
    if query:
        tokens = [t for t in _norm_music_text(query).split() if len(t) >= 2]
        hay = _norm_music_text(f"{raw_title} {raw_uploader}")
        if tokens:
            matched = sum(1 for t in tokens if t in hay)
            ratio = matched / len(tokens)
            score += matched * 14.0
            if ratio == 1.0:
                score += 25.0
            elif ratio < 0.5:
                score -= 70.0
            elif len(tokens) >= 2 and matched < len(tokens):
                # Missing a key token (e.g. wrong song by same artist: "شادمهر عقیلی ستاره" vs "شادمهر عقیلی تقدیر")
                score -= 35.0

    views = entry.get("view_count") or entry.get("viewCount") or entry.get("playback_count") or 0
    if views > 1_000_000:
        score += 16.0
    elif views > 100_000:
        score += 10.0
    elif views > 10_000:
        score += 5.0
    return score


def _fetch_thumbnail_bytes(url: str) -> bytes | None:
    if not url:
        return None
    try:
        r = HTTP.get(url, timeout=10)
        if r.status_code == 200 and 500 < len(r.content) < 5_000_000:
            return r.content
    except Exception:
        pass
    return None


def _clear_dir(path: str):
    for fn in os.listdir(path):
        try:
            os.remove(os.path.join(path, fn))
        except OSError:
            pass


def _find_downloaded_file(request_dir: str, dl_info: dict | None = None) -> str | None:
    req_dl = (dl_info.get("requested_downloads") or [None])[0] if isinstance(dl_info, dict) else None
    if req_dl and req_dl.get("filepath") and os.path.isfile(req_dl["filepath"]):
        if os.path.getsize(req_dl["filepath"]) > 1024:
            return req_dl["filepath"]
    for fn in os.listdir(request_dir):
        fp = os.path.join(request_dir, fn)
        if os.path.isfile(fp) and os.path.getsize(fp) > 1024:
            return fp
    return None


def _search_and_download_soundcloud(
    clean_q: str,
    request_dir: str,
    ffmpeg_path: str | None,
    canonical: dict | None = None,
) -> dict | None:
    """Tier 1: Search & download full ORIGINAL audio track from SoundCloud.
    Strictly skips Go+ 30s previews AND rejects remixes/beats/instrumentals
    (score < 15) so international tracks cleanly fall through to YouTube/Invidious."""
    try:
        search_opts = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "noplaylist": True,
            "extract_flat": "in_playlist",
            "socket_timeout": 20,
        }
        with yt_dlp.YoutubeDL(search_opts) as ydl:
            info = ydl.extract_info(f"scsearch10:{clean_q}", download=False)
        entries = [
            e for e in (info.get("entries") or [])
            if isinstance(e, dict) and (e.get("url") or e.get("webpage_url"))
        ] if isinstance(info, dict) else []

        scored = []
        for e in entries:
            sc = _score_candidate(e, clean_q, canonical=canonical)
            if sc >= 15.0:
                scored.append((sc, e))
        if not scored:
            log.info("SoundCloud had no clean non-derivative original track for %r — falling through to YouTube", clean_q)
            return None
        scored.sort(key=lambda pair: pair[0], reverse=True)

        outtmpl = os.path.join(request_dir, "track.%(ext)s")
        for _sc, cand in scored[:3]:
            target_url = cand.get("webpage_url") or cand.get("url")
            if not target_url:
                continue
            _clear_dir(request_dir)
            dl_opts = {
                "quiet": True,
                "no_warnings": True,
                "noprogress": True,
                "noplaylist": True,
                "format": "http_mp3_1_0/bestaudio[protocol^=http][ext=mp3]/bestaudio/best",
                "concurrent_fragment_downloads": 6,
                "outtmpl": outtmpl,
                "socket_timeout": 30,
            }
            if ffmpeg_path:
                dl_opts["ffmpeg_location"] = ffmpeg_path
                dl_opts["postprocessors"] = [
                    {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}
                ]
            try:
                with yt_dlp.YoutubeDL(dl_opts) as ydl:
                    dl_info = ydl.extract_info(target_url, download=True)
                fpath = _find_downloaded_file(request_dir, dl_info)
                if fpath:
                    real_dur = int((dl_info.get("duration") if isinstance(dl_info, dict) else None) or cand.get("duration") or 0) or None
                    if real_dur and real_dur < 45:
                        log.info("SoundCloud candidate was a Go+ preview (%ds) — skipping", real_dur)
                        continue
                    raw_title = (
                        (dl_info.get("title") if isinstance(dl_info, dict) else None)
                        or cand.get("title")
                        or clean_q
                    ).strip()
                    raw_artist = (
                        (dl_info.get("uploader") if isinstance(dl_info, dict) else None)
                        or cand.get("uploader")
                        or ""
                    ).strip()
                    if _has_unwanted_derivative(raw_title, raw_artist, clean_q):
                        log.info("SoundCloud resolved title is derivative (%r) — skipping", raw_title[:60])
                        continue
                    thumb_url = (
                        (dl_info.get("thumbnail") if isinstance(dl_info, dict) else None)
                        or cand.get("thumbnail")
                        or (canonical.get("cover_url") if canonical else "")
                        or ""
                    )
                    log.info("Song downloaded via SoundCloud for %r: %s", clean_q, raw_title[:60])
                    return {
                        "path": fpath,
                        "title": raw_title,
                        "performer": raw_artist,
                        "duration": real_dur,
                        "thumb_url": thumb_url,
                        "source_url": (dl_info.get("webpage_url") if isinstance(dl_info, dict) else None) or target_url,
                    }
            except Exception as e:
                log.debug("SoundCloud candidate download failed for %s: %s", target_url, str(e)[:150])
    except Exception as e:
        log.debug("SoundCloud song search failed for %r: %s", clean_q, str(e)[:180])
    return None


def _build_youtube_music_query(clean_q: str, canonical: dict | None = None) -> str:
    """Build a crisp YouTube search query targeting the original official audio."""
    wants_deriv = any(
        user_re.search(clean_q) for _, _, user_re in _DERIVATIVE_CATEGORIES
    )
    if canonical and not wants_deriv:
        return f"{canonical['artist']} {canonical['title']} official audio"
    if not wants_deriv and not _PERSIAN_CHAR_RE.search(clean_q):
        return f"{clean_q} official audio"
    return clean_q


def _search_and_download_youtube(
    clean_q: str,
    request_dir: str,
    ffmpeg_path: str | None,
    canonical: dict | None = None,
) -> dict | None:
    """Tier 2: Search & download original studio audio from YouTube using cookies
    (when valid) + the 2026 IPv4 multi-client ladder."""
    from services.media import _youtube_ydl

    has_cookies = bool(YOUTUBE_COOKIES_FILE and os.path.isfile(YOUTUBE_COOKIES_FILE))
    mode_ladder: list[tuple[bool, str]] = []
    if has_cookies:
        mode_ladder.extend([(True, "default"), (True, "tv"), (True, "mweb")])
    mode_ladder.extend([
        (False, "visionos"), (False, "android_vr"), (False, "android"),
        (False, "ios"), (False, "tv_simply"), (False, "default"),
    ])

    yt_query = _build_youtube_music_query(clean_q, canonical)
    picked_entry = None
    working_mode = mode_ladder[0]
    cookies_bad = False

    for use_ck, pclient in mode_ladder:
        if use_ck and cookies_bad:
            continue
        try:
            extra = {"extract_flat": "in_playlist", "noplaylist": True}
            with _youtube_ydl(use_cookies=use_ck, player_client=pclient, extra_opts=extra) as (ydl, tracker):
                info = ydl.extract_info(f"ytsearch8:{yt_query}", download=False)
                if tracker.cookies_invalid:
                    cookies_bad = True
            entries = [
                e for e in (info.get("entries") or [])
                if isinstance(e, dict) and (e.get("webpage_url") or e.get("url") or e.get("id"))
            ] if isinstance(info, dict) else []
            if entries:
                scored = sorted(
                    entries,
                    key=lambda e: _score_candidate(e, clean_q, canonical=canonical),
                    reverse=True,
                )
                picked_entry = scored[0]
                if _score_candidate(picked_entry, clean_q, canonical=canonical) <= -500:
                    picked_entry = entries[0]
                working_mode = (use_ck, pclient)
                break
        except Exception as e:
            log.debug("YouTube song search failed (ck=%s client=%s) for %r: %s", use_ck, pclient, yt_query, str(e)[:180])

    if not picked_entry:
        return None

    target_url = picked_entry.get("webpage_url") or picked_entry.get("url")
    if target_url and not str(target_url).startswith("http"):
        target_url = f"https://www.youtube.com/watch?v={target_url}"
    elif not target_url and picked_entry.get("id"):
        target_url = f"https://www.youtube.com/watch?v={picked_entry['id']}"
    if not target_url:
        return None

    outtmpl = os.path.join(request_dir, "track.%(ext)s")
    dl_modes = [working_mode] + [m for m in mode_ladder if m != working_mode]

    for use_ck, pclient in dl_modes:
        if use_ck and cookies_bad:
            continue
        _clear_dir(request_dir)
        extra = {
            "format": "bestaudio[ext=m4a]/bestaudio/best",
            "outtmpl": outtmpl,
            "noplaylist": True,
        }
        if ffmpeg_path:
            extra["ffmpeg_location"] = ffmpeg_path
            extra["postprocessors"] = [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}
            ]
        try:
            with _youtube_ydl(use_cookies=use_ck, player_client=pclient, extra_opts=extra) as (ydl, tracker):
                dl_info = ydl.extract_info(target_url, download=True)
                if tracker.cookies_invalid:
                    cookies_bad = True
            fpath = _find_downloaded_file(request_dir, dl_info)
            if fpath:
                meta = dl_info if isinstance(dl_info, dict) else picked_entry
                raw_title = (meta.get("track") or meta.get("title") or picked_entry.get("title") or clean_q).strip()
                raw_artist = (meta.get("artist") or meta.get("uploader") or meta.get("channel") or picked_entry.get("uploader") or "").strip()
                if raw_artist.endswith(" - Topic"):
                    raw_artist = raw_artist[:-len(" - Topic")].strip()
                duration = int(meta.get("duration") or picked_entry.get("duration") or 0) or None
                thumb_url = (
                    (canonical.get("cover_url") if canonical else "")
                    or meta.get("thumbnail")
                    or picked_entry.get("thumbnail")
                    or ""
                )
                return {
                    "path": fpath,
                    "title": canonical["title"] if (canonical and not _has_unwanted_derivative(raw_title, raw_artist, clean_q)) else raw_title,
                    "performer": canonical["artist"] if (canonical and not raw_artist) else raw_artist,
                    "duration": duration,
                    "thumb_url": thumb_url,
                    "source_url": target_url,
                }
        except Exception as e:
            log.debug("YouTube song download failed (ck=%s client=%s) for %s: %s", use_ck, pclient, target_url, str(e)[:180])
    return None


def _search_and_download_invidious(
    clean_q: str,
    request_dir: str,
    ffmpeg_path: str | None,
    canonical: dict | None = None,
) -> dict | None:
    """Tier 3: Search & download original audio via public Invidious API."""
    from services.media import _download_url_to_file, _fetch_invidious_video_info, _get_invidious_instances

    inv_query = _build_youtube_music_query(clean_q, canonical)
    for base in _get_invidious_instances()[:4]:
        try:
            r = HTTP.get(
                f"{base}/api/v1/search",
                params={"q": inv_query, "type": "video"},
                headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
                timeout=8,
            )
            if r.status_code != 200:
                continue
            rows = r.json()
            if not isinstance(rows, list) or not rows:
                continue
            valid = [x for x in rows[:10] if isinstance(x, dict) and x.get("videoId")]
            if not valid:
                continue
            best = max(valid, key=lambda e: _score_candidate(e, clean_q, canonical=canonical))
            vid_id = str(best["videoId"])
            vinfo = _fetch_invidious_video_info(vid_id)
            if not vinfo:
                continue
            audio_fmts = [
                f for f in (vinfo.get("formats") or [])
                if (f.get("vcodec") or "none") == "none" and f.get("url")
            ]
            if not audio_fmts:
                continue
            best_audio = max(audio_fmts, key=lambda f: f.get("abr") or 0)
            _clear_dir(request_dir)
            raw_path = os.path.join(request_dir, "track_raw.m4a")
            if not _download_url_to_file(best_audio["url"], raw_path):
                continue
            final_path = raw_path
            if ffmpeg_path:
                mp3_path = os.path.join(request_dir, "track.mp3")
                subprocess.run(
                    [ffmpeg_path, "-y", "-i", raw_path, "-vn", "-b:a", "192k", mp3_path],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120, check=False,
                )
                if os.path.isfile(mp3_path) and os.path.getsize(mp3_path) > 1024:
                    final_path = mp3_path
            thumbs = best.get("videoThumbnails") or []
            thumb_url = (
                (canonical.get("cover_url") if canonical else "")
                or (thumbs[0].get("url") if (thumbs and isinstance(thumbs[0], dict)) else "")
            )
            raw_artist = (best.get("author") or "").strip()
            if raw_artist.endswith(" - Topic"):
                raw_artist = raw_artist[:-len(" - Topic")].strip()
            log.info("Song downloaded via Invidious for %r: %s", clean_q, (vinfo.get("title") or "")[:60])
            return {
                "path": final_path,
                "title": (vinfo.get("title") or best.get("title") or clean_q).strip(),
                "performer": raw_artist,
                "duration": int(best.get("lengthSeconds") or 0) or None,
                "thumb_url": thumb_url,
                "source_url": f"https://www.youtube.com/watch?v={vid_id}",
            }
        except Exception as e:
            log.debug("Invidious song fallback failed on %s: %s", base, str(e)[:150])
    return None


def search_and_download_song(query: str) -> dict | None:
    """Search for `query` and download the best matching ORIGINAL audio track.

    Order:
      0. Deezer canonical track anchor (title, artist, exact duration, cover art)
      1. SoundCloud (clean full-length originals only; rejects Go+ previews & remixes/beats)
      2. YouTube (cookies when valid + 2026 IPv4 client ladder, official audio priority)
      3. Public Invidious API fallback

    Returns `{path, title, performer, duration, thumb_bytes, source_url, outdir}` or None.
    Caller is responsible for `shutil.rmtree(res['outdir'], ignore_errors=True)`.
    """
    clean_q = (query or "").strip()
    if not clean_q:
        return None

    from services.media import _ffmpeg_location

    ffmpeg_path = _ffmpeg_location()
    request_dir = os.path.join(YOUTUBE_DL_DIR, f"song_{uuid.uuid4().hex[:10]}")
    os.makedirs(request_dir, exist_ok=True)

    canonical = _lookup_canonical_track(clean_q)
    res = None
    try:
        for tier_fn in (
            _search_and_download_soundcloud,
            _search_and_download_youtube,
            _search_and_download_invidious,
        ):
            try:
                res = tier_fn(clean_q, request_dir, ffmpeg_path, canonical=canonical)
            except TypeError:
                res = tier_fn(clean_q, request_dir, ffmpeg_path)
            if res and res.get("path") and os.path.isfile(res["path"]):
                break
            res = None
    except Exception as e:
        log.warning("Song search/download failed for %r: %s", clean_q, str(e)[:200])
        res = None

    if not res:
        shutil.rmtree(request_dir, ignore_errors=True)
        return None

    return {
        "path": res["path"],
        "title": (res.get("title") or clean_q)[:120],
        "performer": (res.get("performer") or "")[:80],
        "duration": res.get("duration"),
        "thumb_bytes": _fetch_thumbnail_bytes(res.get("thumb_url") or ""),
        "source_url": res.get("source_url") or "",
        "outdir": request_dir,
    }

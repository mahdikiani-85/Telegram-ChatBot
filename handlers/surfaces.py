import base64
from collections import deque
import hashlib
import io
import logging
import os
import re
import shutil
import threading
import time
import traceback
import uuid

from telebot import types

from ai import agnes, agnes_vision, llm_usage_context
from bots import (
    admin_notifier,
    bot,
    bot_light,
    get_bot_identity,
    get_bot_light_identity,
)
from config import (
    ADMIN_ID,
    OWNER_ID,
    TELEGRAM_FILE_BASE_URL,
    TELEGRAM_TOKEN,
    TELEGRAM_UPLOAD_MAX_BYTES,
    YOUTUBE_DL_DIR,
)
from db import repo
from handlers.shared import extract_text_from_message, is_admin
from infra import HTTP
from limits import rate_limiter
from metrics import METRICS
from services.media import (
    download_instagram_post,
    extract_instagram_urls,
)
from services.memory import (
    build_context,
    build_context_light,
    maybe_summarize,
)
from services.search import inject_search_context, maybe_web_search
from services import panel_settings as ps
from services.streaming import (
    _consume_active_request,
    _register_active_request,
    _safe_reply_to,
    begin_stream_session,
    escape_markdown,
    finalize_message,
    finalize_message_generic,
    finalize_stopped_message,
    rate_limited_reply,
    send_error_to_stream,
    stream_to_telegram,
    stream_to_telegram_generic,
)

log = logging.getLogger("L-bot")


# =========================
# Inline Mode — ask L (or Light) a question from ANY chat, even one the
# bot isn't a member of: @BotUsername your question
# =========================
# Design note: inline queries fire repeatedly as the person types (Telegram
# debounces client-side, but still much more often than one deliberate
# question). Calling the LLM on every keystroke would be slow and wasteful,
# so the FIRST response (inline_query) is instant and cheap — just a single
# placeholder result, no AI call. The real AI call only happens once the
# person actually TAPS that result, which Telegram reports via a separate
# chosen_inline_result update — and only then do we call the model and edit
# the already-sent message in place (editMessageText with inline_message_id)
# once the real answer is ready. No per-keystroke spam, no wasted API calls.
#
# This needs TWO things set up per bot in BotFather before it works at all:
#   1. /setinline           — turns inline mode on
#   2. /setinlinefeedback   — set to 100%, otherwise chosen_inline_result
#      updates (how we learn a question was actually asked) won't reliably
#      arrive, and the placeholder text will just sit there forever.
# The InlineKeyboardMarkup attached to the result below is also required —
# Telegram only includes inline_message_id in chosen_inline_result when the
# result had a keyboard attached; without it we'd have no way to edit it.
#
# Memory: since the bot isn't a member of the group, Telegram deliberately
# doesn't tell it which chat the question came from (privacy). So inline
# conversations are tracked per PERSON (`inline_<user_id>`), not per group,
# and are kept separate from that person's normal private-chat history with
# the bot — a distinct, portable "case file" that follows them across
# whatever group they ask from.
INLINE_ASK_MIN_LEN = 2

INLINE_PLACEHOLDER_TEXT = "🕵️ در حال بررسی سؤال\n\n«{q}»"

def _inline_ask_keyboard():
    markup = types.InlineKeyboardMarkup()
    markup.add(types.InlineKeyboardButton("🔄 سؤال بعدی", switch_inline_query_current_chat=""))
    return markup

def _feature_allows_surface(bot_instance, query_obj, feature, user_id=None, guest_query_id=None):
    """Feature gate for inline/guest surfaces (Stage 2B). Always answers
    (never hangs the client): disabled → empty inline answer / disabled
    text article for guest. Admins exempt. Returns True to proceed."""
    try:
        if user_id is None:
            user = getattr(query_obj, "from_user", None)
            user_id = getattr(user, "id", 0) or 0
        if is_admin(user_id):
            return True
        if ps.feature_enabled(feature):
            return True
        if feature == "inline":
            try:
                bot_instance.answer_inline_query(query_obj.id, [], cache_time=1, is_personal=True)
            except Exception:
                pass
        else:
            try:
                result = types.InlineQueryResultArticle(
                    id=hashlib.md5(str(guest_query_id).encode("utf-8")).hexdigest(),
                    title="⏸ Disabled",
                    input_message_content=types.InputTextMessageContent(
                        "⏸ This feature is temporarily disabled by the admins."),
                )
                bot_instance.answer_guest_query(guest_query_id, result)
            except Exception:
                pass
        return False
    except Exception:
        log.warning("surface feature gate failed; allowing (fail open)", exc_info=True)
        return True


def _handle_inline_query_generic(bot_instance, inline_query, persona_label):
    """Stage 1 — answer fast with a single placeholder result. No AI call
    happens here; only once the person actually taps it (stage 2)."""
    try:
        query_text = (inline_query.query or "").strip()
        if len(query_text) < INLINE_ASK_MIN_LEN:
            bot_instance.answer_inline_query(inline_query.id, [], cache_time=1, is_personal=True)
            return

        if not _feature_allows_surface(bot_instance, inline_query, "inline"):
            return

        result = types.InlineQueryResultArticle(
            id=hashlib.md5(query_text.encode("utf-8")).hexdigest(),
            title=f"🕵️ بپرس از {persona_label}: {query_text[:60]}",
            description="برای ارسال سؤال و دریافت پاسخ، اینجا رو بزن",
            input_message_content=types.InputTextMessageContent(
                INLINE_PLACEHOLDER_TEXT.format(q=escape_markdown(query_text[:300])),
                parse_mode="Markdown",
            ),
            reply_markup=_inline_ask_keyboard(),
        )
        bot_instance.answer_inline_query(inline_query.id, [result], cache_time=1, is_personal=True)
    except Exception:
        log.warning("Inline query handling failed", exc_info=True)
        try:
            bot_instance.answer_inline_query(inline_query.id, [], cache_time=1)
        except Exception:
            pass

def _handle_chosen_inline_result_generic(bot_instance, chosen, is_light):
    """Stage 2 — the person actually picked the result, so the placeholder
    text is now live in some chat we can't see or identify (Telegram
    withholds the target chat when the bot isn't a member, for privacy). We
    now do the real work — search if needed, ask the model, save to this
    person's inline memory — and edit that message in place via
    inline_message_id once the answer is ready."""
    inline_message_id = getattr(chosen, "inline_message_id", None)
    if not inline_message_id:
        log.info("chosen_inline_result had no inline_message_id — check /setinlinefeedback in BotFather.")
        return
    try:
        user_id = chosen.from_user.id if chosen.from_user else 0
        user_text = (chosen.query or "").strip()
        if not user_text:
            return

        if not is_admin(user_id):
            allowed, _scope = rate_limiter.allow("inline", user_id)
            if not allowed:
                try:
                    bot_instance.edit_message_text(
                        "🚫 تعداد سؤالات inline شما بیش از حد مجاز است. کمی صبر کنید.",
                        inline_message_id=inline_message_id,
                    )
                except Exception:
                    pass
                return

        memory_id = f"inline_{'light_' if is_light else ''}{user_id}"
        repo.save_message(memory_id, "user", f"[inline]: {user_text}")

        search_context = maybe_web_search(user_text)

        messages = build_context_light(memory_id) if is_light else build_context(memory_id)
        if messages and messages[-1]["role"] == "user":
            messages[-1]["content"] = inject_search_context(messages[-1]["content"], search_context)

        with llm_usage_context(user_id=user_id, feature="inline"):
            full_text = agnes.generate(messages)
        if not full_text or not full_text.strip():
            full_text = "دادهای برای تحلیل یافت نشد. دوباره تلاش کنید."

        repo.save_message(memory_id, "assistant", full_text)
        maybe_summarize(memory_id)
        METRICS["handled"] += 1

        from services.rich_format import build_input_rich_message, markdown_to_telegram_html

        edited_ok = False
        irm = build_input_rich_message(full_text)
        if irm is not None:
            try:
                bot_instance.edit_message_text(
                    inline_message_id=inline_message_id, rich_message=irm,
                )
                edited_ok = True
            except Exception:
                edited_ok = False

        if not edited_ok:
            rich_html = markdown_to_telegram_html(full_text)
            try:
                if len(rich_html) <= 4096:
                    bot_instance.edit_message_text(
                        rich_html, inline_message_id=inline_message_id,
                        parse_mode="HTML", disable_web_page_preview=True,
                    )
                else:
                    bot_instance.edit_message_text(full_text[:4096], inline_message_id=inline_message_id)
            except Exception:
                try:
                    bot_instance.edit_message_text(full_text[:4096], inline_message_id=inline_message_id)
                except Exception:
                    log.warning("Failed to edit inline message with final answer", exc_info=True)
    except Exception:
        log.error("Inline chosen-result handling failed", exc_info=True)
        try:
            bot_instance.edit_message_text(
                "❌ خطایی در پردازش سؤال رخ داد.", inline_message_id=inline_message_id,
            )
        except Exception:
            pass

bot.register_inline_handler(
    lambda q: _handle_inline_query_generic(bot, q, "L"), func=lambda q: True
)
bot.register_chosen_inline_handler(
    lambda r: _handle_chosen_inline_result_generic(bot, r, is_light=False), func=lambda r: True
)

if bot_light:
    bot_light.register_inline_handler(
        lambda q: _handle_inline_query_generic(bot_light, q, "لایت"), func=lambda q: True
    )
    bot_light.register_chosen_inline_handler(
        lambda r: _handle_chosen_inline_result_generic(bot_light, r, is_light=True), func=lambda r: True
    )

# =========================
# Guest Mode (Bot API 10.x) — answer @-mentions in groups the bot is NOT a
# member of. Requires pyTelegramBotAPI >= 4.36.0 (bumped in requirements.txt)
# and "Guest Mode" enabled per-bot in BotFather's MiniApp settings.
# =========================
# Telegram's contract here is different from inline mode: there is no
# follow-up event to defer work to (no chosen_inline_result equivalent) —
# the guest_message handler gets exactly ONE chance to call answerGuestQuery,
# so the whole pipeline (search + AI generation) has to run synchronously
# inside the handler before answering. Telegram also documents this as
# stateless per interaction / no chat history access; the small per-person
# memory below (`guest_<user_id>`) is our own addition on top of that — it
# follows the PERSON across whatever group they ask from, not the group
# itself (which the bot can't see anyway), same design as inline mode's
# memory, but kept in a separate namespace from it.
# Track Telegram file_unique_id for media uploaded in Guest Mode (Instagram
# downloads) so when a user later replies to that sent post, we recognize it
# as bot-delivered media and stay silent instead of feeding it to the LLM.
_GUEST_IG_MEDIA_LOCK = threading.Lock()
_GUEST_IG_MEDIA_ORDER = deque()
_GUEST_IG_MEDIA_UIDS = set()
_GUEST_IG_MEDIA_MAX = 2000

_DIGEST_HEADING_PREFIXES = ("پرونده خبری ", "Daily News Digest ")


def _media_file_unique_id(msg):
    """Extract Telegram's cross-chat file_unique_id from a media message, or None."""
    if not msg:
        return None
    video = getattr(msg, "video", None)
    if video and getattr(video, "file_unique_id", None):
        return video.file_unique_id
    photos = getattr(msg, "photo", None)
    if photos:
        uid = getattr(photos[-1], "file_unique_id", None)
        if uid:
            return uid
    animation = getattr(msg, "animation", None)
    if animation and getattr(animation, "file_unique_id", None):
        return animation.file_unique_id
    doc = getattr(msg, "document", None)
    if doc and getattr(doc, "file_unique_id", None):
        return doc.file_unique_id
    audio = getattr(msg, "audio", None)
    if audio and getattr(audio, "file_unique_id", None):
        return audio.file_unique_id
    return None


def _has_media_payload(msg):
    if not msg:
        return False
    return bool(
        getattr(msg, "video", None)
        or getattr(msg, "photo", None)
        or getattr(msg, "animation", None)
        or getattr(msg, "document", None)
        or getattr(msg, "audio", None)
    )


def _uid_hash_int(file_unique_id):
    return int.from_bytes(
        hashlib.blake2b(str(file_unique_id).encode("utf-8"), digest_size=7).digest(),
        "big",
    )


def _remember_guest_media(msg):
    """Persistently & in-memory remember a file_unique_id sent via Guest Mode."""
    uid = _media_file_unique_id(msg)
    if not uid:
        return
    with _GUEST_IG_MEDIA_LOCK:
        if uid not in _GUEST_IG_MEDIA_UIDS:
            _GUEST_IG_MEDIA_UIDS.add(uid)
            _GUEST_IG_MEDIA_ORDER.append(uid)
            while len(_GUEST_IG_MEDIA_ORDER) > _GUEST_IG_MEDIA_MAX:
                evicted = _GUEST_IG_MEDIA_ORDER.popleft()
                _GUEST_IG_MEDIA_UIDS.discard(evicted)
    try:
        repo.mark_bot_media_message("guest_uid", _uid_hash_int(uid), kind="guest_ig")
    except Exception:
        log.debug("Failed to persist guest_uid %s", uid, exc_info=True)


def is_guest_ig_media(msg):
    """True if `msg` carries media previously uploaded for a Guest Mode IG reply."""
    uid = _media_file_unique_id(msg)
    if not uid:
        return False
    with _GUEST_IG_MEDIA_LOCK:
        if uid in _GUEST_IG_MEDIA_UIDS:
            return True
    try:
        if repo.is_bot_media_message("guest_uid", _uid_hash_int(uid)):
            with _GUEST_IG_MEDIA_LOCK:
                _GUEST_IG_MEDIA_UIDS.add(uid)
                _GUEST_IG_MEDIA_ORDER.append(uid)
            return True
    except Exception:
        pass
    return False


def _is_reply_to_ignored_guest_msg(replied, my_bot_id):
    """True if a Guest Mode message is replying to a bot-delivered Instagram
    post (or Daily News Digest) and should be silently ignored."""
    if not replied:
        return False

    replied_chat_id = getattr(getattr(replied, "chat", None), "id", None)
    replied_msg_id = getattr(replied, "message_id", None)
    if replied_chat_id is not None and replied_msg_id is not None:
        try:
            if repo.is_bot_media_message(str(replied_chat_id), replied_msg_id):
                return True
        except Exception:
            pass

    from_id = getattr(getattr(replied, "from_user", None), "id", None)
    via_id = getattr(getattr(replied, "via_bot", None), "id", None)

    if _has_media_payload(replied):
        if is_guest_ig_media(replied):
            return True
        if my_bot_id and (from_id == my_bot_id or via_id == my_bot_id):
            return True

    replied_text = (getattr(replied, "text", None) or "").lstrip("* \n")
    if (
        my_bot_id
        and from_id == my_bot_id
        and replied_text.startswith(_DIGEST_HEADING_PREFIXES)
    ):
        return True

    if my_bot_id and from_id == my_bot_id:
        try:
            from handlers.chat import _NON_CHAT_BOT_PREFIXES, _has_non_chat_inline_keyboard

            if _has_non_chat_inline_keyboard(replied):
                return True
            norm_txt = re.sub(r"[\*_`]+", "", getattr(replied, "text", None) or "").lstrip()
            if norm_txt.startswith(_NON_CHAT_BOT_PREFIXES):
                return True
        except Exception:
            pass

    return False


def _strip_guest_bot_mention(text: str, is_light: bool = False) -> str:
    """Strip `@BotUsername` (and optional leading `L`/`ال`) from a Guest Mode message
    so utilities, commands, standalone links, and intent detectors parse cleanly."""
    s = (text or "").strip()
    if not s:
        return ""
    try:
        ident = get_bot_light_identity() if is_light else get_bot_identity()
        uname = (ident.get("username") or "").strip() if isinstance(ident, dict) else ""
        if uname:
            s = re.sub(rf"@{re.escape(uname)}\b", "", s, flags=re.IGNORECASE).strip()
    except Exception:
        pass
    # Also strip any leading @mention in case get_bot_identity wasn't warmed yet
    s = re.sub(r"^@[A-Za-z0-9_]{4,64}\s+", "", s).strip()
    s = re.sub(r"\s+@[A-Za-z0-9_]{4,64}$", "", s).strip()
    s = re.sub(r"^(?:L|l|ال)\s+", "", s).strip()
    return s


def _upload_media_for_guest(
    bot_instance,
    storage_chat_id,
    *,
    kind: str,
    path: str | None = None,
    data_bytes: bytes | None = None,
    filename: str | None = None,
    title: str | None = None,
    performer: str | None = None,
    duration: int | None = None,
    thumb_bytes: bytes | None = None,
):
    """Upload a local file or raw bytes (`photo` | `video` | `audio` | `document`)
    to `storage_chat_id` purely to obtain a reusable Telegram `file_id`, then
    immediately delete the throwaway message. Returns `file_id` or None."""
    if not storage_chat_id:
        return None
    msg = None
    fh = None
    try:
        if data_bytes is not None:
            buf = io.BytesIO(data_bytes)
            buf.name = filename or (
                "file.mp4" if kind == "video"
                else ("file.mp3" if kind == "audio"
                      else ("file.pdf" if kind == "document" else "image.png"))
            )
            payload = buf
        elif path and os.path.isfile(path):
            fh = open(path, "rb")
            payload = fh
        else:
            return None

        if kind == "video":
            msg = bot_instance.send_video(storage_chat_id, payload, supports_streaming=True)
            file_id = msg.video.file_id
        elif kind == "audio":
            kw = {"timeout": 120}
            if title:
                kw["title"] = str(title)[:64]
            if performer:
                kw["performer"] = str(performer)[:64]
            if duration:
                kw["duration"] = int(duration)
            if thumb_bytes:
                kw["thumbnail"] = thumb_bytes
            try:
                msg = bot_instance.send_audio(storage_chat_id, payload, **kw)
            except TypeError:
                kw.pop("thumbnail", None)
                if hasattr(payload, "seek"):
                    payload.seek(0)
                msg = bot_instance.send_audio(storage_chat_id, payload, **kw)
            file_id = msg.audio.file_id
        elif kind == "document":
            kw = {"timeout": 120}
            if filename:
                kw["visible_file_name"] = str(filename)[:120]
            try:
                msg = bot_instance.send_document(storage_chat_id, payload, **kw)
            except TypeError:
                kw.pop("visible_file_name", None)
                if hasattr(payload, "seek"):
                    payload.seek(0)
                msg = bot_instance.send_document(storage_chat_id, payload, **kw)
            file_id = msg.document.file_id
        else:
            msg = bot_instance.send_photo(storage_chat_id, payload)
            file_id = msg.photo[-1].file_id

        _remember_guest_media(msg)
        return file_id
    except Exception:
        log.warning("Failed to upload %s for Guest Mode file_id", kind, exc_info=True)
        return None
    finally:
        if fh is not None:
            try:
                fh.close()
            except Exception:
                pass
        if msg:
            try:
                bot_instance.delete_message(storage_chat_id, msg.message_id)
            except Exception:
                pass


def _upload_for_guest_reply(bot_instance, file_path, is_video, storage_chat_id):
    """Backward-compatible wrapper for uploading a local photo/video file for Guest Mode."""
    return _upload_media_for_guest(
        bot_instance,
        storage_chat_id,
        kind="video" if is_video else "photo",
        path=file_path,
    )


def _answer_guest_media_items(
    bot_instance,
    guest_query_id: str,
    uploaded: list[dict],
    caption: str | None = None,
    parse_mode: str | None = None,
) -> bool:
    """Deliver 1..10 pre-uploaded media items (`[{file_id, is_video}]`) in Guest Mode.
    - 1 item: native `InlineQueryResultCachedPhoto` / `InlineQueryResultCachedVideo`.
    - 2..10 items: attempts Bot API 10.x Rich Collage / Slideshow so ALL slides arrive
      in a single Guest Mode reply; falls back cleanly to item #1 if unsupported."""
    if not uploaded:
        return False

    res_id = hashlib.md5((guest_query_id + "_media").encode("utf-8")).hexdigest()
    clean_cap = (caption or "").strip()[:1024] or None

    if len(uploaded) > 1 and hasattr(types, "InputRichMessageContent") and hasattr(types, "InputRichMessage"):
        try:
            any_video = any(it.get("is_video") for it in uploaded)
            media_blocks = []
            for it in uploaded[:10]:
                if it.get("is_video"):
                    media_blocks.append(types.InputRichBlockVideo(video=types.InputMediaVideo(it["file_id"])))
                else:
                    media_blocks.append(types.InputRichBlockPhoto(photo=types.InputMediaPhoto(it["file_id"])))
            group_cls = types.InputRichBlockSlideshow if any_video else types.InputRichBlockCollage
            blocks = [group_cls(blocks=media_blocks)]
            if clean_cap:
                from services.rich_format import detect_is_rtl

                blocks.append(types.InputRichBlockParagraph(text=types.RichText(clean_cap)))
                is_rtl = detect_is_rtl(clean_cap)
            else:
                is_rtl = True
            irm = types.InputRichMessage(blocks=blocks, is_rtl=is_rtl)
            art = types.InlineQueryResultArticle(
                id=res_id,
                title="رسانه",
                input_message_content=types.InputRichMessageContent(rich_message=irm),
            )
            bot_instance.answer_guest_query(guest_query_id, art)
            return True
        except Exception:
            log.debug("Guest Rich collage/slideshow failed; falling back to first cached item", exc_info=True)

    first = uploaded[0]
    cap_single = clean_cap
    if len(uploaded) > 1:
        note = f"(۱ از {len(uploaded)} — فقط اولین مورد در این کلاینت نمایش داده شد)"
        cap_single = f"{cap_single}\n\n{note}"[:1024] if cap_single else note

    kw = {"caption": cap_single}
    if parse_mode and cap_single:
        kw["parse_mode"] = parse_mode

    try:
        if first.get("is_video"):
            res = types.InlineQueryResultCachedVideo(id=res_id, video_file_id=first["file_id"], title="ویدیو", **kw)
        else:
            res = types.InlineQueryResultCachedPhoto(id=res_id, photo_file_id=first["file_id"], **kw)
        bot_instance.answer_guest_query(guest_query_id, res)
        return True
    except Exception:
        if parse_mode:
            kw.pop("parse_mode", None)
            try:
                if first.get("is_video"):
                    res = types.InlineQueryResultCachedVideo(id=res_id, video_file_id=first["file_id"], title="ویدیو", **kw)
                else:
                    res = types.InlineQueryResultCachedPhoto(id=res_id, photo_file_id=first["file_id"], **kw)
                bot_instance.answer_guest_query(guest_query_id, res)
                return True
            except Exception:
                return False
        return False


def _pick_guest_youtube_option(options: dict) -> dict | None:
    """Pick the best YouTube format option suitable for one-shot Guest Mode (<= 48MB)."""
    if not options:
        return None
    cap_bytes = TELEGRAM_UPLOAD_MAX_BYTES
    # Prefer 720p -> 480p -> 360p -> any video within size cap -> smallest video -> audio
    for key in ("v720", "v480", "v360", "v1080", "v240"):
        opt = options.get(key)
        if opt and (not opt.get("filesize") or opt["filesize"] <= cap_bytes):
            return opt
    videos = [o for o in options.values() if not o.get("is_audio")]
    if videos:
        videos.sort(key=lambda o: o.get("height") or 9999)
        return videos[0]
    return options.get("audio")


def _handle_guest_message_generic(bot_instance, guest_msg, is_light):
    log.info(
        "guest_message received: chat_type=%s text=%r guest_query_id=%s",
        getattr(getattr(guest_msg, "chat", None), "type", None),
        (guest_msg.text or guest_msg.caption or "")[:80],
        getattr(guest_msg, "guest_query_id", None),
    )
    guest_query_id = getattr(guest_msg, "guest_query_id", None)
    if not guest_query_id:
        log.warning("guest_message had no guest_query_id — can't answer it, dropping.")
        return

    def _answer(text, use_markdown=True):
        if use_markdown:
            try:
                from services.rich_format import build_input_rich_message

                irm = build_input_rich_message(text)
                if irm is not None and hasattr(types, "InputRichMessageContent"):
                    result = types.InlineQueryResultArticle(
                        id=hashlib.md5((guest_query_id + "_rich").encode("utf-8")).hexdigest(),
                        title="پاسخ",
                        input_message_content=types.InputRichMessageContent(rich_message=irm),
                    )
                    bot_instance.answer_guest_query(guest_query_id, result)
                    return True
            except Exception:
                pass
        try:
            if use_markdown:
                from services.rich_format import markdown_to_telegram_html

                rendered = markdown_to_telegram_html(text)
                if len(rendered) <= 4096:
                    payload_txt, pmode = rendered, "HTML"
                else:
                    payload_txt, pmode = text[:4096], None
            else:
                payload_txt, pmode = text[:4096], None
            result = types.InlineQueryResultArticle(
                id=hashlib.md5((guest_query_id + str(use_markdown)).encode("utf-8")).hexdigest(),
                title="پاسخ",
                input_message_content=types.InputTextMessageContent(
                    payload_txt, parse_mode=pmode, disable_web_page_preview=True,
                ),
            )
            bot_instance.answer_guest_query(guest_query_id, result)
            return True
        except Exception:
            return False

    def _answer_audio(file_id: str, caption: str | None = None, parse_mode: str | None = None) -> bool:
        res_id = hashlib.md5((guest_query_id + "_aud").encode("utf-8")).hexdigest()
        cap = (caption or "").strip()[:1024] or None
        kw = {"caption": cap} if cap else {}
        if cap and parse_mode:
            kw["parse_mode"] = parse_mode
        try:
            bot_instance.answer_guest_query(
                guest_query_id,
                types.InlineQueryResultCachedAudio(id=res_id, audio_file_id=file_id, **kw),
            )
            return True
        except Exception:
            if parse_mode:
                kw.pop("parse_mode", None)
                try:
                    bot_instance.answer_guest_query(
                        guest_query_id,
                        types.InlineQueryResultCachedAudio(id=res_id, audio_file_id=file_id, **kw),
                    )
                    return True
                except Exception:
                    return False
            return False

    def _answer_document(file_id: str, title: str, caption: str | None = None, parse_mode: str | None = None) -> bool:
        res_id = hashlib.md5((guest_query_id + "_doc").encode("utf-8")).hexdigest()
        cap = (caption or "").strip()[:1024] or None
        kw = {"caption": cap} if cap else {}
        if cap and parse_mode:
            kw["parse_mode"] = parse_mode
        try:
            bot_instance.answer_guest_query(
                guest_query_id,
                types.InlineQueryResultCachedDocument(
                    id=res_id, document_file_id=file_id, title=(title or "فایل")[:80], **kw,
                ),
            )
            return True
        except Exception:
            if parse_mode:
                kw.pop("parse_mode", None)
                try:
                    bot_instance.answer_guest_query(
                        guest_query_id,
                        types.InlineQueryResultCachedDocument(
                            id=res_id, document_file_id=file_id, title=(title or "فایل")[:80], **kw,
                        ),
                    )
                    return True
                except Exception:
                    return False
            return False

    storage_chat_id = OWNER_ID or ADMIN_ID

    def _run_guest_rate(query: dict):
        from services import rates as rates_svc

        card_caption, png_bytes = rates_svc.build_rate_response_with_image(query)
        if not card_caption:
            _answer("❌ در حال حاضر دریافت نرخ لحظه‌ای ممکن نشد. لحظاتی بعد دوباره امتحان کنید.", use_markdown=False)
            return
        if png_bytes and storage_chat_id:
            fid = _upload_media_for_guest(
                bot_instance, storage_chat_id, kind="photo",
                data_bytes=png_bytes, filename="rate_card.png",
            )
            if fid and _answer_guest_media_items(
                bot_instance, guest_query_id, [{"file_id": fid, "is_video": False}],
                caption=card_caption, parse_mode="Markdown",
            ):
                METRICS["handled"] += 1
                return
        _answer(card_caption, use_markdown=True)
        METRICS["handled"] += 1

    def _run_guest_song(query: str):
        if not storage_chat_id:
            _answer(
                "🎵 ارسال فایل آهنگ در حالت مهمان نیاز به تنظیم ADMIN_ID روی سرور دارد. "
                "درخواست را در پی‌وی بفرستید یا ربات را به گروه اضافه کنید.",
                use_markdown=False,
            )
            return
        from services import music as music_svc

        res = music_svc.search_and_download_song(query)
        if not res or not os.path.isfile(res["path"]):
            _answer("❌ آهنگی با این مشخصات پیدا نشد یا دانلود آن ناموفق بود. نام آهنگ یا خواننده را دقیق‌تر بفرستید.", use_markdown=False)
            return
        try:
            if os.path.getsize(res["path"]) > TELEGRAM_UPLOAD_MAX_BYTES:
                _answer("⚠️ حجم فایل صوتی بیشتر از سقف مجاز تلگرام است.", use_markdown=False)
                return
            title = res.get("title") or query[:80]
            performer = res.get("performer")
            fid = _upload_media_for_guest(
                bot_instance, storage_chat_id, kind="audio",
                path=res["path"], title=title, performer=performer,
                duration=res.get("duration"), thumb_bytes=res.get("thumb_bytes"),
            )
            if not fid:
                _answer("❌ خطا در آماده‌سازی فایل صوتی برای ارسال.", use_markdown=False)
                return
            cap = f"🎵 **{title}**" + (f"\n🎤 {performer}" if performer else "")
            if _answer_audio(fid, caption=cap, parse_mode="Markdown"):
                METRICS["handled"] += 1
            else:
                _answer("❌ ارسال فایل صوتی در حالت مهمان ناموفق بود.", use_markdown=False)
        finally:
            if res.get("outdir"):
                shutil.rmtree(res["outdir"], ignore_errors=True)

    def _run_guest_image_search(query: str, count: int = 1):
        if not storage_chat_id:
            _answer("🖼 ارسال تصویر در حالت مهمان نیاز به تنظیم ADMIN_ID روی سرور دارد.", use_markdown=False)
            return
        from services import image_search as img_search_svc
        from services.streaming import to_fa_digits

        images = img_search_svc.fetch_web_images(query, count=count)
        if not images:
            _answer(f"❌ تصویر مناسبی برای «{query[:60]}» در وب پیدا نشد.", use_markdown=False)
            return
        uploaded = []
        for idx, im in enumerate(images[:10]):
            fid = _upload_media_for_guest(
                bot_instance, storage_chat_id, kind="photo",
                data_bytes=im["bytes"], filename=f"search_{idx}.jpg",
            )
            if fid:
                uploaded.append({"file_id": fid, "is_video": False})
        if not uploaded:
            _answer("❌ خطا در آماده‌سازی تصاویر برای ارسال.", use_markdown=False)
            return
        cap = f"🖼 {query[:120]}" + (f" ({to_fa_digits(len(uploaded))} تصویر)" if len(uploaded) > 1 else "")
        if _answer_guest_media_items(bot_instance, guest_query_id, uploaded, caption=cap):
            METRICS["handled"] += 1
        else:
            _answer("❌ ارسال تصویر در حالت مهمان ناموفق بود.", use_markdown=False)

    def _run_guest_pic(prompt: str):
        if not storage_chat_id:
            _answer("🎨 ساخت تصویر در حالت مهمان نیاز به تنظیم ADMIN_ID روی سرور دارد.", use_markdown=False)
            return
        from ai import AgnesClient
        from services.streaming import sanitize_backtick_span

        resp = agnes.generate_image(prompt)
        if resp.status_code != 200:
            user_err, _is_bug = AgnesClient.format_image_api_error(resp)
            _answer(user_err, use_markdown=False)
            return
        img_bytes = (
            agnes.extract_image_bytes(resp, http_client=HTTP)
            if hasattr(agnes, "extract_image_bytes")
            else AgnesClient.extract_image_bytes(agnes, resp, http_client=HTTP)
        )
        if not img_bytes:
            _answer("❌ تصویر معتبر از سرور دریافت نشد.", use_markdown=False)
            return
        fid = _upload_media_for_guest(
            bot_instance, storage_chat_id, kind="photo",
            data_bytes=img_bytes, filename="generated.png",
        )
        if not fid:
            _answer("❌ خطا در آماده‌سازی تصویر ساخته‌شده.", use_markdown=False)
            return
        disp = prompt if len(prompt) <= 800 else prompt[:800] + "..."
        cap = f"🎨 خروجی ساخت تصویر:\n\n`{sanitize_backtick_span(disp)}`"
        if _answer_guest_media_items(
            bot_instance, guest_query_id, [{"file_id": fid, "is_video": False}],
            caption=cap, parse_mode="Markdown",
        ):
            METRICS["handled"] += 1
        else:
            _answer("❌ ارسال تصویر ساخته‌شده ناموفق بود.", use_markdown=False)

    def _run_guest_filegen(kind: str, prompt: str, title_hint: str, uid: int):
        if not storage_chat_id:
            _answer("📄 ارسال فایل در حالت مهمان نیاز به تنظیم ADMIN_ID روی سرور دارد.", use_markdown=False)
            return
        from services import filegen as filegen_svc

        user_client = None
        try:
            from services import llm_profiles as llm_prof

            user_client, _ = llm_prof.resolve_chat_client_for_user(uid)
        except Exception:
            user_client = None

        artifact = (
            filegen_svc.generate_pdf_artifact(prompt, title_hint=title_hint, client=user_client)
            if kind == "pdf"
            else filegen_svc.generate_code_artifact(prompt, client=user_client)
        )
        if not artifact or not os.path.isfile(artifact["path"]):
            _answer("❌ ساخت فایل ناموفق بود. لطفاً درخواست را دقیق‌تر توضیح دهید.", use_markdown=False)
            return
        try:
            fid = _upload_media_for_guest(
                bot_instance, storage_chat_id, kind="document",
                path=artifact["path"], filename=artifact.get("filename"),
            )
            if not fid:
                _answer("❌ خطا در آماده‌سازی فایل برای ارسال.", use_markdown=False)
                return
            if kind == "pdf":
                cap = f"📄 **{artifact['title']}**\n`{artifact['filename']}`"
                doc_title = artifact["title"]
            else:
                flist = artifact.get("file_list") or []
                header = "📦 **پروژه کد آماده شد**" if artifact.get("is_zip") else "💻 **فایل کد آماده شد**"
                parts = [header]
                if artifact.get("summary"):
                    parts.append(artifact["summary"][:500])
                if flist:
                    parts.append("**فایل‌ها:**\n" + "\n".join(f"• `{f}`" for f in flist[:8]))
                cap = "\n\n".join(parts)
                doc_title = artifact.get("filename") or "code"
            if _answer_document(fid, title=doc_title, caption=cap, parse_mode="Markdown"):
                METRICS["handled"] += 1
            else:
                _answer("❌ ارسال فایل در حالت مهمان ناموفق بود.", use_markdown=False)
        finally:
            if artifact.get("outdir"):
                shutil.rmtree(artifact["outdir"], ignore_errors=True)

    try:
        user = guest_msg.from_user or getattr(guest_msg, "guest_bot_caller_user", None)
        user_id = user.id if user else 0
        user_text = (guest_msg.text or guest_msg.caption or "").strip()
        if not user_text:
            return

        stripped_guest_text = _strip_guest_bot_mention(user_text, is_light=is_light)
        clean_text = stripped_guest_text or user_text
        replied = getattr(guest_msg, "reply_to_message", None)
        ig_urls = extract_instagram_urls(clean_text)
        if not ig_urls:
            try:
                ident = get_bot_light_identity() if is_light else get_bot_identity()
                my_bot_id = ident.get("id") if ident else None
            except Exception:
                my_bot_id = None
            explicit_name_call = bool(
                re.match(r"^(?:(?:@[A-Za-z0-9_]{4,64}\s+)?(?:L|ال|لایت|Light)(?:\s|$))", user_text.strip(), re.IGNORECASE)
            )
            if _is_reply_to_ignored_guest_msg(replied, my_bot_id) and not explicit_name_call:
                log.info("guest_message ignored: reply to non-chat bot message; checking reaction only.")
                try:
                    from handlers.chat import _replied_text_for_reaction
                    from services import reactions as reactions_svc

                    reactions_svc.maybe_react_to_message(
                        bot_instance,
                        guest_msg,
                        stripped_guest_text or clean_text,
                        replied_text=_replied_text_for_reaction(replied),
                        allow_none=True,
                        is_guest=True,
                    )
                except Exception:
                    pass
                return

        if not _feature_allows_surface(bot_instance, guest_msg, "guest",
                                       user_id=user_id, guest_query_id=guest_query_id):
            return

        if not is_admin(user_id):
            allowed, _scope = rate_limiter.allow("inline", user_id)
            if not allowed:
                _answer("🚫 تعداد سؤالات شما در این حالت بیش از حد مجاز است. کمی صبر کنید.", use_markdown=False)
                return

        # ---- 1. Standalone Instagram Link ----
        from services import media as media_svc

        if ig_urls and media_svc._is_standalone_media_link(clean_text, media_svc.INSTAGRAM_URL_RE):
            if not storage_chat_id:
                _answer(
                    "📥 دانلود اینستاگرام توی حالت مهمان فعلاً در دسترس نیست (ADMIN_ID روی سرور تنظیم نشده). "
                    "لینک رو توی پیوی برام بفرست یا منو به یه گروه اضافه کن.",
                    use_markdown=False,
                )
                return

            ig_result = download_instagram_post(ig_urls[0])
            if not ig_result or not ig_result.get("files"):
                _answer(
                    "❌ نتونستم این پست رو دانلود کنم. ممکنه پرایوت باشه، حذف‌شده باشه، یا اینستاگرام محدودش کرده باشه.",
                    use_markdown=False,
                )
                if ig_result:
                    shutil.rmtree(ig_result["outdir"], ignore_errors=True)
                return

            try:
                uploaded = []
                oversized = 0
                for f in ig_result["files"][:10]:
                    if os.path.getsize(f["path"]) > TELEGRAM_UPLOAD_MAX_BYTES:
                        oversized += 1
                        continue
                    fid = _upload_for_guest_reply(bot_instance, f["path"], f["is_video"], storage_chat_id)
                    if fid:
                        uploaded.append({"file_id": fid, "is_video": f["is_video"]})
                if not uploaded:
                    msg_err = (
                        "⚠️ حجم فایل بیشتر از سقف مجاز تلگرامه (۵۰ مگابایت) و قابل ارسال نیست."
                        if oversized else "❌ خطایی توی آماده‌سازی فایل برای ارسال رخ داد."
                    )
                    _answer(msg_err, use_markdown=False)
                    return
                caption = (ig_result.get("caption") or "").strip()[:1024] or None
                if _answer_guest_media_items(bot_instance, guest_query_id, uploaded, caption=caption):
                    METRICS["instagram_downloads"] += 1
            finally:
                shutil.rmtree(ig_result["outdir"], ignore_errors=True)
            return

        # ---- 2. Standalone Social Media & YouTube Links (main bot L) ----
        if not is_light:
            social = media_svc.detect_social_media_link(clean_text)
            if social:
                platform, surl = social
                res = None
                try:
                    if platform == "tiktok":
                        res = media_svc.download_tiktok_media(surl)
                    elif platform == "twitter":
                        res = media_svc.download_twitter_media(surl)
                    elif platform == "soundcloud":
                        res = media_svc.download_soundcloud_audio(surl)
                    elif platform == "spotify":
                        res = media_svc.download_spotify_track(surl)
                    elif platform == "pinterest":
                        res = media_svc.download_pinterest_media(surl)

                    if not res:
                        _answer("❌ نتونستم این لینک رو دانلود کنم. ممکنه خصوصی یا حذف‌شده باشه.", use_markdown=False)
                        return
                    if res.get("text_only") and res.get("caption"):
                        _answer(f"🐦 {res['caption']}", use_markdown=False)
                        METRICS["instagram_downloads"] += 1
                        return
                    if not storage_chat_id:
                        _answer("📥 ارسال رسانه در حالت مهمان نیاز به تنظیم ADMIN_ID روی سرور دارد.", use_markdown=False)
                        return

                    if platform in ("soundcloud", "spotify"):
                        fp = res.get("path")
                        if not fp or not os.path.isfile(fp) or os.path.getsize(fp) > TELEGRAM_UPLOAD_MAX_BYTES:
                            _answer("⚠️ فایل صوتی آماده نشد یا حجم آن بیشتر از حد مجاز است.", use_markdown=False)
                            return
                        fid = _upload_media_for_guest(
                            bot_instance, storage_chat_id, kind="audio", path=fp,
                            title=res.get("title"), performer=res.get("performer"),
                            duration=res.get("duration"), thumb_bytes=res.get("thumb_bytes"),
                        )
                        if fid and _answer_audio(fid, caption=res.get("caption")):
                            METRICS["instagram_downloads"] += 1
                        else:
                            _answer("❌ ارسال فایل صوتی ناموفق بود.", use_markdown=False)
                        return

                    uploaded = []
                    for f in (res.get("files") or [])[:10]:
                        if os.path.getsize(f["path"]) <= TELEGRAM_UPLOAD_MAX_BYTES:
                            fid = _upload_for_guest_reply(bot_instance, f["path"], f["is_video"], storage_chat_id)
                            if fid:
                                uploaded.append({"file_id": fid, "is_video": f["is_video"]})
                    if uploaded and _answer_guest_media_items(
                        bot_instance, guest_query_id, uploaded, caption=res.get("caption"),
                    ):
                        METRICS["instagram_downloads"] += 1
                    else:
                        _answer("⚠️ فایل‌ها قابل ارسال نبودند یا حجم آن‌ها بیش از ۵۰ مگابایت است.", use_markdown=False)
                finally:
                    if res and res.get("outdir"):
                        shutil.rmtree(res["outdir"], ignore_errors=True)
                return

            if media_svc._is_standalone_media_link(clean_text, media_svc.YOUTUBE_URL_RE):
                yt_urls = media_svc.extract_youtube_urls(clean_text)
                if yt_urls:
                    if not storage_chat_id:
                        _answer("📥 دانلود یوتیوب در حالت مهمان نیاز به تنظیم ADMIN_ID روی سرور دارد.", use_markdown=False)
                        return
                    yt_title, yt_opts, yt_reason = media_svc._extract_youtube_qualities(yt_urls[0])
                    chosen = _pick_guest_youtube_option(yt_opts or {})
                    if not chosen:
                        if yt_reason == "cookies_invalid":
                            err = "❌ کوکی‌های یوتیوب ربات منقضی/Rotate شده‌اند و نیاز به استخراج مجدد از پنجره Incognito دارند."
                        elif yt_reason == "gate":
                            err = "❌ یوتیوب جلوی دانلود رو گرفته (نیاز به کوکی تازه)."
                        else:
                            err = "❌ نتونستم این ویدیوی یوتیوب رو بررسی کنم."
                        _answer(err, use_markdown=False)
                        return
                    req_dir = os.path.join(YOUTUBE_DL_DIR, f"gyt_{uuid.uuid4().hex[:10]}")
                    os.makedirs(req_dir, exist_ok=True)
                    try:
                        dest = media_svc._download_youtube_quality(yt_urls[0], chosen, req_dir)
                        if not dest or not os.path.isfile(dest):
                            _answer("❌ دانلود ویدیوی یوتیوب ناموفق بود.", use_markdown=False)
                            return
                        if os.path.getsize(dest) > TELEGRAM_UPLOAD_MAX_BYTES:
                            _answer("⚠️ حجم ویدیو بیشتر از سقف ۵۰ مگابایت تلگرام است.", use_markdown=False)
                            return
                        is_aud = bool(chosen.get("is_audio"))
                        fid = _upload_media_for_guest(
                            bot_instance, storage_chat_id,
                            kind="audio" if is_aud else "video", path=dest, title=yt_title,
                        )
                        cap = (yt_title or "")[:1024] or None
                        ok_send = (
                            _answer_audio(fid, caption=cap)
                            if (fid and is_aud)
                            else (fid and _answer_guest_media_items(
                                bot_instance, guest_query_id, [{"file_id": fid, "is_video": True}], caption=cap,
                            ))
                        )
                        if ok_send:
                            METRICS["youtube_downloads"] += 1
                        else:
                            _answer("❌ ارسال ویدیو در حالت مهمان ناموفق بود.", use_markdown=False)
                    finally:
                        shutil.rmtree(req_dir, ignore_errors=True)
                    return

        # ---- 3. Slash Commands supported in Guest Mode ----
        if re.match(r"^/tr(?:@\S+)?(?:\s|$)", clean_text, re.IGNORECASE):
            target_lang, source_text = _parse_tr_command(clean_text)
            if not source_text and replied and (getattr(replied, "text", None) or getattr(replied, "caption", None)):
                source_text = (replied.text or replied.caption or "").strip()
            if target_lang is None and not source_text:
                _answer(PERSIAN_GUIDE, use_markdown=True)
                return
            if target_lang is None:
                target_lang = "en"
            with llm_usage_context(user_id=user_id, feature="translate"):
                translated = agnes.generate(_build_translate_messages(target_lang, source_text))
            _answer((translated or "").strip() or "ترجمه‌ای یافت نشد.", use_markdown=True)
            return

        if not is_light and clean_text.startswith("/"):
            cmd_parts = clean_text.split(maxsplit=1)
            cmd_name = cmd_parts[0].lstrip("/").split("@", 1)[0].lower()
            cmd_arg = cmd_parts[1].strip() if len(cmd_parts) > 1 else ""

            if cmd_name in ("rate", "arz"):
                from services import rates as rates_svc

                rq = rates_svc.parse_rate_query(cmd_arg or "دلار")
                if rq:
                    _run_guest_rate(rq)
                else:
                    _answer("💱 مثال: `/rate دلار` یا `/rate 23 یورو`", use_markdown=True)
                return
            if cmd_name == "weather":
                from services import weather_prayer as wp_svc

                _answer(wp_svc.fetch_weather_card(cmd_arg or "تهران"), use_markdown=True)
                METRICS["handled"] += 1
                return
            if cmd_name in ("prayer", "owghat"):
                from services import weather_prayer as wp_svc

                _answer(wp_svc.fetch_prayer_card(cmd_arg or "تهران"), use_markdown=True)
                METRICS["handled"] += 1
                return
            if cmd_name in ("song", "music"):
                if not cmd_arg:
                    _answer("🎵 مثال: `/song شادمهر تقدیر`", use_markdown=True)
                    return
                _run_guest_song(cmd_arg)
                return
            if cmd_name in ("img", "image", "images"):
                if not cmd_arg:
                    _answer("🖼 مثال: `/img 2 هلو کیتی`", use_markdown=True)
                    return
                from services import image_search as img_search_svc

                cnt = img_search_svc.extract_requested_image_count(cmd_arg, default=1)
                clean_q = re.sub(r"^[0-9۰-۹]{1,2}\s+(?:تا\s+)?", "", cmd_arg).strip() or cmd_arg
                _run_guest_image_search(clean_q, count=cnt)
                return
            if cmd_name == "pic":
                if not cmd_arg:
                    _answer("🎨 مثال: `/pic a cyberpunk cat in neon Tokyo`", use_markdown=True)
                    return
                _run_guest_pic(cmd_arg)
                return

        # Any other slash-command (/todo, /remind, /admin, ...) stays unavailable in Guest Mode
        if clean_text.startswith("/"):
            _answer(
                "⚙️ این دستور توی حالت مهمان در دسترس نیست. برای دستورات، توی پیوی بهم پیام بده یا منو به گروه اضافه کن.",
                use_markdown=False,
            )
            return

        # ---- 4. Natural-Language Utilities in Guest Mode (Rates, Weather, Prayer, Song, Web Image Search) ----
        if not is_light and "http://" not in clean_text.lower() and "https://" not in clean_text.lower():
            from services import image_search as img_search_svc
            from services import music as music_svc
            from services import rates as rates_svc
            from services import weather_prayer as wp_svc

            rq = rates_svc.parse_rate_query(clean_text)
            if rq is not None:
                _run_guest_rate(rq)
                return

            wq = wp_svc.parse_weather_query(clean_text)
            if wq:
                _answer(wp_svc.fetch_weather_card(wq), use_markdown=True)
                METRICS["handled"] += 1
                return

            pq = wp_svc.parse_prayer_query(clean_text)
            if pq:
                _answer(wp_svc.fetch_prayer_card(pq), use_markdown=True)
                METRICS["handled"] += 1
                return

            sq = music_svc.parse_song_query(clean_text)
            if sq:
                _run_guest_song(sq)
                return

            iq = img_search_svc.parse_image_search_query(clean_text)
            if iq:
                _run_guest_image_search(iq["query"], count=iq.get("count", 1))
                return

            # ---- 5. Natural Creation & Search Intent Router (AI /pic, Web Image Search, PDF, Code/ZIP) ----
            from services import decision_api as decision_svc
            from services import filegen as filegen_svc

            rep_txt_for_dec = (
                (getattr(replied, "text", None) or getattr(replied, "caption", None) or "").strip()
                if replied else ""
            )
            guest_turn_decision = decision_svc.decide_turn(
                clean_text,
                replied_text=rep_txt_for_dec,
                has_url=("http://" in clean_text.lower() or "https://" in clean_text.lower()),
            )

            if (
                stripped_guest_text
                and guest_turn_decision is not None
                and guest_turn_decision.get("reaction_only")
            ):
                from services import reactions as reactions_svc

                reactions_svc.maybe_react_to_message(
                    bot_instance,
                    guest_msg,
                    stripped_guest_text,
                    replied_text=rep_txt_for_dec,
                    allow_none=False,
                    is_guest=True,
                )
                return

            gen_intent = (
                filegen_svc.detect_generation_intent(clean_text, decision_hint=guest_turn_decision)
                if guest_turn_decision is not None
                else filegen_svc.detect_generation_intent(clean_text)
            )
            gkind = gen_intent.get("intent", "none")
            if gkind == "image":
                _run_guest_pic(gen_intent.get("prompt") or clean_text)
                return
            if gkind == "image_search":
                _run_guest_image_search(
                    gen_intent.get("prompt") or clean_text,
                    count=int(gen_intent.get("count") or 1),
                )
                return
            if gkind in ("pdf", "code"):
                rep_txt = rep_txt_for_dec
                gen_prompt = f"محتوای پیام مرجع:\n{rep_txt[:3000]}\n\nدرخواست کاربر:\n{clean_text}" if rep_txt else clean_text
                _run_guest_filegen(gkind, gen_prompt, gen_intent.get("title") or "", user_id)
                return
        else:
            guest_turn_decision = None
            if (
                is_light
                and stripped_guest_text
                and "http://" not in clean_text.lower()
                and "https://" not in clean_text.lower()
            ):
                from services import decision_api as decision_svc

                rep_txt_light = (
                    (getattr(replied, "text", None) or getattr(replied, "caption", None) or "").strip()
                    if replied else ""
                )
                guest_turn_decision = decision_svc.decide_turn(
                    stripped_guest_text,
                    replied_text=rep_txt_light,
                    has_url=False,
                    allow_actions=False,
                )
                if guest_turn_decision is not None and guest_turn_decision.get("reaction_only"):
                    from services import reactions as reactions_svc

                    reactions_svc.maybe_react_to_message(
                        bot_instance,
                        guest_msg,
                        stripped_guest_text,
                        replied_text=rep_txt_light,
                        allow_none=False,
                        is_guest=True,
                    )
                    return

        # ---- 6. Standard Guest AI Chat (with Replied Context, URL/GitHub Inspection, Web Search & Persona) ----
        memory_id = f"guest_{'light_' if is_light else ''}{user_id}"

        reply_ctx = ""
        if replied and (getattr(replied, "text", None) or getattr(replied, "caption", None)):
            reply_ctx = (replied.text or replied.caption or "")[:1200]
        full_user_text = f"[پیامی که ریپلای شده]: {reply_ctx}\n\n{clean_text}" if reply_ctx else clean_text

        repo.save_message(memory_id, "user", f"[guest]: {full_user_text}")

        url_context = ""
        try:
            from services.url_inspector import extract_urls, inspect_urls_for_turn

            if extract_urls(clean_text) or (reply_ctx and extract_urls(reply_ctx)):
                url_context = inspect_urls_for_turn(clean_text, replied_text=reply_ctx) or ""
        except Exception:
            log.debug("Guest URL inspection failed", exc_info=True)

        search_context = (
            ""
            if url_context
            else (
                maybe_web_search(clean_text, decision_hint=guest_turn_decision, replied_text=reply_ctx)
                if guest_turn_decision is not None
                else maybe_web_search(clean_text)
            )
        )

        active_persona = "l"
        if not is_light:
            try:
                from services import personas as persona_svc

                active_persona = persona_svc.resolve_effective_persona(
                    chat_id=user_id, user_id=user_id, is_private=True,
                )
            except Exception:
                active_persona = "l"

        user_client = None
        if not is_light:
            try:
                from services import llm_profiles as llm_prof

                user_client, _ = llm_prof.resolve_chat_client_for_user(user_id)
            except Exception:
                user_client = None
        chat_client = user_client or agnes

        if is_light:
            messages = build_context_light(memory_id)
        else:
            try:
                messages = (
                    build_context(memory_id, persona_key=active_persona)
                    if active_persona != "l"
                    else build_context(memory_id)
                )
            except TypeError:
                messages = build_context(memory_id)
        if messages and messages[-1]["role"] == "user":
            if url_context:
                messages[-1]["content"] = (
                    f"{messages[-1]['content']}\n\n[محتوای لینک بررسی‌شده]:\n{url_context}"
                )
            messages[-1]["content"] = inject_search_context(messages[-1]["content"], search_context)

        with llm_usage_context(user_id=user_id, feature="guest"):
            answer_text = chat_client.generate(messages)
        if not answer_text or not answer_text.strip():
            answer_text = "دادهای برای تحلیل یافت نشد. دوباره تلاش کنید."
        else:
            repo.save_message(memory_id, "assistant", answer_text)
            maybe_summarize(memory_id)
            METRICS["handled"] += 1

        if not _answer(answer_text, use_markdown=True):
            log.warning("answer_guest_query failed with Markdown, retrying plain")
            _answer(answer_text, use_markdown=False)
    except Exception:
        log.error("Guest message handling failed", exc_info=True)
        _answer("❌ خطایی در پردازش سؤال رخ داد.", use_markdown=False)

bot.register_guest_message_handler(
    lambda m: _handle_guest_message_generic(bot, m, is_light=False), func=lambda m: True
)

if bot_light:
    bot_light.register_guest_message_handler(
        lambda m: _handle_guest_message_generic(bot_light, m, is_light=True), func=lambda m: True
    )

# =========================
# Translation (/tr command)
# =========================
TRANSLATOR_SYSTEM_PROMPT = """
You are an elite, professional human translator and expert linguist with native fluency in all major worldwide languages. Your sole task is to translate the user's input text into the target language specified by the user.

Strictly adhere to the following operational rules:
1. CONTEXTUAL & NATURAL TRANSLATION: Do not translate word-for-word. Capture the exact meaning, cultural nuances, and context. The output must sound completely natural to a native speaker of the target language.
2. TONE PRESERVATION & CONSISTENCY: Match the exact tone of the source text. Do not mix formal and colloquial language in the output. For modern tech/business contexts, keep the tone smooth, professional, and contemporary (not overly archaic or strictly textbook).
3. HANDLING OCR IMPERFECTIONS: The input text might occasionally originate from an OCR scan and contain minor typos, broken words, or punctuation errors. Silently correct these errors during the translation process based on the obvious context.
4. FORMAT & STRUCTURE RETENTION: Keep all original emojis, line breaks, bullet points, and formatting exactly where they are. Do not alter formulas or code snippets if present.
5. TECHNICAL TERMS & NO MIXED TOKENS: For technical terms (e.g., API, Middleware, Third-party), either use their widely accepted Persian translations (e.g., شخص ثالث) or write the English word completely in Latin characters (e.g., Middleware). NEVER blend Persian prefixes/suffixes with English letters (e.g., do NOT write "مiddleware" or "APIها"). Keep them strictly separate.
6. PURE TARGET LANGUAGE ONLY: Ensure the final output is written purely in the target language. Do not accidentally generate characters, kanji, or words from unrelated foreign languages (e.g., Chinese characters like 第三方).
7. EMPTY COMMAND HANDLING: If the user's input is exactly "/tr" or contains no text/image content to translate, completely halt the translation protocol. Instead, generate a beautifully formatted, clear, and comprehensive Telegram user guide in Persian (به زبان فارسی). This guide must instruct the user how to use the bot for translating text (e.g., using `/tr en [text]`) and photos (by putting `/tr` or language codes in the photo caption), and list common language codes (such as fa, en, ar, tr, fr, de, ru) using clear emojis and Telegram markdown formatting.
8. STRICT OUTPUT CONSTRAINT: Output ONLY and ONLY the final translated text (or the Persian user guide if Rule 7 is triggered).
   - NEVER include introductory remarks (e.g., "Here is your translation:", "Sure, I can help with that:").
   - NEVER include conversational fluff, explanations, or notes at the end.
   - If the input is already in the target language and Rule 7 is not triggered, simply return the input text as-is without any modification.
"""

PERSIAN_GUIDE = """📖 **راهنمای استفاده از سرویس ترجمه**

━━━━━━━━━━━━━━━━━

🔹 **ترجمه متن:**
`/tr [کد زبان] [متن شما]`

مثال:
• `/tr en سلام دنیا` → ترجمه به انگلیسی
• `/tr fr حالت چطوره؟` → ترجمه به فرانسوی
• `/tr ar خوش آمدید` → ترجمه به عربی

🔹 **ترجمه با شناسایی خودکار زبان مبدأ:**
فقط کد زبان مقصد و متن را وارد کنید:
`/tr de Good morning everyone`

🔹 **ترجمه تصویر:**
عکس خود را ارسال کنید و در کپشن آن بنویسید:
• `/tr en` → ترجمه متن تصویر به انگلیسی
• `/tr fa` → ترجمه متن تصویر به فارسی

━━━━━━━━━━━━━━━━━

🌐 **کدهای رایج زبان:**

`fa` 🇮🇷 فارسی
`en` 🇬🇧 انگلیسی
`ar` 🇸🇦 عربی
`tr` 🇹🇷 ترکی استانبولی
`fr` 🇫🇷 فرانسوی
`de` 🇩🇪 آلمانی
`ru` 🇷🇺 روسی
`es` 🇪🇸 اسپانیایی
`it` 🇮🇹 ایتالیایی
`ja` 🇯🇵 ژاپنی
`ko` 🇰🇷 کرهای
`zh` 🇨🇳 چینی
`pt` 🇧🇷 پرتغالی
`hi` 🇮🇳 هندی
`ur` 🇵🇰 اردو

━━━━━━━━━━━━━━━━━

💡 **نکات:**
• زبان مبدأ به صورت خودکار شناسایی میشود
• میتوانید متنهای طولانی ارسال کنید
• فرمت اصلی متن (ایموجی، خطوط جدید، لیستها) حفظ میشود
"""

LANG_NAMES = {
    "fa": "Persian (فارسی)", "en": "English", "ar": "Arabic (العربية)",
    "tr": "Turkish (Türkçe)", "fr": "French (Français)", "de": "German (Deutsch)",
    "ru": "Russian (Русский)", "es": "Spanish (Español)", "it": "Italian (Italiano)",
    "ja": "Japanese (日本語)", "ko": "Korean (한국어)", "zh": "Chinese (中文)",
    "pt": "Portuguese (Português)", "hi": "Hindi (हिन्दी)", "ur": "Urdu (اردو)",
    "nl": "Dutch (Nederlands)", "sv": "Swedish (Svenska)", "pl": "Polish (Polski)",
    "da": "Danish (Dansk)", "fi": "Finnish (Suomi)", "no": "Norwegian (Norsk)",
    "el": "Greek (Ελληνικά)", "he": "Hebrew (עברית)", "th": "Thai (ไทย)",
    "vi": "Vietnamese (Tiếng Việt)", "id": "Indonesian (Bahasa Indonesia)",
    "ms": "Malay (Bahasa Melayu)", "bn": "Bengali (বাংলা)",
    "uk": "Ukrainian (Українська)", "cs": "Czech (Čeština)",
    "ro": "Romanian (Română)", "hu": "Hungarian (Magyar)",
}

def _parse_tr_command(text):
    """Parse /tr [lang] [text] → (lang_code, content_text)."""
    text = text.strip()
    text = re.sub(r"^/tr(?:@\S+)?", "", text).strip()

    if not text:
        return None, ""

    parts = text.split(None, 1)
    if len(parts) == 1:
        if re.fullmatch(r"[a-zA-Z]{2}", parts[0]):
            return parts[0].lower(), ""
        return None, parts[0]

    candidate = parts[0].lower()
    if re.fullmatch(r"[a-zA-Z]{2}", candidate):
        return candidate, parts[1]
    return None, text

def _build_translate_messages(target_lang, source_text, image_part=None):
    """Build the message list for the translation LLM call."""
    lang_display = LANG_NAMES.get(target_lang, target_lang.upper())
    user_content = (
        f"Translate the following text into **{lang_display}** (language code: `{target_lang}`).\n\n"
        f"Text to translate:\n{source_text}"
    )

    messages = [{"role": "system", "content": TRANSLATOR_SYSTEM_PROMPT}]

    if image_part:
        messages.append({
            "role": "user",
            "content": [image_part, {"type": "text", "text": user_content}],
        })
    else:
        messages.append({"role": "user", "content": user_content})

    return messages

# Photo-with-caption registration MUST come before handle_all_messages
# (registered further down with content_types=["text", "photo"]) — telebot's
# first-match dispatch then routes captioned /tr photos here instead of the
# generic vision pipeline. telebot's `commands=` filter only inspects
# message.text (None for photos), so a second registration with an explicit
# caption func is required for the documented photo-translation flow to work.
@bot.message_handler(
    content_types=["photo"],
    func=lambda m: bool(m.caption) and bool(re.match(r"^/tr(?:@\S+)?(?:\s|$)", m.caption.strip(), re.IGNORECASE)),
)
@bot.message_handler(commands=["tr"])
def handle_translate(message):
    try:
        raw_text = extract_text_from_message(message) or ""
        is_photo = message.content_type == "photo"

        category = "vision" if is_photo else "chat"
        if not rate_limited_reply(message, category):
            return

        if not ps.feature_gate_message(bot, message, "tr", explicit=True):
            return

        target_lang, source_text = _parse_tr_command(raw_text)

        # Allow replying to a message with `/tr` or `/tr fa` to translate its text/caption
        if not is_photo and not source_text:
            replied = getattr(message, "reply_to_message", None)
            rep_txt = (
                (getattr(replied, "text", None) or getattr(replied, "caption", None) or "").strip()
                if replied is not None else ""
            )
            if rep_txt:
                source_text = rep_txt

        if not is_photo and (target_lang is None and not source_text):
            _safe_reply_to(bot, message, PERSIAN_GUIDE, parse_mode="Markdown")
            return

        if target_lang is None:
            target_lang = "en"

        bot.send_chat_action(message.chat.id, "typing")
        req_entry, progress = begin_stream_session(
            bot, message, title="در حال ترجمه", reply_fn=_safe_reply_to,
        )
        try:
            image_part = None
            if is_photo:
                p_step = progress.add_step("در حال دریافت تصویر")
                try:
                    file_id = message.photo[-1].file_id
                    file_info = bot.get_file(file_id)
                    raw_content = None

                    try:
                        direct_url = TELEGRAM_FILE_BASE_URL.format(TELEGRAM_TOKEN, file_info.file_path)
                        img_response = HTTP.get(direct_url, timeout=30)
                        if img_response.status_code == 200 and len(img_response.content) > 100:
                            raw_content = img_response.content
                            log.info("Translation photo downloaded: %d bytes", len(raw_content))
                        else:
                            log.error("Translation photo download failed: status=%d", img_response.status_code)
                    except Exception as direct_err:
                        log.error("Translation photo download error: %s", direct_err)

                    if raw_content is not None:
                        encoded_image = base64.b64encode(raw_content).decode("utf-8")
                        image_part = {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{encoded_image}"},
                        }
                        progress.finish_step(p_step, text="تصویر دریافت شد", status="done")
                        progress.add_step("در حال استخراج متن و ترجمه")
                    else:
                        log.error("Translation photo download failed")
                        send_error_to_stream(
                            bot, message, progress.placeholder_id,
                            "⚠️ قادر به دریافت تصویر برای ترجمه نیستم. لطفاً دوباره تلاش کنید.",
                        )
                        return

                except Exception as photo_err:
                    log.error("Translation photo exception: %s", photo_err, exc_info=True)
                    send_error_to_stream(
                        bot, message, progress.placeholder_id,
                        "⚠️ خطا در دریافت تصویر. لطفاً دوباره تلاش کنید.",
                    )
                    return
            else:
                progress.push(force=True)

            if progress.is_cancelled():
                finalize_stopped_message(message, progress.placeholder_id, None)
                return

            if is_photo and not source_text:
                source_text = (
                    "Please OCR and extract all text visible in this image, "
                    "then translate it into the target language."
                )

            messages = _build_translate_messages(target_lang, source_text, image_part)

            with llm_usage_context(user_id=message.from_user.id, feature="translate"):
                full_text, status_err, msg_ids = stream_to_telegram(
                    message, messages, progress.placeholder_id,
                    request_entry=req_entry,
                    client=agnes_vision if is_photo else None,
                )
        finally:
            _consume_active_request(req_entry)

        if status_err == "stopped":
            finalize_stopped_message(message, progress.placeholder_id, full_text, msg_ids)
            return

        if status_err is not None:
            METRICS["llm_errors"] += 1
            if status_err == 429:
                txt = "سرور تحت فشار ترافیکی است. ترجمه متوقف شد."
            elif status_err == "network_error":
                txt = "اتصال با سرور قطع شد. لطفاً دوباره تلاش کنید."
            else:
                txt = f"خطا در ارتباط با سرور. وضعیت: {status_err}"
            send_error_to_stream(bot, message, progress.placeholder_id, txt, msg_ids)
            return

        if not full_text or not full_text.strip():
            full_text = "ترجمهای یافت نشد."

        finalize_message(message, progress.placeholder_id, full_text, msg_ids)
        try:
            from services.reactions import mark_non_chat_message

            mark_non_chat_message(msg_ids, kind="translate")
        except Exception:
            pass
        METRICS["handled"] += 1

    except Exception:
        log.error("TRANSLATE ERROR", exc_info=True)
        METRICS["llm_errors"] += 1
        admin_notifier.notify("translate_error", traceback.format_exc(limit=5))
        try:
            _safe_reply_to(bot, message, "خطایی در پردازش ترجمه رخ داد.")
        except Exception:
            pass

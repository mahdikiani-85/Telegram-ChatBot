"""Ambient & command utility handlers:
- Live currency / crypto / gold / silver rates & converter (`/rate`, `/arz`, or natural text like `دلار`, `23 دلار`, `CNY`, `طلا`)
- Live weather forecast cards (`/weather` or natural text like `هوای لندن`, `آب و هوای شیراز`)
- Daily Islamic prayer times (`/prayer`, `/owghat` or natural text like `اوقات تهران`, `اوقات شرعی مشهد`)
- Song / music search & audio downloader (`/song`, `/music` or natural text like `آهنگ X از Y`, `اهنگ X`)
"""
from __future__ import annotations

import logging
import os
import re
import shutil

from telebot import types

from bots import bot, get_bot_identity
from db import repo
from metrics import METRICS
from services import image_search as img_search_svc
from services import music as music_svc
from services import panel_settings as ps
from services import rates as rates_svc
from services.reactions import mark_non_chat_message
from services import weather_prayer as wp_svc
from services.streaming import _safe_reply_to, finalize_message_generic, rate_limited_reply

log = logging.getLogger("L-bot")

_LEAD_BOT_CALL_RE = re.compile(r"^(?:(?:L|l|ال)\s+|@\w+\s+)+")


def _strip_optional_bot_prefix(text: str) -> str:
    s = (text or "").strip()
    if not s:
        return ""
    try:
        uname = (get_bot_identity().get("username") or "").strip()
        if uname:
            s = re.sub(rf"@{re.escape(uname)}\b", "", s, flags=re.IGNORECASE).strip()
    except Exception:
        pass
    s = re.sub(r"^(?:L|l|ال)\s+", "", s).strip()
    return s


def _send_card(message, markdown_text: str, kind: str = "utility"):
    """Send a rich/markdown card replying to `message` and mark it non-chat."""
    try:
        sent_ids = []
        finalize_message_generic(bot, message, None, markdown_text, sent_ids)
        mark_non_chat_message(sent_ids, kind=kind)
        return
    except Exception:
        log.debug("utilities rich send failed; falling back to Markdown", exc_info=True)
    try:
        _safe_reply_to(bot, message, markdown_text, parse_mode="Markdown", non_chat_kind=kind)
    except Exception:
        _safe_reply_to(bot, message, markdown_text, non_chat_kind=kind)


def _detect_ambient_kind(text: str) -> tuple[str, object] | None:
    """Fast, pure-CPU ambient utility classifier (zero network calls)."""
    cleaned = _strip_optional_bot_prefix(text)
    if not cleaned or cleaned.startswith("/") or len(cleaned) > 120:
        return None
    if "http://" in cleaned.lower() or "https://" in cleaned.lower():
        return None

    rq = rates_svc.parse_rate_query(cleaned)
    if rq is not None:
        return ("rate", rq)

    wq = wp_svc.parse_weather_query(cleaned)
    if wq:
        return ("weather", wq)

    pq = wp_svc.parse_prayer_query(cleaned)
    if pq:
        return ("prayer", pq)

    sq = music_svc.parse_song_query(cleaned)
    if sq:
        return ("song", sq)

    iq = img_search_svc.parse_image_search_query(cleaned)
    if iq:
        return ("image_search", iq)

    return None


def _is_ambient_utility_message(message) -> bool:
    if getattr(message, "content_type", None) != "text":
        return False
    txt = getattr(message, "text", None) or ""
    if not txt or txt.startswith("/"):
        return False
    return _detect_ambient_kind(txt) is not None


def _execute_rate(message, query: dict, explicit: bool = False):
    if not ps.feature_gate_message(bot, message, "chat", explicit=explicit, chat_id=str(message.chat.id)):
        return
    if not rate_limited_reply(message, "chat"):
        return
    try:
        bot.send_chat_action(message.chat.id, "upload_photo")
    except Exception:
        pass
    try:
        card_caption, png_bytes = rates_svc.build_rate_response_with_image(query)
        if card_caption:
            sent_photo = False
            if png_bytes:
                try:
                    sent_p = bot.send_photo(
                        chat_id=message.chat.id,
                        photo=png_bytes,
                        caption=card_caption[:1024],
                        parse_mode="Markdown",
                        reply_to_message_id=getattr(message, "message_id", None),
                    )
                    mark_non_chat_message(sent_p, kind="rate")
                    sent_photo = True
                except Exception:
                    try:
                        sent_p = bot.send_photo(
                            chat_id=message.chat.id,
                            photo=png_bytes,
                            caption=card_caption[:1024],
                            reply_to_message_id=getattr(message, "message_id", None),
                        )
                        mark_non_chat_message(sent_p, kind="rate")
                        sent_photo = True
                    except Exception:
                        log.debug("Rate photo send failed; falling back to text card", exc_info=True)
            if not sent_photo:
                _send_card(message, card_caption)
            METRICS["handled"] += 1
        elif explicit:
            _safe_reply_to(
                bot,
                message,
                "❌ در حال حاضر دریافت نرخ لحظه‌ای ممکن نشد. لطفاً لحظاتی بعد دوباره تلاش کنید.",
            )
    except Exception:
        log.error("RATE HANDLER ERROR", exc_info=True)
        if explicit:
            _safe_reply_to(bot, message, "❌ خطا در دریافت نرخ ارز.")


def _execute_weather(message, city: str, explicit: bool = False):
    if not ps.feature_gate_message(bot, message, "chat", explicit=explicit, chat_id=str(message.chat.id)):
        return
    if not rate_limited_reply(message, "chat"):
        return
    try:
        bot.send_chat_action(message.chat.id, "typing")
    except Exception:
        pass
    try:
        card = wp_svc.fetch_weather_card(city)
        _send_card(message, card)
        METRICS["handled"] += 1
    except Exception:
        log.error("WEATHER HANDLER ERROR", exc_info=True)
        if explicit:
            _safe_reply_to(bot, message, "❌ خطا در دریافت وضعیت آب‌وهوا.")


def _execute_prayer(message, city: str, explicit: bool = False):
    if not ps.feature_gate_message(bot, message, "chat", explicit=explicit, chat_id=str(message.chat.id)):
        return
    if not rate_limited_reply(message, "chat"):
        return
    try:
        bot.send_chat_action(message.chat.id, "typing")
    except Exception:
        pass
    try:
        card = wp_svc.fetch_prayer_card(city)
        _send_card(message, card)
        METRICS["handled"] += 1
    except Exception:
        log.error("PRAYER HANDLER ERROR", exc_info=True)
        if explicit:
            _safe_reply_to(bot, message, "❌ خطا در دریافت اوقات شرعی.")


def _execute_song(message, query: str, explicit: bool = False):
    if not ps.feature_gate_message(bot, message, "chat", explicit=explicit, chat_id=str(message.chat.id)):
        return
    if not rate_limited_reply(message, "media"):
        return
    status = None
    result = None
    try:
        try:
            bot.send_chat_action(message.chat.id, "upload_audio")
        except Exception:
            pass
        status = _safe_reply_to(bot, message, f"🎵 در حال جستجو و دانلود آهنگ «{query[:60]}»")
        result = music_svc.search_and_download_song(query)
        if not result or not os.path.isfile(result["path"]):
            err_txt = "❌ آهنگی با این مشخصات پیدا نشد یا دانلود آن ناموفق بود. نام آهنگ یا خواننده را دقیق‌تر بفرستید."
            if status:
                try:
                    bot.edit_message_text(err_txt, chat_id=message.chat.id, message_id=status.message_id)
                except Exception:
                    _safe_reply_to(bot, message, err_txt)
            else:
                _safe_reply_to(bot, message, err_txt)
            return

        if status:
            try:
                bot.edit_message_text("📤 در حال ارسال فایل صوتی", chat_id=message.chat.id, message_id=status.message_id)
            except Exception:
                pass

        title = result.get("title") or query[:80]
        performer = result.get("performer")
        duration = result.get("duration") or None
        thumb = result.get("thumb_bytes") or None
        caption_parts = [f"🎵 **{title}**"]
        if performer:
            caption_parts.append(f"🎤 {performer}")
        caption = "\n".join(caption_parts)

        with open(result["path"], "rb") as af:
            kwargs = {
                "chat_id": message.chat.id,
                "audio": af,
                "title": title[:64],
                "caption": caption[:900],
                "parse_mode": "Markdown",
                "reply_to_message_id": message.message_id,
                "timeout": 120,
            }
            if performer:
                kwargs["performer"] = performer[:64]
            if duration:
                kwargs["duration"] = int(duration)
            if thumb:
                kwargs["thumbnail"] = thumb
            try:
                sent = bot.send_audio(**kwargs)
            except TypeError:
                kwargs.pop("thumbnail", None)
                sent = bot.send_audio(**kwargs)
            except Exception:
                kwargs.pop("parse_mode", None)
                kwargs.pop("thumbnail", None)
                af.seek(0)
                sent = bot.send_audio(**kwargs)

        try:
            if sent is not None:
                repo.mark_bot_media_message(message.chat.id, sent.message_id, kind="music")
        except Exception:
            pass

        if status:
            try:
                bot.delete_message(message.chat.id, status.message_id)
            except Exception:
                pass
        METRICS["handled"] += 1
    except Exception:
        log.error("SONG HANDLER ERROR", exc_info=True)
        if status:
            try:
                bot.edit_message_text(
                    "❌ خطا در دانلود یا ارسال آهنگ رخ داد.",
                    chat_id=message.chat.id,
                    message_id=status.message_id,
                )
            except Exception:
                pass
        else:
            _safe_reply_to(bot, message, "❌ خطا در دانلود آهنگ رخ داد.")
    finally:
        if result and result.get("outdir"):
            shutil.rmtree(result["outdir"], ignore_errors=True)


# =========================
# Explicit Slash Commands
# =========================
@bot.message_handler(commands=["rate", "arz"])
def handle_rate_command(message):
    parts = (message.text or "").split(maxsplit=1)
    arg = parts[1].strip() if len(parts) > 1 else "دلار"
    q = rates_svc.parse_rate_query(arg)
    if not q:
        _safe_reply_to(
            bot,
            message,
            "💱 **نرخ لحظه‌ای ارز، طلا، سکه و رمزارز**\n\n"
            "نمونه‌ها (حتی بدون دستور در گروه یا پی‌وی):\n"
            "• `دلار` · `تتر` · `یورو` · `یوان چین` · `CNY`\n"
            "• `23 دلار` · `100 یورو به دلار` · `5 میلیون تومان به تتر`\n"
            "• `طلا` · `سکه امامی` · `نقره` · `بیت‌کوین`",
            parse_mode="Markdown",
        )
        return
    _execute_rate(message, q, explicit=True)


@bot.message_handler(commands=["weather"])
def handle_weather_command(message):
    parts = (message.text or "").split(maxsplit=1)
    arg = parts[1].strip() if len(parts) > 1 else ""
    if not arg:
        _safe_reply_to(
            bot,
            message,
            "🌤 **وضعیت آب‌وهوا**\n\n"
            "مثال: `/weather تهران` یا `/weather London`\n"
            "همچنین می‌توانید مستقیم بنویسید: `هوای شیراز` یا `آب و هوای لندن`",
            parse_mode="Markdown",
        )
        return
    _execute_weather(message, arg, explicit=True)


@bot.message_handler(commands=["prayer", "owghat"])
def handle_prayer_command(message):
    parts = (message.text or "").split(maxsplit=1)
    arg = parts[1].strip() if len(parts) > 1 else "تهران"
    _execute_prayer(message, arg, explicit=True)


@bot.message_handler(commands=["song", "music"])
def handle_song_command(message):
    parts = (message.text or "").split(maxsplit=1)
    arg = parts[1].strip() if len(parts) > 1 else ""
    if not arg:
        _safe_reply_to(
            bot,
            message,
            "🎵 **دانلود آهنگ**\n\n"
            "مثال: `/song شادمهر تقدیر` یا `/song Blinding Lights`\n"
            "همچنین می‌توانید مستقیم بنویسید: `آهنگ تقدیر از شادمهر` یا `اهنگ برف`",
            parse_mode="Markdown",
        )
        return
    _execute_song(message, arg, explicit=True)


@bot.message_handler(commands=["img", "image", "images"])
def handle_image_search_command(message):
    parts = (message.text or "").split(maxsplit=1)
    arg = parts[1].strip() if len(parts) > 1 else ""
    if not arg:
        _safe_reply_to(
            bot,
            message,
            "🖼 **جستجوی تصویر در وب**\n\n"
            "مثال:\n"
            "• `/img هلو کیتی`\n"
            "• `/img 3 Tokyo night`\n"
            "همچنین می‌توانید مستقیم بنویسید: `2 تا عکس از هلو کیتی بفرست` یا `عکس برج میلاد پیدا کن`",
            parse_mode="Markdown",
        )
        return
    cnt = img_search_svc.extract_requested_image_count(arg, default=1)
    # Strip leading count if user wrote `/img 3 hello kitty`
    clean_q = re.sub(r"^[0-9۰-۹]{1,2}\s+(?:تا\s+)?", "", arg).strip() or arg
    img_search_svc.run_image_search(bot, message, clean_q, count=cnt)


# =========================
# Ambient Natural-Language Utilities (Groups & Private Chats)
# =========================
@bot.message_handler(func=_is_ambient_utility_message, content_types=["text"])
def handle_ambient_utility(message):
    detected = _detect_ambient_kind(message.text or "")
    if not detected:
        return
    kind, payload = detected
    if kind == "rate":
        _execute_rate(message, payload, explicit=False)
    elif kind == "weather":
        _execute_weather(message, payload, explicit=False)
    elif kind == "prayer":
        _execute_prayer(message, payload, explicit=False)
    elif kind == "song":
        _execute_song(message, payload, explicit=False)
    elif kind == "image_search":
        img_search_svc.run_image_search(
            bot,
            message,
            payload["query"],
            count=payload.get("count", 1),
        )

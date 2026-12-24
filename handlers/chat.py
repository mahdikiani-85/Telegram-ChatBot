import base64
import logging
import os
import random
import re
import secrets
import shutil
import threading
import time
import traceback

from telebot import types

from ai import agnes, agnes_vision, llm_usage_context
from bots import (
    admin_notifier,
    bot,
    bot_light,
    get_bot_identity,
    get_bot_light_identity,
)
from config import TELEGRAM_FILE_BASE_URL, TELEGRAM_TOKEN
from db import repo
from handlers.shared import (
    _resolve_private_session,
    extract_text_from_message,
    is_admin,
)
from infra import HTTP
from limits import rate_limiter, spam_tracker
from metrics import METRICS
from services import decision_api as decision_svc
from services import filegen as filegen_svc
from services import inputs as input_svc
from services import panel_settings as ps
from services import personas as persona_svc
from services import reactions as reactions_svc
from services.debate import (
    extract_debate_topic,
    is_debate_active,
    is_debate_trigger,
    start_debate,
    stop_all_debates,
)
from services.memory import (
    FACT_GROUP_MIN_LEN,
    FACT_MIN_TEXT_LEN,
    _inject_user_profile,
    build_context,
    build_context_light,
    fact_extractor,
    maybe_summarize,
)
from services.search import inject_search_context, maybe_web_search_with_status
from services.streaming import (
    _consume_active_request,
    _handle_stop_callback_generic,
    _handle_stop_generic,
    _handle_stopped_generation_generic,
    _register_active_request,
    _safe_reply_to,
    begin_stream_session,
    finalize_message,
    finalize_message_generic,
    finalize_stopped_message,
    finalize_stopped_message_generic,
    rate_limited_reply,
    send_error_to_stream,
    stream_to_telegram,
    stream_to_telegram_generic,
)
from services.url_inspector import inject_url_context, inspect_urls_for_turn
from sessions import _ai_action_sessions
from timeutil import iran_now

log = logging.getLogger("L-bot")


def should_respond(message):
    """Private chat OR group-with-mention OR group-reply-to-bot OR group-with-name-call. Else silent."""
    try:
        if message.chat.type == "private":
            return True
        identity = get_bot_identity()
        bot_username, bot_id = identity["username"], identity["id"]
        if not bot_username or not bot_id:
            return False
        raw_text = extract_text_from_message(message)
        is_mentioned = f"@{bot_username}" in raw_text.lower()
        is_reply_to_bot = bool(
            message.reply_to_message
            and message.reply_to_message.from_user
            and message.reply_to_message.from_user.id == bot_id
        )
        if raw_text:
            stripped = raw_text.strip()
            if stripped == "L" or stripped == "ال":
                return True
            if stripped.startswith("L"):
                if len(stripped) == 1 or stripped[1] in ' \t\n\r\f\v':
                    return True
            elif stripped.startswith("ال"):
                if len(stripped) == 2 or stripped[2] in ' \t\n\r\f\v':
                    return True
        return is_mentioned or is_reply_to_bot
    except Exception:
        log.error("should_respond error", exc_info=True)
        return False

# =========================
# Name Call Detection Responses
# =========================
PERSIAN_NAME_RESPONSES = [
    "بله؟ چه خبره؟", "در خدمتتم.", "گوشم به حرفت هست.", "چی میخوای؟", "بفرما.",
    "حاضرم.", "چه کاره‌ای؟", "میگم؟", "بله، دارم گوش میدم.", "چطور میتونم کمکت کنم؟",
    "بگو چی شده؟", "وسط یک پرونده مهم هستم، کاری پیش اومده؟", "دقیق و سریع در خدمتتم.",
    "چه خبرا؟", "حرفتو بزن.", "گفتنته؟", "بله، چی؟", "در انتظار دستورت هستم.",
    "چه میخوای بگی؟", "گوش دارم.", "چی؟", "بله، چی شده؟", "در خدمت شما هستم.",
    "بفرماید.", "چه کار دارید؟", "حاضر و آماده‌ام.", "چطور میتونم کمک کنم؟",
    "بگو چی میخوای؟", "گوش میدم.", "چه خبره؟", "بله؟", "در خدمت شما.",
    "چه میخوای؟", "حرفتو بزن.", "گفتنته؟",
]

def is_name_call(text):
    """Check if the text is exactly 'L' or 'ال' or starts with 'L ' or 'ال '."""
    if not text:
        return False, None

    stripped = text.strip()
    if stripped == "L" or stripped == "ال":
        return True, stripped

    if stripped.startswith("L"):
        if len(stripped) == 1 or stripped[1] in ' \t\n\r\f\v':
            return True, "L"
    elif stripped.startswith("ال"):
        if len(stripped) == 2 or stripped[2] in ' \t\n\r\f\v':
            return True, "ال"

    return False, None

_DIGEST_HEADING_PREFIXES = ("پرونده خبری ", "Daily News Digest ")

_AI_CHAT_CALLBACK_PREFIXES = ("aiact_", "stopstream_")

_NON_CHAT_BOT_PREFIXES = (
    "پرونده خبری ",
    "Daily News Digest ",
    "🎮 سالن بازی",
    "🎮 بازی‌ها",
    "🔔 یادآوری",
    "🔔 لیست یادآوری",
    "⚠️ Deadline Expired",
    "📋 Active Todo",
    "📋 لیست کارهای",
    "📋 خلاصه‌ی ",
    "📝 New Todo",
    "📝 Task:",
    "✅ Task Added",
    "✅ یادآوری ثبت شد",
    "📅 Set Deadline",
    "☠️ Expired Tasks",
    "🕵️ سلام! من ال",
    "🕵️ من ال (L) هستم",
    "🕵️ سلام به همه! من ال",
    "🎭 انتخاب شخصیت",
    "📖 راهنمای سریع",
    "📖 راهنمای استفاده از سرویس ترجمه",
    "🗂 گفتوگوهای شما",
    "🗂 هنوز گفتوگویی نداری",
    "💎 اشتراک ویژه",
    "💎 مدیریت اشتراک",
    "🎁 دعوت از دوستان",
    "🧠 انتخاب مدل",
    "📊 آمار سیستم",
    "⚙️ پنل مدیریت",
    "💱 ",
    "🌤 ",
    "🕌 ",
    "🎵 ",
    "🎨 خروجی ساخت تصویر",
    "خروجی پردازش تصویر:",
    "📦 پروژه کد آماده شد",
    "💻 فایل کد آماده شد",
    "🎉 پرداخت با موفقیت",
    "🎉 تبریک!",
    "🔒 عضویت",
    "⛔ ",
    "🚫 ",
    "⏹ ",
    "🗣 پرونده‌ها الان سشنی شدند",
    "تمام مدارک، شواهد و حافظه این گفتوگو پاکسازی شد",
    "رفتار تو تمرکز من را به هم میزند",
    "شما صلاحیت دسترسی به این پرونده",
)


def _has_non_chat_inline_keyboard(replied) -> bool:
    """True when `replied` carries an inline keyboard belonging to a UI menu,
    wizard, reminder alarm, game launcher, Force-Join, or utility rather than
    an AI chat reply (whose only inline buttons are `aiact_*` / `stopstream_*`)."""
    rm = getattr(replied, "reply_markup", None)
    rows = getattr(rm, "inline_keyboard", None) if rm is not None else None
    if not rows:
        return False
    for row in rows:
        for btn in row or ():
            if (
                getattr(btn, "url", None)
                or getattr(btn, "web_app", None)
                or getattr(btn, "switch_inline_query", None)
                or getattr(btn, "switch_inline_query_current_chat", None)
                or getattr(btn, "pay", None)
            ):
                return True
            cb = getattr(btn, "callback_data", None)
            if cb and not str(cb).startswith(_AI_CHAT_CALLBACK_PREFIXES):
                return True
    return False


def _has_explicit_bot_call(raw_text: str, bot_username: str = "") -> bool:
    """True when the user explicitly addresses L at the start (`L` / `ال`) or
    via `@BotUsername` — used to override the non-chat reply block."""
    if not raw_text:
        return False
    if is_name_call(raw_text)[0]:
        return True
    if bot_username and f"@{bot_username.lower()}" in raw_text.lower():
        return True
    return False


def _has_explicit_light_call(raw_text: str, light_username: str = "") -> bool:
    """True when the user explicitly addresses Light at the start (`لایت` / `Light`)
    or via `@LightUsername`."""
    if not raw_text:
        return False
    stripped = raw_text.strip()
    if stripped == "لایت" or stripped.lower() == "light":
        return True
    if stripped.startswith("لایت") and (len(stripped) == 4 or stripped[4] in " \t\n\r\f\v"):
        return True
    if stripped.lower().startswith("light") and (len(stripped) == 5 or stripped[5] in " \t\n\r\f\v"):
        return True
    if light_username and f"@{light_username.lower()}" in raw_text.lower():
        return True
    return False


def _replied_text_for_reaction(replied) -> str:
    """Extract concise text/caption (or media label) of `replied` for Gemini
    Decision 2 reaction context."""
    if replied is None:
        return ""
    txt = (getattr(replied, "text", None) or getattr(replied, "caption", None) or "").strip()
    if txt:
        return txt[:700]
    if getattr(replied, "video", None):
        return "[ویدیو ارسال‌شده توسط ربات]"
    if getattr(replied, "photo", None):
        return "[تصویر ارسال‌شده توسط ربات]"
    if getattr(replied, "audio", None) or getattr(replied, "voice", None):
        return "[فایل صوتی ارسال‌شده توسط ربات]"
    if getattr(replied, "document", None):
        return "[فایل ارسال‌شده توسط ربات]"
    if getattr(replied, "animation", None):
        return "[گیف ارسال‌شده توسط ربات]"
    return ""


def _is_ignored_bot_reply(message, bot_id=None):
    """True when the user is replying to a non-chat bot message that should NOT
    trigger an AI text reply (unless the user explicitly calls `L`/`ال`):
    menus (`/play`, `/start`, `/mode`, `/session`, `/vip`, `/model`, `/admin`),
    reminders & todo alarms/wizards/lists, utility cards, re-uploaded media,
    Daily News Digests, Arena cards, Force-Join/system notices, etc."""
    replied = getattr(message, "reply_to_message", None)
    if not replied:
        return False

    try:
        if repo.is_bot_media_message(str(message.chat.id), replied.message_id):
            return True
    except Exception:
        pass

    try:
        from handlers.surfaces import is_guest_ig_media
        if is_guest_ig_media(replied):
            return True
    except Exception:
        pass

    from_id = getattr(getattr(replied, "from_user", None), "id", None)
    via_id = getattr(getattr(replied, "via_bot", None), "id", None)
    has_media = bool(
        getattr(replied, "video", None)
        or getattr(replied, "photo", None)
        or getattr(replied, "animation", None)
        or getattr(replied, "document", None)
        or getattr(replied, "audio", None)
        or getattr(replied, "voice", None)
        or getattr(replied, "sticker", None)
        or getattr(replied, "invoice", None)
    )
    if bot_id and has_media and (via_id == bot_id or from_id == bot_id):
        return True

    if bot_id and from_id == bot_id:
        if _has_non_chat_inline_keyboard(replied):
            return True
        raw_replied_text = getattr(replied, "text", None) or ""
        normalized_text = re.sub(r"[\*_`]+", "", raw_replied_text).lstrip()
        if normalized_text.startswith(_NON_CHAT_BOT_PREFIXES):
            return True

    return False


_REPLIED_LLM_MAX_CHARS = 3500
_REPLIED_MEM_MAX_CHARS = 240


def _replied_sender_label(replied, bot_id=None) -> str:
    """Human-readable label for the author of a replied-to message."""
    fu = getattr(replied, "from_user", None)
    if fu is not None:
        if bot_id and getattr(fu, "id", None) == bot_id:
            return "خودت (ربات)"
        first = (getattr(fu, "first_name", None) or "").strip()
        last = (getattr(fu, "last_name", None) or "").strip()
        full = f"{first} {last}".strip()
        if full:
            return full
        uname = (getattr(fu, "username", None) or "").strip()
        if uname:
            return f"@{uname}"
    for attr in ("sender_chat", "forward_from_chat"):
        ch = getattr(replied, attr, None)
        title = (getattr(ch, "title", None) or "").strip() if ch is not None else ""
        if title:
            return f"کانال {title}"
    return "کاربر دیگر"


def _extract_replied_context(message, bot_id=None) -> dict:
    """Inspect `message.reply_to_message` (and optional partial `message.quote`)
    so the bot sees non-bot group/DM messages the user replied to — including
    text, captions, quoted snippets, photos, voice/audio, and documents."""
    replied = getattr(message, "reply_to_message", None)
    quote_obj = getattr(message, "quote", None)
    quote_text = (getattr(quote_obj, "text", None) or "").strip() if quote_obj is not None else ""
    if replied is None and not quote_text:
        return {
            "present": False,
            "sender": "",
            "text": "",
            "quote": "",
            "photo_file_id": None,
            "has_media": False,
            "has_analyzable": False,
            "llm_block": "",
            "memory_tag": "",
        }

    sender = _replied_sender_label(replied, bot_id=bot_id) if replied is not None else "پیام قبلی"
    rep_text = (
        (getattr(replied, "text", None) or getattr(replied, "caption", None) or "").strip()
        if replied is not None else ""
    )
    has_voice = bool(replied and (getattr(replied, "voice", None) or getattr(replied, "audio", None)))
    has_doc = bool(replied and getattr(replied, "document", None))
    rep_photos = getattr(replied, "photo", None) if replied is not None else None
    photo_file_id = None
    if getattr(message, "content_type", None) != "photo" and rep_photos:
        try:
            photo_file_id = rep_photos[-1].file_id
        except Exception:
            photo_file_id = None

    has_analyzable = bool(rep_text or quote_text or photo_file_id or has_voice or has_doc)

    # Build rich prompt prefix for THIS turn
    block_lines = []
    if rep_text:
        trimmed = rep_text[:_REPLIED_LLM_MAX_CHARS]
        if len(rep_text) > _REPLIED_LLM_MAX_CHARS:
            trimmed = trimmed.rstrip() + " ..."
        block_lines.append(f"[پیامی که کاربر روی آن ریپلای زده — فرستنده: {sender}]:\n{trimmed}")
    elif photo_file_id:
        block_lines.append(f"[کاربر روی یک تصویر از «{sender}» ریپلای زده است؛ تصویر پیوست شده است.]")

    if quote_text and quote_text != rep_text:
        block_lines.append(f"[بخش انتخاب‌شده (Quote) توسط کاربر]:\n{quote_text[:1500]}")

    llm_block = "\n\n".join(block_lines)

    # Compact memory tag for SQLite history (keeps follow-ups coherent without bloat)
    mem_src = quote_text or rep_text
    if mem_src:
        snippet = re.sub(r"\s+", " ", mem_src)[:_REPLIED_MEM_MAX_CHARS]
        if len(mem_src) > _REPLIED_MEM_MAX_CHARS:
            snippet = snippet.rstrip() + "..."
        memory_tag = f"[در پاسخ به پیام {sender}: «{snippet}»]"
    elif photo_file_id:
        memory_tag = f"[در پاسخ به تصویر {sender}]"
    else:
        memory_tag = ""

    return {
        "present": True,
        "sender": sender,
        "text": rep_text,
        "quote": quote_text,
        "photo_file_id": photo_file_id,
        "has_media": bool(photo_file_id or has_voice or has_doc),
        "has_analyzable": has_analyzable,
        "llm_block": llm_block,
        "memory_tag": memory_tag,
    }


def _download_photo_as_image_part(bot_instance, file_id: str, chat_id):
    """Download a Telegram photo `file_id` and return OpenAI-compatible
    `image_url` dict, or None on failure."""
    try:
        file_info = bot_instance.get_file(file_id)
        direct_url = TELEGRAM_FILE_BASE_URL.format(TELEGRAM_TOKEN, file_info.file_path)
        img_response = HTTP.get(direct_url, timeout=30)
        if img_response.status_code == 200 and len(img_response.content) > 100:
            raw_content = img_response.content
            log.info("Photo downloaded: %d bytes for chat %s", len(raw_content), chat_id)
            encoded_image = base64.b64encode(raw_content).decode("utf-8")
            return {
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{encoded_image}"},
            }
        log.error("Photo download failed: status=%d, size=%d",
                  img_response.status_code, len(img_response.content))
    except Exception as photo_err:
        log.error("Photo download exception: %s", photo_err, exc_info=True)
    return None


# =========================
# Chat & Memory System (summarization + streaming)
# =========================
@bot.message_handler(content_types=["text", "photo", "voice", "audio", "document"])
def handle_all_messages(message):
    if message.text and message.text.startswith("/"):
        return

    if not should_respond(message):
        return

    # Replying to a non-chat bot message (menus like /play, reminders/wizards,
    # media downloads, digests, utility cards, system notices, etc.) does NOT
    # trigger an AI text reply unless the user explicitly calls L / ال (or @bot).
    # Without an explicit call, only evaluate the reply + replied message for a
    # smart Telegram reaction via Gemini Decision 2.
    identity = get_bot_identity()
    bot_username = (identity.get("username") or "") if isinstance(identity, dict) else ""
    bot_id = identity.get("id") if isinstance(identity, dict) else None
    raw_text = extract_text_from_message(message)
    if _is_ignored_bot_reply(message, bot_id) and not _has_explicit_bot_call(raw_text, bot_username):
        reactions_svc.maybe_react_to_message(
            bot,
            message,
            raw_text,
            replied_text=_replied_text_for_reaction(getattr(message, "reply_to_message", None)),
            allow_none=True,
        )
        return

    try:
        turn_born = time.time()  # resurrection guard: post-reset saves are dropped

        if message.content_type == "text" and raw_text and is_debate_trigger(raw_text):
            # Ambient trigger: silent in groups when disabled, rate-limited
            # notice in private; admins exempt. No fall-through (handled).
            if not ps.feature_gate_message(bot, message, "debate", explicit=False,
                                           chat_id=str(message.chat.id)):
                return
            topic = extract_debate_topic(raw_text)
            if topic:
                start_debate(message, topic)
                return

        if is_debate_active(str(message.chat.id)):
            return

        replied_ctx = _extract_replied_context(message, bot_id=bot_id)

        if message.content_type == "text" and raw_text:
            is_call, name_used = is_name_call(raw_text)
            if is_call:
                stripped = raw_text.strip()
                if stripped == "L" or stripped == "ال":
                    if replied_ctx["has_analyzable"]:
                        raw_text = ""
                    else:
                        response = random.choice(PERSIAN_NAME_RESPONSES)
                        _safe_reply_to(bot, message, response, mark_non_chat=False)
                        return
                elif stripped.startswith("L ") or stripped.startswith("L\t") or stripped.startswith("L\n"):
                    raw_text = stripped[1:].lstrip()
                elif stripped.startswith("ال ") or stripped.startswith("ال\t") or stripped.startswith("ال\n"):
                    raw_text = stripped[2:].lstrip()
                else:
                    raw_text = stripped

        uid = message.from_user.id
        if not is_admin(uid):
            spam_key = f"{message.chat.id}_{uid}"
            action, value = spam_tracker.check(spam_key)
            if action == "muted":
                _safe_reply_to(bot,
                    message,
                    f"{value} ثانیه دیگر من تو را به خاطر زیاده گویی هایت نادیده میگیرم",
                )
                return
            if action == "warn":
                _safe_reply_to(bot, message, "رفتار تو تمرکز من را به هم میزند، ۱ دقیقه سکوت کن.")
                return

        if not ps.feature_gate_message(bot, message, "chat", explicit=False,
                                       chat_id=str(message.chat.id)):
            return

        # Detect voice/audio or document either sent directly OR replied-to in a group/DM
        replied_msg = getattr(message, "reply_to_message", None)
        voice_obj = None
        voice_is_reply = False
        doc_obj = None
        if message.content_type == "voice" and getattr(message, "voice", None):
            voice_obj = message.voice
        elif message.content_type == "audio" and getattr(message, "audio", None):
            voice_obj = message.audio
        elif message.content_type == "document" and getattr(message, "document", None):
            doc_obj = message.document
        elif message.content_type == "text" and replied_msg is not None:
            if getattr(replied_msg, "voice", None):
                voice_obj = replied_msg.voice
                voice_is_reply = True
            elif getattr(replied_msg, "audio", None):
                voice_obj = replied_msg.audio
                voice_is_reply = True
            elif getattr(replied_msg, "document", None):
                doc_obj = replied_msg.document

        is_photo_turn = (
            message.content_type == "photo"
            or (voice_obj is None and doc_obj is None and bool(replied_ctx["photo_file_id"]))
        )
        category = "vision" if is_photo_turn else "chat"
        if not rate_limited_reply(message, category):
            return

        clean_text = raw_text
        if bot_username and f"@{bot_username}" in clean_text.lower():
            clean_text = re.sub(f"@{bot_username}", "", clean_text, flags=re.IGNORECASE)
        clean_text = clean_text.strip()
        if is_photo_turn and not clean_text:
            clean_text = "این تصویر را آنالیز کن و تمام جزئیات منطقی‌اش را بیرون بکش."
        elif not clean_text and replied_ctx["has_analyzable"] and voice_obj is None and doc_obj is None:
            clean_text = "این پیام را بررسی و تحلیل کن."

        # Single-pass Gemini Decision 2 router (when enabled & key configured):
        # One fast zero-output-token call decides action route, web search,
        # Tavily topic/time_range, image_count, and worth_remembering.
        turn_decision = None
        if (
            message.content_type == "text"
            and not is_photo_turn
            and voice_obj is None
            and doc_obj is None
            and clean_text
            and "http://" not in clean_text.lower()
            and "https://" not in clean_text.lower()
        ):
            turn_decision = decision_svc.decide_turn(
                clean_text,
                replied_text=replied_ctx["text"],
                has_url=False,
                is_doc=False,
                allow_actions=True,
            )
            if turn_decision is not None and turn_decision.get("reaction_only"):
                reactions_svc.maybe_react_to_message(
                    bot,
                    message,
                    clean_text,
                    replied_text=replied_ctx["text"],
                    allow_none=False,
                )
                return
            gen_intent = (
                filegen_svc.detect_generation_intent(clean_text, decision_hint=turn_decision)
                if turn_decision is not None
                else filegen_svc.detect_generation_intent(clean_text)
            )
            gkind = gen_intent.get("intent", "none")
            if gkind == "image":
                img_prompt = gen_intent.get("prompt") or clean_text
                if replied_ctx["text"] and len(img_prompt) < 60:
                    img_prompt = f"{img_prompt} — based on: {replied_ctx['text'][:400]}"
                if filegen_svc.run_image_generation(bot, message, img_prompt):
                    METRICS["handled"] += 1
                    return
            elif gkind == "image_search":
                from services import image_search as img_search_svc

                search_q = gen_intent.get("prompt") or clean_text
                search_cnt = int(gen_intent.get("count") or 1)
                if img_search_svc.run_image_search(bot, message, search_q, count=search_cnt):
                    return
            elif gkind in ("pdf", "code"):
                gen_prompt = clean_text
                if replied_ctx["text"]:
                    gen_prompt = f"محتوای پیام مرجع:\n{replied_ctx['text'][:3500]}\n\nدرخواست کاربر:\n{clean_text}"
                status_msg = None
                artifact = None
                try:
                    user_gen_client = None
                    try:
                        from services import llm_profiles as llm_prof

                        user_gen_client, _ = llm_prof.resolve_chat_client_for_user(message.from_user.id)
                    except Exception:
                        user_gen_client = None

                    try:
                        bot.send_chat_action(message.chat.id, "upload_document")
                    except Exception:
                        pass
                    status_label = "📄 در حال طراحی و ساخت فایل PDF" if gkind == "pdf" else "💻 در حال تولید کد و ساخت فایل"
                    status_msg = _safe_reply_to(bot, message, status_label)

                    if gkind == "pdf":
                        artifact = filegen_svc.generate_pdf_artifact(
                            gen_prompt, title_hint=gen_intent.get("title") or "", client=user_gen_client,
                        )
                    else:
                        artifact = filegen_svc.generate_code_artifact(gen_prompt, client=user_gen_client)

                    if not artifact or not os.path.isfile(artifact["path"]):
                        err_msg = "❌ ساخت فایل ناموفق بود. لطفاً درخواست را دقیق‌تر توضیح دهید."
                        if status_msg:
                            try:
                                bot.edit_message_text(err_msg, chat_id=message.chat.id, message_id=status_msg.message_id)
                            except Exception:
                                _safe_reply_to(bot, message, err_msg)
                        else:
                            _safe_reply_to(bot, message, err_msg)
                        return

                    if gkind == "pdf":
                        cap = f"📄 **{artifact['title']}**\n`{artifact['filename']}`"
                    else:
                        flist = artifact.get("file_list") or []
                        header = "📦 **پروژه کد آماده شد**" if artifact.get("is_zip") else "💻 **فایل کد آماده شد**"
                        parts_cap = [header]
                        if artifact.get("summary"):
                            parts_cap.append(artifact["summary"][:500])
                        if flist:
                            shown = "\n".join(f"• `{f}`" for f in flist[:10])
                            if len(flist) > 10:
                                shown += f"\n• و {len(flist) - 10} فایل دیگر"
                            parts_cap.append(f"**فایل‌ها:**\n{shown}")
                        cap = "\n\n".join(parts_cap)

                    with open(artifact["path"], "rb") as df:
                        try:
                            sent_doc = bot.send_document(
                                chat_id=message.chat.id,
                                document=df,
                                visible_file_name=artifact["filename"],
                                caption=cap[:980],
                                parse_mode="Markdown",
                                reply_to_message_id=message.message_id,
                                timeout=120,
                            )
                        except TypeError:
                            df.seek(0)
                            sent_doc = bot.send_document(
                                chat_id=message.chat.id,
                                document=df,
                                caption=cap[:980],
                                parse_mode="Markdown",
                                reply_to_message_id=message.message_id,
                                timeout=120,
                            )
                        except Exception:
                            df.seek(0)
                            sent_doc = bot.send_document(
                                chat_id=message.chat.id,
                                document=df,
                                caption=cap[:980],
                                reply_to_message_id=message.message_id,
                                timeout=120,
                            )
                    if status_msg:
                        try:
                            bot.delete_message(message.chat.id, status_msg.message_id)
                        except Exception:
                            pass
                    reactions_svc.mark_non_chat_message(sent_doc, kind="filegen")
                    METRICS["handled"] += 1
                    return
                finally:
                    if artifact and artifact.get("outdir"):
                        shutil.rmtree(artifact["outdir"], ignore_errors=True)

        # Pre-flight validation for voice/doc before starting streaming session
        if voice_obj is not None:
            duration = getattr(voice_obj, "duration", 0) or 0
            if duration > input_svc.VOICE_MAX_SECONDS:
                _safe_reply_to(
                    bot, message,
                    f"⚠️ طول ویس بیش از سقف مجاز ({input_svc.VOICE_MAX_SECONDS // 60} دقیقه) است.",
                )
                return
        elif doc_obj is not None:
            d_name_chk = getattr(doc_obj, "file_name", None) or "document.txt"
            d_mime_chk = getattr(doc_obj, "mime_type", None) or ""
            if not input_svc.is_supported_document(d_name_chk, d_mime_chk):
                _safe_reply_to(
                    bot, message,
                    "⚠️ فرمت این فایل پشتیبانی نمی‌شود.\n"
                    "فرمت‌های پشتیبانی‌شده: `PDF`, `DOCX`, `XLSX`, `CSV`, `TXT`, `MD`, `JSON` و فایل‌های کد (`py`, `js`, `ts`, `html`, `sql`, ...).",
                    parse_mode="Markdown",
                )
                return

        llm_turn_text = None  # optional expanded payload for THIS turn (doc / replied context)
        user_first_name = message.from_user.first_name or "مظنون"

        bot.send_chat_action(message.chat.id, "typing")
        req_entry, progress = begin_stream_session(
            bot, message, title="در حال پردازش", reply_fn=_safe_reply_to,
        )
        try:
            if voice_obj is not None:
                v_step = progress.add_step("در حال گوش دادن و تبدیل ویس به متن")
                v_fid = getattr(voice_obj, "file_id", None)
                v_size = getattr(voice_obj, "file_size", 0) or 0
                v_name = getattr(voice_obj, "file_name", None) or "voice.ogg"
                v_mime = getattr(voice_obj, "mime_type", None) or "audio/ogg"
                raw_audio, dl_err = input_svc.download_telegram_file(
                    bot, v_fid, input_svc.VOICE_MAX_BYTES, file_size_hint=v_size,
                )
                if not raw_audio:
                    send_error_to_stream(bot, message, progress.placeholder_id, dl_err)
                    return
                if progress.is_cancelled():
                    finalize_stopped_message(message, progress.placeholder_id, None)
                    return
                transcript, tr_err = input_svc.transcribe_audio(raw_audio, filename=v_name, mime_type=v_mime)
                if not transcript:
                    send_error_to_stream(bot, message, progress.placeholder_id, tr_err)
                    return
                clean_text = input_svc.format_voice_for_prompt(
                    transcript, user_caption=clean_text, is_reply_to_other=voice_is_reply,
                )
                progress.finish_step(v_step, text="ویس دریافت و به متن تبدیل شد", status="done")

            elif doc_obj is not None:
                d_fid = getattr(doc_obj, "file_id", None)
                d_size = getattr(doc_obj, "file_size", 0) or 0
                d_name = getattr(doc_obj, "file_name", None) or "document.txt"
                d_mime = getattr(doc_obj, "mime_type", None) or ""
                d_step = progress.add_step("در حال خواندن فایل", detail=d_name[:40])
                raw_doc, dl_err = input_svc.download_telegram_file(
                    bot, d_fid, input_svc.DOC_MAX_BYTES, file_size_hint=d_size,
                )
                if not raw_doc:
                    send_error_to_stream(bot, message, progress.placeholder_id, dl_err)
                    return
                if progress.is_cancelled():
                    finalize_stopped_message(message, progress.placeholder_id, None)
                    return
                doc_text, _meta, ex_err = input_svc.extract_document_text(raw_doc, d_name, d_mime)
                if not doc_text:
                    send_error_to_stream(bot, message, progress.placeholder_id, ex_err)
                    return
                llm_turn_text = f"[{user_first_name}]: " + input_svc.format_document_for_prompt(
                    d_name, doc_text, user_instruction=clean_text,
                )
                clean_text = f"[فایل {d_name}] {clean_text}" if clean_text else f"[فایل {d_name}] تحلیل و خلاصه فایل"
                progress.finish_step(d_step, text="محتوای فایل استخراج شد", detail=d_name[:40], status="done")
            else:
                progress.push(force=True)

            memory_id = str(message.chat.id)
            if message.chat.type == "private":
                _sid, memory_id = _resolve_private_session(message.from_user.id, clean_text)

            # Long-term memory: queue this turn for fact extraction
            # When Gemini Decision 2 ran, skip trivial/search-only turns that aren't worth remembering.
            if message.content_type == "text" and clean_text and voice_obj is None and doc_obj is None:
                group_bar = FACT_GROUP_MIN_LEN if message.chat.type != "private" else 0
                if len(clean_text.strip()) >= max(FACT_MIN_TEXT_LEN, group_bar):
                    should_queue_fact = (
                        True if turn_decision is None else bool(turn_decision.get("worth_remembering", True))
                    )
                    if should_queue_fact:
                        fact_extractor.submit(message.chat.id, message.from_user, clean_text)

            # Attach compact reply summary to saved history & full reply block to this turn's prompt
            if replied_ctx["memory_tag"] and voice_obj is None and doc_obj is None:
                tagged_user_text = f"[{user_first_name}] {replied_ctx['memory_tag']}: {clean_text}"
            else:
                tagged_user_text = f"[{user_first_name}]: {clean_text}"

            if replied_ctx["llm_block"] and llm_turn_text is None and voice_obj is None and doc_obj is None:
                llm_turn_text = f"{replied_ctx['llm_block']}\n\n[{user_first_name}]: {clean_text}"

            image_part = None
            if is_photo_turn:
                p_step = progress.add_step("در حال دریافت تصویر")
                photo_fid = (
                    message.photo[-1].file_id
                    if message.content_type == "photo"
                    else replied_ctx["photo_file_id"]
                )
                image_part = _download_photo_as_image_part(bot, photo_fid, message.chat.id)
                if image_part is None:
                    send_error_to_stream(
                        bot, message, progress.placeholder_id,
                        "⚠️ قادر به دریافت تصویر نیستم. لطفاً دوباره تلاش کنید.",
                    )
                    return
                progress.finish_step(p_step, text="تصویر دریافت شد", status="done")
                if turn_decision is None and decision_svc.is_active():
                    turn_decision = decision_svc.decide_turn(
                        clean_text,
                        replied_text=replied_ctx["text"],
                        image_part=image_part,
                        has_url=("http://" in clean_text.lower() or "https://" in clean_text.lower()),
                        is_doc=False,
                        allow_actions=False,
                    )

            if progress.is_cancelled():
                finalize_stopped_message(message, progress.placeholder_id, None)
                return

            user_msg_row = ps.save_memory_guarded(
                memory_id, "user", tagged_user_text, message.from_user.id, turn_born)

            # Hybrid URL & GitHub inspection + Web search (with live Persian progress steps)
            url_context = ""
            url_ok_count = 0
            if doc_obj is None and not progress.is_cancelled():
                url_context, url_ok_count, _url_fail = inspect_urls_for_turn(
                    clean_text,
                    replied_text=replied_ctx["text"],
                    progress=progress,
                )

            if progress.is_cancelled():
                if user_msg_row:
                    try:
                        repo.delete_message_by_id(user_msg_row)
                    except Exception:
                        pass
                finalize_stopped_message(message, progress.placeholder_id, None)
                return

            search_context = ""
            if doc_obj is None and url_ok_count == 0 and not progress.is_cancelled():
                search_input = clean_text
                if turn_decision is None and replied_ctx["text"] and len(clean_text) < 120:
                    search_input = f"{replied_ctx['text'][:350]}\n{clean_text}"
                search_context = maybe_web_search_with_status(
                    bot,
                    message.chat.id,
                    progress.placeholder_id,
                    search_input,
                    progress=progress,
                    decision_hint=turn_decision,
                    replied_text=replied_ctx["text"],
                )

            if progress.is_cancelled():
                if user_msg_row:
                    try:
                        repo.delete_message_by_id(user_msg_row)
                    except Exception:
                        pass
                finalize_stopped_message(message, progress.placeholder_id, None)
                return

            if progress.steps:
                progress.add_step("در حال نگارش پاسخ")

            user_client = None
            user_model_name = None
            if not is_photo_turn:
                try:
                    from services import llm_profiles as llm_prof

                    user_client, user_model_name = llm_prof.resolve_chat_client_for_user(message.from_user.id)
                except Exception:
                    user_client, user_model_name = None, None

            persona_key = persona_svc.resolve_effective_persona(
                message.chat.id, message.from_user.id, message.chat.type == "private",
            )
            if persona_key == "l" and not user_model_name:
                messages = build_context(memory_id)
            else:
                messages = build_context(memory_id, model_name=user_model_name, persona_key=persona_key)
            _inject_user_profile(messages, message.from_user.id, chat_id=message.chat.id)

            content_structure = []
            if image_part:
                content_structure.append(image_part)
            final_user_payload = llm_turn_text if llm_turn_text is not None else tagged_user_text
            augmented_payload = inject_url_context(final_user_payload, url_context)
            augmented_payload = inject_search_context(augmented_payload, search_context)
            content_structure.append({"type": "text", "text": augmented_payload})
            if messages and messages[-1]["role"] == "user":
                messages[-1]["content"] = content_structure
            else:
                messages.append({"role": "user", "content": content_structure})

            stream_client = agnes_vision if is_photo_turn else user_client
            usage_feature = (
                "vision" if is_photo_turn
                else ("voice" if voice_obj is not None
                      else ("document" if doc_obj is not None
                            else ("url_inspect" if url_ok_count > 0 else "chat")))
            )
            with llm_usage_context(user_id=message.from_user.id, feature=usage_feature):
                full_text, status_err, msg_ids = stream_to_telegram(
                    message, messages, progress.placeholder_id,
                    request_entry=req_entry, client=stream_client,
                )
        finally:
            _consume_active_request(req_entry)

        if status_err == "stopped":
            if full_text and full_text.strip():
                finalize_stopped_message(message, progress.placeholder_id, full_text, msg_ids)
                ps.save_memory_guarded(memory_id, "assistant", full_text, message.from_user.id, turn_born)
            else:
                if user_msg_row:
                    try:
                        repo.delete_message_by_id(user_msg_row)
                    except Exception:
                        pass
                finalize_stopped_message(message, progress.placeholder_id, None, msg_ids)
            return

        if status_err is not None:
            METRICS["llm_errors"] += 1
            if user_msg_row:
                try:
                    repo.delete_message_by_id(user_msg_row)
                except Exception:
                    pass
            if status_err == 429:
                txt = "سرور تحت فشار ترافیکی است. پردازش متوقف شد."
            elif status_err == "network_error":
                txt = "اتصال با سرور هوش مصنوعی قطع شد. لطفاً دوباره تلاش کنید."
            else:
                txt = f"خطایی در ارتباط با سرور هوش مصنوعی رخ داد. وضعیت سیستم: {status_err}"
            send_error_to_stream(bot, message, progress.placeholder_id, txt, msg_ids)
            return

        if not full_text or not full_text.strip():
            full_text = "داده‌ای برای تحلیل یافت نشد."

        action_buttons = _build_ai_action_buttons(
            message.chat.id,
            message.from_user.id,
            full_text,
            user_prompt=final_user_payload,
            memory_id=memory_id,
            persona_key=persona_key,
        )
        finalize_message(
            message,
            progress.placeholder_id,
            full_text,
            msg_ids,
            rich_buttons=action_buttons,
        )

        ps.save_memory_guarded(memory_id, "assistant", full_text, message.from_user.id, turn_born)

        maybe_summarize(memory_id)

        METRICS["handled"] += 1
    except Exception:
        log.error("CHAT/VISION ERROR", exc_info=True)
        METRICS["llm_errors"] += 1
        admin_notifier.notify("chat_handler_error", traceback.format_exc(limit=5))
        try:
            _safe_reply_to(bot, message, "خطایی در پردازش دادهها رخ داد. سیستم پاسخگو نیست.")
        except Exception:
            pass


_AI_ACTION_MIN_LEN = 1
_PERSIAN_CHARS_RE = re.compile(r"[\u0600-\u06FF]")


def _build_ai_action_buttons(chat_id, owner_id, full_text, user_prompt="", memory_id="", persona_key="l"):
    """Create embedded Bot API 10.3+ `RichMessageButton` quick-actions for the bottom
    of every AI Rich Message (colored, icon-prefixed, rendered inside `<tg-button-row>`)."""
    if not full_text or len(full_text.strip()) < _AI_ACTION_MIN_LEN:
        return []
    try:
        from services.rich_format import build_rich_button

        token = secrets.token_hex(4)
        _ai_action_sessions.set(token, {
            "owner_id": owner_id,
            "chat_id": chat_id,
            "memory_id": memory_id,
            "user_prompt": (user_prompt or "")[:3000],
            "assistant_text": full_text[:4500],
            "persona_key": persona_key,
        })
        return [
            build_rich_button("✂️ خلاصه‌تر", callback_data=f"aiact_short_{token}", style="primary"),
            build_rich_button("🌐 ترجمه", callback_data=f"aiact_tr_{token}", style="success"),
            build_rich_button("🔄 پاسخ مجدد", callback_data=f"aiact_regen_{token}", style="danger"),
        ]
    except Exception:
        log.debug("build_ai_action_buttons skipped", exc_info=True)
        return []


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("aiact_"))
def handle_ai_action_callback(call):
    """Handle inline quick-actions under AI replies: short / translate / regenerate."""
    try:
        parts = (call.data or "").split("_", 2)
        if len(parts) != 3:
            bot.answer_callback_query(call.id, "❌ نامعتبر")
            return
        action, token = parts[1], parts[2]
        entry = _ai_action_sessions.get(token)
        if not entry:
            bot.answer_callback_query(call.id, "⏳ زمان استفاده از این دکمه تمام شده است.", show_alert=True)
            return
        uid = call.from_user.id
        if call.message.chat.id != entry["chat_id"]:
            bot.answer_callback_query(call.id, "⛔ نامعتبر", show_alert=True)
            return
        if uid != entry["owner_id"] and not is_admin(uid):
            bot.answer_callback_query(call.id, "⛔ فقط فرستنده سؤال می‌تواند از این دکمه استفاده کند.", show_alert=True)
            return
        if not is_admin(uid):
            from services import panel_controls as pc
            if not pc.is_vip(uid):
                allowed, _scope = rate_limiter.allow("chat", uid)
                if not allowed:
                    bot.answer_callback_query(call.id, "⏳ کمی صبر کنید.", show_alert=True)
                    return

        labels = {"short": "📝 در حال خلاصه‌سازی", "tr": "🌐 در حال ترجمه", "regen": "🔄 در حال تولید پاسخ جدید"}
        if action not in labels:
            bot.answer_callback_query(call.id, "❌ اقدام نامعتبر")
            return
        bot.answer_callback_query(call.id, labels[action])

        def _run_action():
            try:
                from services import llm_profiles as llm_prof

                u_client, u_model = llm_prof.resolve_chat_client_for_user(uid)
                client = u_client or agnes
                src = entry["assistant_text"]
                if action == "short":
                    msgs = [
                        {"role": "system", "content": "Rewrite the following answer into a super concise, clear Persian summary of 3 to 5 short bullet points (or 2-3 tight sentences). Keep every key fact, zero fluff."},
                        {"role": "user", "content": src},
                    ]
                    header = "📝 **خلاصه کوتاه‌تر:**\n\n"
                elif action == "tr":
                    is_mostly_fa = len(_PERSIAN_CHARS_RE.findall(src)) > len(src) * 0.15
                    target = "natural, fluent English" if is_mostly_fa else "natural, fluent Persian"
                    msgs = [
                        {"role": "system", "content": f"Translate the following text into {target}. Preserve technical terms and formatting cleanly. Output ONLY the translation."},
                        {"role": "user", "content": src},
                    ]
                    header = "🇬🇧 **ترجمه انگلیسی:**\n\n" if is_mostly_fa else "🇮🇷 **ترجمه فارسی:**\n\n"
                else:
                    ctx = build_context(entry["memory_id"], model_name=u_model, persona_key=entry.get("persona_key"))
                    msgs = ctx[:-1] if (ctx and ctx[-1].get("role") == "assistant") else ctx
                    msgs.append({"role": "user", "content": entry["user_prompt"] + "\n\n(لطفاً یک پاسخ متفاوت، تازه و بهتر بده.)"})
                    header = "🔄 **پاسخ جایگزین:**\n\n"

                with llm_usage_context(user_id=uid, feature=f"action_{action}"):
                    out = (client.generate(msgs) or "").strip()
                if not out:
                    bot.send_message(entry["chat_id"], "⚠️ تولید پاسخ ناموفق بود. دوباره تلاش کنید.", reply_to_message_id=call.message.message_id)
                    return
                from services.rich_format import (
                    build_input_rich_message,
                    render_telegram_html_chunks,
                    split_rich_markdown,
                )

                combined = header + out
                followup_buttons = _build_ai_action_buttons(
                    entry["chat_id"],
                    uid,
                    out,
                    user_prompt=entry.get("user_prompt") or "",
                    memory_id=entry.get("memory_id") or "",
                    persona_key=entry.get("persona_key") or "l",
                )
                sent_native = False
                if hasattr(bot, "send_rich_message"):
                    rparts = split_rich_markdown(combined)
                    if rparts:
                        try:
                            for idx_r, rmd in enumerate(rparts):
                                is_last = idx_r == len(rparts) - 1
                                irm = build_input_rich_message(
                                    rmd,
                                    buttons=followup_buttons if is_last else None,
                                )
                                if irm is None:
                                    raise RuntimeError("no InputRichMessage")
                                rp = (
                                    types.ReplyParameters(
                                        message_id=call.message.message_id,
                                        allow_sending_without_reply=True,
                                    )
                                    if idx_r == 0 else None
                                )
                                bot.send_rich_message(entry["chat_id"], irm, reply_parameters=rp)
                            sent_native = True
                        except Exception:
                            sent_native = False

                if not sent_native:
                    chunks = render_telegram_html_chunks(combined) or [(combined, combined)]
                    for idx_c, (html_c, plain_c) in enumerate(chunks):
                        rid = call.message.message_id if idx_c == 0 else None
                        try:
                            bot.send_message(
                                entry["chat_id"], html_c, parse_mode="HTML",
                                reply_to_message_id=rid, disable_web_page_preview=True,
                            )
                        except Exception:
                            bot.send_message(
                                entry["chat_id"], plain_c,
                                reply_to_message_id=rid, disable_web_page_preview=True,
                            )
            except Exception:
                log.warning("ai_action %s failed", action, exc_info=True)

        threading.Thread(target=_run_action, daemon=True, name=f"ai-act-{action}").start()
    except Exception:
        log.error("AI ACTION CALLBACK ERROR", exc_info=True)
        try:
            bot.answer_callback_query(call.id, "❌ خطا رخ داد.")
        except Exception:
            pass

# =========================
# Light Yagami: should_respond
# =========================
def should_respond_light(message):
    """Check if Light bot should respond to this message."""
    try:
        if message.chat.type == "private":
            return True
        identity = get_bot_light_identity()
        bot_username, bot_id = identity["username"], identity["id"]
        if not bot_username or not bot_id:
            return False
        raw_text = extract_text_from_message(message)
        is_mentioned = f"@{bot_username}" in raw_text.lower()
        is_reply_to_bot = bool(
            message.reply_to_message
            and message.reply_to_message.from_user
            and message.reply_to_message.from_user.id == bot_id
        )
        if raw_text:
            stripped = raw_text.strip()
            if stripped == "لایت" or stripped == "Light":
                return True
            if stripped.startswith("لایت"):
                if len(stripped) == 4 or stripped[4] in ' \t\n\r\f\v':
                    return True
            elif stripped.lower().startswith("light"):
                if len(stripped) == 5 or stripped[5] in ' \t\n\r\f\v':
                    return True
        return is_mentioned or is_reply_to_bot
    except Exception:
        log.error("should_respond_light error", exc_info=True)
        return False

# =========================
# Light Yagami Handlers
# =========================
if bot_light:

    @bot_light.message_handler(commands=["start"])
    def handle_start_light(message):
        try:
            start_text = (
                "من لایت یاگامی هستم.\n"
                "کیرا — خدای جهان نو.\n\n"
                "من عدالت هستم. هر کسی که دست به شر بزند، مجازات خواهد شد.\n"
                "دنیا در حال فساد است و من آمده‌ام تا آن را پاک کنم.\n\n"
                "اگر سؤالی داری یا می‌خواهی در مورد چیزی بحث کنی، بفرما."
            )
            _safe_reply_to(bot_light, message, start_text)
        except Exception:
            log.error("LIGHT START ERROR", exc_info=True)

    @bot_light.message_handler(commands=["stopall"])
    def handle_stopall_light(message):
        try:
            if not is_admin(message.from_user.id):
                _safe_reply_to(bot_light, message, "⛔ You are not authorized.")
                return
            count = stop_all_debates()
            _safe_reply_to(bot_light, message, f"⏹ {count} مناظره متوقف شد.")
        except Exception:
            log.error("STOPALL LIGHT ERROR", exc_info=True)
            _safe_reply_to(bot_light, message, "❌ خطا در توقف مناظره‌ها.")

    @bot_light.message_handler(commands=["stop"])
    def handle_stop_light(message):
        # Same UX as the L bot: private → plain /stop, no reply needed;
        # groups → must reply to the bot's placeholder or tap inline Stop button.
        _handle_stop_generic(bot_light, message)

    @bot_light.callback_query_handler(func=lambda c: c.data and c.data.startswith("stopstream_"))
    def handle_stop_stream_callback_light(call):
        _handle_stop_callback_generic(bot_light, call)

    if hasattr(bot_light, "register_stopped_message_generation_handler"):
        bot_light.register_stopped_message_generation_handler(
            lambda ev: _handle_stopped_generation_generic(bot_light, ev),
            func=lambda ev: True,
        )

    @bot_light.message_handler(content_types=["text"])
    def handle_light_messages(message):
        if message.text and message.text.startswith("/"):
            return

        if not should_respond_light(message):
            return

        light_ident = get_bot_light_identity()
        light_id = light_ident.get("id") if isinstance(light_ident, dict) else None
        light_username = (light_ident.get("username") or "") if isinstance(light_ident, dict) else ""
        raw_text_pre = extract_text_from_message(message)
        if _is_ignored_bot_reply(message, light_id) and not _has_explicit_light_call(raw_text_pre, light_username):
            reactions_svc.maybe_react_to_message(
                bot_light,
                message,
                raw_text_pre,
                replied_text=_replied_text_for_reaction(getattr(message, "reply_to_message", None)),
                allow_none=True,
            )
            return

        try:
            chat_id_str = str(message.chat.id)
            turn_born = time.time()  # resurrection guard: post-reset saves are dropped

            if is_debate_active(chat_id_str):
                return

            raw_text = extract_text_from_message(message)

            # Strip the @mention of this bot from the text (same as the L bot's
            # handler) so it never leaks into the model prompt / history.
            if raw_text:
                identity = get_bot_light_identity()
                light_username = identity.get("username") or ""
                if light_username and f"@{light_username}" in raw_text.lower():
                    raw_text = re.sub(f"@{light_username}", "", raw_text, flags=re.IGNORECASE)

            # Same name-call prefix strip as the L bot: "لایت ..." / "Light ..."
            # should pass the text AFTER the name to the model, not the name itself.
            # Only strip when content follows — a bare "لایت" is a name-call,
            # not a prompt, and stripping it would send empty text.
            if raw_text:
                stripped = raw_text.strip()
                if (stripped.startswith("لایت") and len(stripped) > 4
                        and stripped[4] in ' \t\n\r\f\v'):
                    raw_text = stripped[4:].lstrip()
                elif (stripped.lower().startswith("light") and len(stripped) > 5
                        and stripped[5] in ' \t\n\r\f\v'):
                    raw_text = stripped[5:].lstrip()

            uid = message.from_user.id
            if not is_admin(uid):
                spam_key = f"light_{message.chat.id}_{uid}"
                action, value = spam_tracker.check(spam_key)
                if action == "muted":
                    _safe_reply_to(bot_light, message, f"{value} ثانیه دیگر من تو را نادیده میگیرم.")
                    return
                if action == "warn":
                    _safe_reply_to(bot_light, message, "صبرت رو از دست نده. ۱ دقیقه سکوت کن.")
                    return

            if not ps.feature_gate_message(bot_light, message, "chat", explicit=False,
                                           chat_id=str(message.chat.id)):
                return

            from services import panel_controls as pc
            if not is_admin(uid) and not pc.is_vip(uid):
                allowed, scope = rate_limiter.allow("chat", uid)
                if not allowed:
                    METRICS["ratelimited"] += 1
                    if scope == "global":
                        _safe_reply_to(bot_light, message, "سرور تحت فشار است. کمی صبر کن.")
                    else:
                        _safe_reply_to(bot_light, message, "درخواستهای شما بیش از حد است. صبر کنید.")
                    return
            if not pc.quota_guard_reply(bot_light, message, "chat"):
                return

            memory_id = f"light_{chat_id_str}"
            user_first_name = message.from_user.first_name or "کاربر"
            light_id = get_bot_light_identity().get("id")
            replied_ctx = _extract_replied_context(message, bot_id=light_id)
            clean_light_text = (raw_text or "").strip()
            if not clean_light_text and replied_ctx["has_analyzable"]:
                clean_light_text = "این پیام را بررسی و تحلیل کن."

            light_has_url = "http://" in clean_light_text.lower() or "https://" in clean_light_text.lower()
            light_turn_decision = None
            if clean_light_text and not light_has_url and decision_svc.is_active():
                light_turn_decision = decision_svc.decide_turn(
                    clean_light_text,
                    replied_text=replied_ctx["text"],
                    has_url=False,
                    is_doc=False,
                    allow_actions=False,
                )
                if light_turn_decision is not None and light_turn_decision.get("reaction_only"):
                    reactions_svc.maybe_react_to_message(
                        bot_light,
                        message,
                        clean_light_text,
                        replied_text=replied_ctx["text"],
                        allow_none=False,
                    )
                    return

            if replied_ctx["memory_tag"]:
                tagged_user_text = f"[{user_first_name}] {replied_ctx['memory_tag']}: {clean_light_text}"
            else:
                tagged_user_text = f"[{user_first_name}]: {clean_light_text}"
            llm_light_payload = (
                f"{replied_ctx['llm_block']}\n\n[{user_first_name}]: {clean_light_text}"
                if replied_ctx["llm_block"]
                else tagged_user_text
            )

            user_msg_row = ps.save_memory_guarded(
                memory_id, "user", tagged_user_text, message.from_user.id, turn_born)

            bot_light.send_chat_action(message.chat.id, "typing")
            req_entry, progress = begin_stream_session(
                bot_light, message, title="در حال پردازش", reply_fn=_safe_reply_to,
            )
            try:
                progress.push(force=True)
                url_context, url_ok_count, _url_fail = inspect_urls_for_turn(
                    clean_light_text,
                    replied_text=replied_ctx["text"],
                    progress=progress,
                )
                if progress.is_cancelled():
                    if user_msg_row:
                        try:
                            repo.delete_message_by_id(user_msg_row)
                        except Exception:
                            pass
                    finalize_stopped_message_generic(bot_light, message, progress.placeholder_id, None)
                    return

                search_context = ""
                if url_ok_count == 0 and not progress.is_cancelled():
                    if light_turn_decision is None:
                        light_turn_decision = decision_svc.decide_turn(
                            clean_light_text,
                            replied_text=replied_ctx["text"],
                            has_url=light_has_url,
                            is_doc=False,
                            allow_actions=False,
                        )
                    search_input = clean_light_text
                    if light_turn_decision is None and replied_ctx["text"] and len(clean_light_text) < 120:
                        search_input = f"{replied_ctx['text'][:350]}\n{clean_light_text}"
                    search_context = maybe_web_search_with_status(
                        bot_light,
                        message.chat.id,
                        progress.placeholder_id,
                        search_input,
                        progress=progress,
                        decision_hint=light_turn_decision,
                        replied_text=replied_ctx["text"],
                    )
                if progress.is_cancelled():
                    if user_msg_row:
                        try:
                            repo.delete_message_by_id(user_msg_row)
                        except Exception:
                            pass
                    finalize_stopped_message_generic(bot_light, message, progress.placeholder_id, None)
                    return

                if progress.steps:
                    progress.add_step("در حال نگارش پاسخ")

                messages = build_context_light(memory_id)
                if messages and messages[-1]["role"] == "user":
                    aug = inject_url_context(llm_light_payload, url_context)
                    aug = inject_search_context(aug, search_context)
                    messages[-1]["content"] = aug
                _inject_user_profile(messages, message.from_user.id, chat_id=message.chat.id)

                full_text, status_err, msg_ids = stream_to_telegram_generic(
                    bot_light, message, messages, progress.placeholder_id,
                    request_entry=req_entry,
                )
            finally:
                _consume_active_request(req_entry)

            if status_err == "stopped":
                if full_text and full_text.strip():
                    finalize_stopped_message_generic(bot_light, message, progress.placeholder_id, full_text, msg_ids)
                    ps.save_memory_guarded(memory_id, "assistant", full_text, message.from_user.id, turn_born)
                else:
                    if user_msg_row:
                        try:
                            repo.delete_message_by_id(user_msg_row)
                        except Exception:
                            pass
                    finalize_stopped_message_generic(bot_light, message, progress.placeholder_id, None, msg_ids)
                return

            if status_err is not None:
                METRICS["llm_errors"] += 1
                if user_msg_row:
                    try:
                        repo.delete_message_by_id(user_msg_row)
                    except Exception:
                        pass
                if status_err == 429:
                    txt = "سرور تحت فشار است."
                elif status_err == "network_error":
                    txt = "اتصال با سرور قطع شد. لطفاً دوباره تلاش کنید."
                else:
                    txt = "خطایی در ارتباط با سرور رخ داد."
                send_error_to_stream(bot_light, message, progress.placeholder_id, txt, msg_ids)
                return

            if not full_text or not full_text.strip():
                full_text = "داده‌ای برای پاسخ یافت نشد."

            finalize_message_generic(bot_light, message, progress.placeholder_id, full_text, msg_ids)
            ps.save_memory_guarded(memory_id, "assistant", full_text, message.from_user.id, turn_born)
            maybe_summarize(memory_id)
            METRICS["handled"] += 1

        except Exception:
            log.error("LIGHT CHAT ERROR", exc_info=True)
            METRICS["llm_errors"] += 1
            admin_notifier.notify("light_chat_error", traceback.format_exc(limit=5))
            try:
                _safe_reply_to(bot_light, message, "خطایی در پردازش رخ داد.")
            except Exception:
                pass

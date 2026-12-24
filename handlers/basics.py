import logging
import re
import time
import traceback

from telebot import types

from ai import agnes
from bots import admin_notifier, bot, get_bot_identity
from config import MINIAPP_PUBLIC_URL
from db import repo
from handlers.shared import (
    SESSION_MAX_PER_USER,
    _SESSION_ACTIVE_UPDATE_LOCK,
    _new_session_id,
    _resolve_private_session,
    is_admin,
)
from infra import HTTP
from limits import rate_limiter
from metrics import METRICS
from services import panel_settings as ps
from services import personas as persona_svc
from services.reactions import mark_non_chat_message
from services.streaming import (
    _handle_stop_callback_generic,
    _handle_stop_generic,
    _handle_stopped_generation_generic,
    _safe_reply_to,
    escape_markdown,
    rate_limited_reply,
    sanitize_backtick_span,
)

log = logging.getLogger("L-bot")


# =========================
# Commands
# =========================
# /reset keeps its meaning for GROUPS (admin wipes the shared group memory).
# In private chats it now routes to the session system: resetting a session
# IS deleting it (user's decision) — pointers the user to /session delete.
@bot.message_handler(commands=["reset"])
def handle_reset(message):
    try:
        if message.chat.type == "private":
            _safe_reply_to(bot,
                message,
                "🗣 پرونده‌ها الان سشنی شدند.\n\n"
                "• حذف گفتوگوی فعلی یا هر گفتوگوی دیگر: `/session delete <آیدی>` (آیدی از `/session`)\n"
                "• شروع تازه بدون پاک کردن قدیمی‌ها: `/new`",
                parse_mode="Markdown",
            )
            return
        user_status = bot.get_chat_member(
            message.chat.id, message.from_user.id
        ).status
        if user_status not in ["administrator", "creator"]:
            _safe_reply_to(bot,
                message,
                "شما صلاحیت دسترسی به این پرونده و پاکسازی آن را ندارید. فقط مدیران مجاز هستند.",
            )
            return
        repo.clear_chat(message.chat.id)
        _safe_reply_to(bot,
            message,
            "تمام مدارک، شواهد و حافظه این گفتوگو پاکسازی شد. پرونده از نو باز میشود.",
        )
    except Exception:
        log.error("RESET ERROR", exc_info=True)
        _safe_reply_to(bot, message, "خطایی در پروتکل پاکسازی دادهها رخ داد.")

# =========================
# /stop — cancel in-flight LLM processing for THIS user in THIS chat.
# Private chat: plain /stop, no reply needed. Groups: MUST reply to the
# bot's "در حال پردازش..." placeholder — that identifies WHICH run to stop
# (only the run's owner or a group admin may stop it). Nothing in flight →
# friendly no-op. Shared implementation: _handle_stop_generic (bot_light
# registers its own /stop to the same function).
# =========================
@bot.message_handler(commands=["stop"])
def handle_stop(message):
    _handle_stop_generic(bot, message)


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("stopstream_"))
def handle_stop_stream_callback(call):
    _handle_stop_callback_generic(bot, call)


if hasattr(bot, "register_stopped_message_generation_handler"):
    bot.register_stopped_message_generation_handler(
        lambda ev: _handle_stopped_generation_generic(bot, ev),
        func=lambda ev: True,
    )

@bot.message_handler(commands=["pic"])
def handle_image_generation(message):
    processing_msg = None
    try:
        command_parts = message.text.split(maxsplit=1)
        if len(command_parts) < 2:
            _safe_reply_to(bot, 
                message,
                "درخواست ناقص است. پرامپت خود را بعد از دستور /pic وارد کنید.",
                parse_mode="Markdown",
            )
            return

        if not rate_limited_reply(message, "pic"):
            return

        if not ps.feature_gate_message(bot, message, "pic", explicit=True):
            return

        prompt = command_parts[1].strip()
        bot.send_chat_action(message.chat.id, "upload_photo")
        processing_msg = _safe_reply_to(bot,
            message, "🎨 در حال ساخت تصویر"
        )

        response = agnes.generate_image(prompt)
        from ai import AgnesClient
        if response.status_code != 200:
            log.warning("/pic image API non-200: %d — %s", response.status_code, (response.text or "")[:300])
            user_err, is_bug = AgnesClient.format_image_api_error(response)
            if not is_bug:
                if processing_msg:
                    try:
                        bot.edit_message_text(
                            text=user_err,
                            chat_id=message.chat.id,
                            message_id=processing_msg.message_id,
                            parse_mode="Markdown",
                        )
                    except Exception:
                        try:
                            bot.edit_message_text(
                                text=user_err,
                                chat_id=message.chat.id,
                                message_id=processing_msg.message_id,
                            )
                        except Exception:
                            pass
                return
            raise Exception(f"Image API returned {response.status_code}: {(response.text or '')[:180]}")

        image_bytes = (
            agnes.extract_image_bytes(response, http_client=HTTP)
            if hasattr(agnes, "extract_image_bytes")
            else AgnesClient.extract_image_bytes(agnes, response, http_client=HTTP)
        )
        if image_bytes:
            try:
                bot.edit_message_text(
                    text="دیتا دریافت شد. تصویر نهایی آماده است.",
                    chat_id=message.chat.id,
                    message_id=processing_msg.message_id,
                )
            except Exception:
                pass
            display_prompt = prompt if len(prompt) <= 900 else prompt[:900] + "..."
            # sanitize_backtick_span: a raw backtick in the prompt would
            # terminate the code span and make sendPhoto 400 (can't parse
            # entities) — after the image was already paid for.
            caption_text = f"خروجی پردازش تصویر:\n\n`{sanitize_backtick_span(display_prompt)}`"
            sent_photo = bot.send_photo(
                chat_id=message.chat.id,
                photo=image_bytes,
                reply_to_message_id=message.message_id,
                caption=caption_text,
                parse_mode="Markdown",
            )
            mark_non_chat_message(sent_photo, kind="pic")
        else:
            if processing_msg:
                bot.edit_message_text(
                    text="خطا در لایه سرور. امکان جنریت تصویر وجود ندارد.",
                    chat_id=message.chat.id,
                    message_id=processing_msg.message_id,
                )
    except Exception:
        log.error("IMAGE GENERATION ERROR", exc_info=True)
        METRICS["llm_errors"] += 1
        admin_notifier.notify("image_generation_error", traceback.format_exc(limit=5))
        if processing_msg:
            try:
                bot.edit_message_text(
                    text="خطای سیستمی در آپلود یا ساخت تصویر رخ داده است.",
                    chat_id=message.chat.id,
                    message_id=processing_msg.message_id,
                )
            except Exception:
                pass
        else:
            _safe_reply_to(bot, message, "اختلال در پروتکل ساخت تصویر.")

def _build_start_hub(chat, user_id):
    """Build the interactive /start Welcome Hub (private & group variants)."""
    is_private = getattr(chat, "type", "private") == "private"
    ident = get_bot_identity()
    username = (ident.get("username") or "").strip()
    active_key = persona_svc.resolve_persona(chat.id, user_id, is_private)
    active_meta = persona_svc.get_persona_meta(active_key)

    kb = types.InlineKeyboardMarkup()
    if is_private:
        text = (
            "🕵️ **سلام! من ال (L) هستم — دستیار هوشمند همه‌کاره شما.**\n\n"
            f"🎭 حالت فعال فعلی: **{active_meta['emoji']} {active_meta['title']}**\n\n"
            "از من چطور می‌تونی استفاده کنی؟\n"
            "• 💬 **گفتگوی هوشمند + جستجوی وب:** هر سؤالی بپرس یا کد بفرست\n"
            "• 🎙 **ویس و 📎 فایل (PDF / Word / Excel / کد) و 🖼 عکس:** مستقیم بفرست تا تحلیل یا خلاصه کنم\n"
            "• 📥 **دانلود اینستاگرام و یوتیوب:** فقط کافیه لینک رو بفرستی\n"
            "• 🎮 **سالن بازی آنلاین (`/play`):** حکم ۲/۳/۴ نفره، شطرنج، چهاردردیف و دوز\n"
            "• ⏰ **مدیریت کارها (`/todo`, `/remind`)** · **ترجمه (`/tr`)** · **ساخت تصویر (`/pic`)**\n\n"
            "هر پیامی بفرستی مستقیم شروع می‌کنیم، یا از دکمه‌های زیر استفاده کن:"
        )
        row1 = []
        if MINIAPP_PUBLIC_URL:
            row1.append(types.InlineKeyboardButton(
                "🎮 سالن بازی آنلاین",
                web_app=types.WebAppInfo(url=MINIAPP_PUBLIC_URL),
            ))
        else:
            row1.append(types.InlineKeyboardButton("🎮 سالن بازی", callback_data="start_hub_play"))
        row1.append(types.InlineKeyboardButton("🎭 تغییر شخصیت", callback_data="start_hub_mode"))
        kb.row(*row1)
        kb.row(
            types.InlineKeyboardButton("💎 اشتراک VIP و دعوت دوستان", callback_data="growth_vip"),
            types.InlineKeyboardButton("🧠 انتخاب مدل AI", callback_data="growth_model"),
        )
        if username:
            kb.row(types.InlineKeyboardButton(
                "➕ افزودن ال به گروه شما",
                url=f"https://t.me/{username}?startgroup=true",
            ))
        kb.row(
            types.InlineKeyboardButton("📖 راهنمای سریع", callback_data="start_hub_guide"),
            types.InlineKeyboardButton("🗂 سشن‌های من", callback_data="start_hub_sessions"),
        )
    else:
        mention = f"@{username}" if username else "ال"
        text = (
            "🕵️ **من ال (L) هستم — آماده در این گروه!**\n\n"
            f"🎭 حالت فعال گروه: **{active_meta['emoji']} {active_meta['title']}**\n\n"
            f"• برای گفتگو تگم کن (`{mention}`), با `ال ...` صدام بزن یا روی پیامم ریپلای بزن\n"
            "• روی هر **ویس، عکس یا فایل PDF/کد** ریپلای بزن و بگو `ال خلاصه کن`\n"
            "• لینک اینستاگرام/یوتیوب بفرست برای دانلود خودکار\n"
            "• `/play` بازی گروهی · `/tldr` خلاصه گفتگو · `/mode` تغییر شخصیت گروه"
        )
        if MINIAPP_PUBLIC_URL and username:
            kb.row(types.InlineKeyboardButton(
                "🎮 سالن بازی گروهی",
                url=f"https://t.me/{username}?startapp=g{chat.id}",
            ))
        kb.row(
            types.InlineKeyboardButton("🎭 تغییر شخصیت گروه", callback_data="start_hub_mode"),
            types.InlineKeyboardButton("📖 راهنمای سریع", callback_data="start_hub_guide"),
        )
    return text, kb


def _build_guide_view(is_private: bool):
    text = (
        "📖 **راهنمای سریع قابلیت‌های ال (L)**\n\n"
        "💬 **هوش مصنوعی و رسانه:**\n"
        "• متن، عکس، **ویس** یا فایل (**PDF / DOCX / XLSX / کد**) بفرست تا تحلیل کنم\n"
        "• در گروه‌ها روی ویس یا فایل دیگران ریپلای بزن و بگو `ال خلاصه کن`\n"
        "• `/mode` — تغییر شخصیت (ال لاولیت، دستیار، برنامه‌نویس، معلم، خلاصه)\n"
        "• `/pic <توضیح>` — ساخت تصویر با هوش مصنوعی\n"
        "• `/tr [زبان] [متن/عکس]` — ترجمه دقیق متن و تصویر\n\n"
        "🎮 **بازی و سرگرمی:**\n"
        "• `/play` — حکم ۲/۳/۴ نفره، شطرنج، چهاردردیف و دوز با ریتینگ Elo\n"
        "• `ال با لایت درباره <موضوع> بحث کن` — مناظره زنده ال و لایت\n\n"
        "📥 **ابزار و بهره‌وری:**\n"
        "• لینک اینستاگرام یا یوتیوب بفرست برای دانلود مستقیم\n"
        "• `/todo` و `/remind` — تسک و یادآور هوشمند (حتی تکرارشونده)\n"
        "• `/tldr` — خلاصه گفتگوهای اخیر گروه\n"
        "• `/new` و `/session` — مدیریت گفتگوهای مجزا · `/myfacts` و `/forget` — حافظه بلندمدت"
    )
    kb = types.InlineKeyboardMarkup()
    kb.row(
        types.InlineKeyboardButton("🎭 تغییر شخصیت", callback_data="start_hub_mode"),
        types.InlineKeyboardButton("⬅️ بازگشت", callback_data="start_hub_home"),
    )
    return text, kb


def _build_mode_view(chat, user_id):
    is_private = getattr(chat, "type", "private") == "private"
    active_key = persona_svc.resolve_persona(chat.id, user_id, is_private)
    scope_label = "شخصی شما" if is_private else "این گروه"
    lines = [
        f"🎭 **انتخاب شخصیت و سبک پاسخ‌گویی ({scope_label})**\n",
    ]
    kb = types.InlineKeyboardMarkup()
    for key in persona_svc.PERSONA_ORDER:
        meta = persona_svc.PERSONAS[key]
        mark = "✅ " if key == active_key else ""
        lines.append(f"{mark}{meta['emoji']} **{meta['title']}** — {meta['short_desc']}")
        kb.row(types.InlineKeyboardButton(
            f"{mark}{meta['emoji']} {meta['title']}",
            callback_data=f"mode_set_{key}",
        ))
    if not is_private:
        lines.append("\n_در گروه‌ها فقط ادمین‌های گروه می‌توانند شخصیت گروه را تغییر دهند._")
    kb.row(types.InlineKeyboardButton("⬅️ بازگشت به منو", callback_data="start_hub_home"))
    return "\n".join(lines), kb


def _can_change_group_mode(chat_id, user_id) -> bool:
    if is_admin(user_id):
        return True
    try:
        st = bot.get_chat_member(chat_id, user_id).status
        return st in ("administrator", "creator")
    except Exception:
        return False


@bot.message_handler(commands=["start"])
def handle_start(message):
    try:
        parts = (getattr(message, "text", None) or "").split(maxsplit=1)
        start_arg = parts[1].strip() if len(parts) > 1 else ""
        is_private = getattr(message.chat, "type", "private") == "private"

        if is_private and start_arg:
            if start_arg.lower() == "vip":
                from handlers.growth import _build_vip_hub

                vtxt, vkb = _build_vip_hub(message.from_user.id)
                _safe_reply_to(bot, message, vtxt, parse_mode="Markdown", reply_markup=vkb)
                return
            if start_arg.lower().startswith("ref_"):
                try:
                    from services import growth as growth_svc

                    reward = growth_svc.process_start_referral(message.from_user.id, start_arg)
                    if reward:
                        ref_uid = reward["referrer_id"]
                        notice = (
                            f"🎉 یک دوست جدید با لینک دعوت شما عضو شد!\n"
                            f"🎁 `+{reward['referrer_bonus']}` پیام هدیه امروز به سهمیه شما اضافه شد "
                            f"(کل دعوت‌ها: `{reward['total_refs']}`)."
                        )
                        if reward["granted_vip_days"]:
                            notice += (
                                f"\n\n⭐ **تبریک!** به خاطر رسیدن به هدف دعوت، "
                                f"**{reward['granted_vip_days']} روز اشتراک VIP رایگان** برایتان فعال شد!"
                            )
                        try:
                            sent_ref = bot.send_message(ref_uid, notice, parse_mode="Markdown")
                            mark_non_chat_message(sent_ref, kind="referral")
                        except Exception:
                            pass
                        text, kb = _build_start_hub(message.chat, message.from_user.id)
                        text = (
                            f"🎁 **خوش آمدید!** از طریق لینک دعوت وارد شدید و `+{reward['referred_bonus']}` پیام هدیه امروز گرفتید.\n\n"
                            + text
                        )
                        _safe_reply_to(bot, message, text, parse_mode="Markdown", reply_markup=kb)
                        return
                except Exception:
                    log.debug("start referral processing failed", exc_info=True)

        text, kb = _build_start_hub(message.chat, message.from_user.id)
        _safe_reply_to(bot, message, text, parse_mode="Markdown", reply_markup=kb)
    except Exception:
        log.error("START COMMAND ERROR", exc_info=True)


@bot.message_handler(commands=["mode"])
def handle_mode_command(message):
    """Select AI persona for private chat (per-user) or group (group admins only)."""
    try:
        text, kb = _build_mode_view(message.chat, message.from_user.id)
        _safe_reply_to(bot, message, text, parse_mode="Markdown", reply_markup=kb)
    except Exception:
        log.error("MODE COMMAND ERROR", exc_info=True)
        _safe_reply_to(bot, message, "❌ خطا در باز کردن منوی شخصیت‌ها.")


@bot.callback_query_handler(
    func=lambda c: c.data and (c.data.startswith("start_hub_") or c.data.startswith("mode_set_"))
)
def handle_hub_and_mode_callback(call):
    """Unified callback router for /start Welcome Hub & /mode persona switcher."""
    try:
        data = call.data or ""
        chat = call.message.chat
        uid = call.from_user.id
        is_private = getattr(chat, "type", "private") == "private"

        def _edit_view(text, kb):
            try:
                bot.edit_message_text(
                    text,
                    chat_id=chat.id,
                    message_id=call.message.message_id,
                    parse_mode="Markdown",
                    reply_markup=kb,
                    disable_web_page_preview=True,
                )
            except Exception as e:
                if "message is not modified" not in str(e).lower():
                    try:
                        bot.edit_message_text(
                            text,
                            chat_id=chat.id,
                            message_id=call.message.message_id,
                            reply_markup=kb,
                            disable_web_page_preview=True,
                        )
                    except Exception:
                        pass

        if data == "start_hub_home":
            text, kb = _build_start_hub(chat, uid)
            _edit_view(text, kb)
            bot.answer_callback_query(call.id)
            return

        if data == "start_hub_guide":
            text, kb = _build_guide_view(is_private)
            _edit_view(text, kb)
            bot.answer_callback_query(call.id)
            return

        if data == "start_hub_mode":
            text, kb = _build_mode_view(chat, uid)
            _edit_view(text, kb)
            bot.answer_callback_query(call.id)
            return

        if data == "start_hub_sessions":
            if not is_private:
                bot.answer_callback_query(call.id, "مدیریت سشن‌ها فقط در چت خصوصی فعال است.", show_alert=True)
                return
            text, kb = _render_sessions_panel(uid, include_home_back=True)
            _edit_view(text, kb)
            bot.answer_callback_query(call.id)
            return

        if data == "start_hub_new_session":
            if not is_private:
                bot.answer_callback_query(call.id, "مدیریت سشن‌ها فقط در چت خصوصی فعال است.", show_alert=True)
                return
            sid, err = _create_private_session(uid, "")
            if err:
                bot.answer_callback_query(call.id, err, show_alert=True)
                return
            text, kb = _render_sessions_panel(uid, include_home_back=True)
            _edit_view(text, kb)
            bot.answer_callback_query(call.id, f"✅ گفتوگوی جدید ساخته شد ({sid})")
            return

        if data.startswith("start_hub_sdel_"):
            if not is_private:
                bot.answer_callback_query(call.id, "مدیریت سشن‌ها فقط در چت خصوصی فعال است.", show_alert=True)
                return
            target = data[len("start_hub_sdel_"):].strip().lower()
            if not re.fullmatch(r"[a-z0-9]{4,16}", target):
                bot.answer_callback_query(call.id, "❌ آیدی نامعتبر.")
                return
            if repo.delete_session(uid, target):
                text, kb = _render_sessions_panel(uid, include_home_back=True)
                _edit_view(text, kb)
                bot.answer_callback_query(call.id, f"🗑 گفتوگوی {target} حذف شد.")
            else:
                bot.answer_callback_query(call.id, "❌ این گفتگو قبلاً حذف شده.", show_alert=True)
            return

        if data == "start_hub_play":
            bot.answer_callback_query(call.id, "برای باز کردن بازی‌ها دستور /play را ارسال کنید.", show_alert=True)
            return

        if data.startswith("mode_set_"):
            key = data[len("mode_set_"):].strip().lower()
            if not persona_svc.is_valid_persona(key):
                bot.answer_callback_query(call.id, "❌ حالت نامعتبر.")
                return
            if not is_private and not _can_change_group_mode(chat.id, uid):
                bot.answer_callback_query(
                    call.id,
                    "⛔ فقط ادمین‌های گروه می‌توانند شخصیت گروه را تغییر دهند.",
                    show_alert=True,
                )
                return
            if is_private:
                persona_svc.set_user_persona(uid, key)
            else:
                persona_svc.set_group_persona(chat.id, key)
            meta = persona_svc.get_persona_meta(key)
            text, kb = _build_mode_view(chat, uid)
            _edit_view(text, kb)
            bot.answer_callback_query(call.id, f"✅ فعال شد: {meta['emoji']} {meta['title']}")
            return
    except Exception:
        log.error("HUB/MODE CALLBACK ERROR", exc_info=True)
        try:
            bot.answer_callback_query(call.id, "❌ خطا رخ داد.")
        except Exception:
            pass

def _create_private_session(user_id, title=""):
    """Create a fresh private session and activate it. Returns (session_id, error_msg)."""
    count = repo.count_sessions(user_id)
    if count >= SESSION_MAX_PER_USER:
        return None, (
            f"⚠️ سقف {SESSION_MAX_PER_USER} گفتوگو پر شده. "
            "یکی را با دکمه 🗑 یا `/session delete <آیدی>` حذف کن و دوباره امتحان کن."
        )
    clean_title = (title or "").strip()[:80]
    with _SESSION_ACTIVE_UPDATE_LOCK:
        session_id = _new_session_id()
        for _ in range(5):
            if not repo.session_exists(user_id, session_id):
                break
            session_id = _new_session_id()
        repo.create_session(user_id, session_id, clean_title)
        repo.set_active_session(user_id, session_id)
    return session_id, None


@bot.message_handler(commands=["session"])
def handle_session_command(message):
    """Private chat only.
      /session                → list sessions (active marked, IDs copyable)
      /session new [title]    → create & switch to a new session
      /session <id>           → switch to that session
      /session <id> <title>   → rename that session
      /session delete <id>    → permanently delete that session
    Groups say so and do nothing — group memory is shared per-group by design."""
    try:
        if message.chat.type != "private":
            _safe_reply_to(bot, message, "این دستور فقط توی پیوی کار می‌کند.")
            return
        user_id = message.from_user.id

        parts = (message.text or "").split(maxsplit=2)
        if len(parts) < 2 or not parts[1].strip():
            _send_session_list(message)
            return

        sub = parts[1].strip().lower()

        if sub == "new":
            opt_title = parts[2].strip() if len(parts) > 2 else ""
            session_id, err = _create_private_session(user_id, opt_title)
            if err:
                _safe_reply_to(bot, message, err, parse_mode="Markdown")
                return
            title_line = f"\nعنوان: «{escape_markdown(opt_title[:80])}»" if opt_title else ""
            hint = "گفتوگوهای قبلی با `/session` در دسترس‌اند." if opt_title else "اولین پیامت عنوانش می‌شود. گفتوگوهای قبلی با `/session` در دسترس‌اند."
            _safe_reply_to(
                bot, message,
                f"🗂 پروندهٔ جدید باز شد.\nآیدی: `{session_id}`{title_line}\n\n{hint}",
                parse_mode="Markdown",
            )
            return

        if sub == "delete":
            target = parts[2].strip().lower() if len(parts) > 2 else ""
            if not re.fullmatch(r"[a-z0-9]{4,16}", target):
                _safe_reply_to(bot, message, "❌ فرمت درست: `/session delete <آیدی>` — آیدی را از `/session` کپی کن.", parse_mode="Markdown")
                return
            if repo.delete_session(user_id, target):
                active = repo.get_active_session(user_id)
                if active and active != "deleted":
                    after = f"گفتوگوی فعال فعلی: `{active}`."
                else:
                    after = "الان گفتوگوی فعالی نداری — اولین پیام بعدی یک پروندهٔ تازه می‌سازد."
                _safe_reply_to(bot, message, f"🗑 گفتوگوی `{target}` و همهٔ حافظهاش حذف شد.\n\n{after}", parse_mode="Markdown")
            else:
                _safe_reply_to(bot, message, "❌ چنین گفتویی با این آیدی نداری. لیست: `/session`", parse_mode="Markdown")
            return

        # /session <id> <title> → rename (and stay on the current session —
        # renaming a non-active one while talking in another would confuse
        # the user; switching too is more predictable).
        new_title = parts[2].strip() if len(parts) > 2 else ""
        if new_title:
            if not re.fullmatch(r"[a-z0-9]{4,16}", sub):
                _safe_reply_to(bot, message, "❌ آیدی نامعتبر. آیدی را از `/session` کپی کن.", parse_mode="Markdown")
                return
            if not repo.session_exists(user_id, sub):
                _safe_reply_to(bot, message, "❌ چنین گفتویی با این آیدی نداری. لیست: `/session`", parse_mode="Markdown")
                return
            title = new_title.strip()[:80]
            repo.rename_session(user_id, sub, title)
            _safe_reply_to(bot, message, f"✏️ عنوان گفتوگوی `{sub}` به «{escape_markdown(title)}» تغییر کرد.", parse_mode="Markdown")
            return

        if repo.set_active_session(user_id, sub):
            rows = {r[0]: r[1] for r in repo.list_sessions(user_id, SESSION_MAX_PER_USER)}
            title = rows.get(sub, "")
            title_suffix = f" — «{escape_markdown(title)}»" if title else ""
            _safe_reply_to(bot, message, f"✅ سوییچ شد به گفتوگوی `{sub}`{title_suffix}\n\nاز این به بعد پیامهایت همین‌جا ادامه پیدا می‌کند.", parse_mode="Markdown")
        else:
            _safe_reply_to(bot, message, "❌ چنین گفتویی با این آیدی نداری. لیست: `/session`", parse_mode="Markdown")
    except Exception:
        log.error("SESSION COMMAND ERROR", exc_info=True)
        _safe_reply_to(bot, message, "❌ خطا در پردازش دستور سشن.")

@bot.message_handler(commands=["new"])
def handle_new_session(message):
    """Start a fresh session and switch to it (private chats). Old sessions
    stay switchable via /session. Accepts an optional title: `/new <title>`."""
    try:
        if message.chat.type != "private":
            _safe_reply_to(bot, message, "این دستور فقط توی پیوی معنا دارد.")
            return
        user_id = message.from_user.id
        parts = (message.text or "").split(maxsplit=1)
        opt_title = parts[1].strip() if len(parts) > 1 else ""
        session_id, err = _create_private_session(user_id, opt_title)
        if err:
            _safe_reply_to(bot, message, err, parse_mode="Markdown")
            return
        title_line = f"\nعنوان: «{escape_markdown(opt_title[:80])}»" if opt_title else ""
        hint = "گفتوگوهای قبلی با `/session` در دسترس‌اند." if opt_title else "اولین پیامت عنوانش می‌شود. گفتوگوهای قبلی با `/session` در دسترس‌اند."
        _safe_reply_to(bot, message,
            f"🗂 پروندهٔ جدید باز شد.\nآیدی: `{session_id}`{title_line}\n\n{hint}",
            parse_mode="Markdown",
        )
    except Exception:
        log.error("NEW SESSION ERROR", exc_info=True)
        _safe_reply_to(bot, message, "❌ خطا در ایجاد گفتوگوی جدید.")

@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("sessw_"))
def handle_session_switch(call):
    """Inline-keyboard switch. Format: sessw_{owner_user_id}_{session_id}."""
    try:
        parts = call.data.split("_", 2)
        if len(parts) < 3:
            bot.answer_callback_query(call.id, "❌ Invalid callback data.")
            return
        owner_id = int(parts[1])
        session_id = parts[2]
        if call.from_user.id != owner_id:
            bot.answer_callback_query(call.id, "⛔ فقط صاحب این گفتوگو می‌تواند سوئیچ کند.", show_alert=True)
            return
        if repo.set_active_session(owner_id, session_id):
            bot.answer_callback_query(call.id, f"✅ سوییچ شد به {session_id}")
            text, kb = _render_sessions_panel(owner_id, include_home_back=False)
            try:
                bot.edit_message_text(
                    text,
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    parse_mode="Markdown",
                    reply_markup=kb,
                )
            except Exception as e:
                if "message is not modified" not in str(e).lower():
                    try:
                        bot.edit_message_text(
                            text,
                            chat_id=call.message.chat.id,
                            message_id=call.message.message_id,
                            reply_markup=kb,
                        )
                    except Exception:
                        sent_sw = bot.send_message(
                            call.message.chat.id,
                            f"✅ روی گفتوگوی `{session_id}` سوییچ شدید.",
                            parse_mode="Markdown",
                        )
                        mark_non_chat_message(sent_sw, kind="session")
        else:
            bot.answer_callback_query(call.id, "❌ این گفتگو حذف شده.", show_alert=True)
    except Exception:
        log.error("SESSION SWITCH ERROR", exc_info=True)
        bot.answer_callback_query(call.id, "❌ خطا رخ داد.")

def _build_session_list(rows, active_id, owner_id):
    text_lines = [f"🗂 **گفتوگوهای شما ({len(rows)}/{SESSION_MAX_PER_USER})**\n"]
    markup = types.InlineKeyboardMarkup()
    for sid, title, created_at in rows:
        marker = "▶️" if sid == active_id else "•"
        clean_title = (title or "بدون عنوان").strip()
        label = f"{marker} {clean_title}"[:48]
        text_lines.append(f"`{sid}` {marker} {escape_markdown(clean_title)}")
        markup.row(
            types.InlineKeyboardButton(label, callback_data=f"sessw_{owner_id}_{sid}"),
            types.InlineKeyboardButton("🗑", callback_data=f"start_hub_sdel_{sid}"),
        )
    markup.row(types.InlineKeyboardButton("➕ گفتوگوی جدید", callback_data="start_hub_new_session"))
    text_lines.append("")
    text_lines.append("تغییر نام: `/session <آیدی> <عنوان>` • جدید: `/new` • حذف: دکمه 🗑 یا `/session delete <آیدی>`")
    return "\n".join(text_lines), markup

def _render_sessions_panel(user_id, include_home_back=False):
    rows = repo.list_sessions(user_id, SESSION_MAX_PER_USER)
    if not rows:
        kb = types.InlineKeyboardMarkup()
        kb.row(types.InlineKeyboardButton("➕ ساخت گفتوگوی جدید", callback_data="start_hub_new_session"))
        if include_home_back:
            kb.row(types.InlineKeyboardButton("⬅️ بازگشت به منو", callback_data="start_hub_home"))
        return (
            "🗂 هنوز گفتوگویی نداری.\n\n"
            "هر پیامی بفرستی اولین پرونده ساخته می‌شود — یا دکمه «➕ ساخت گفتوگوی جدید» یا `/new` را بزن.",
            kb,
        )
    active = repo.get_active_session(user_id)
    if active == "deleted":
        active = None
    text, kb = _build_session_list(rows, active, user_id)
    if include_home_back:
        kb.row(types.InlineKeyboardButton("⬅️ بازگشت به منو", callback_data="start_hub_home"))
    return text, kb

def _send_session_list(message):
    user_id = message.from_user.id
    text, markup = _render_sessions_panel(user_id, include_home_back=False)
    try:
        sent = bot.send_message(message.chat.id, text, parse_mode="Markdown", reply_markup=markup)
    except Exception:
        sent = bot.send_message(message.chat.id, text, reply_markup=markup)
    mark_non_chat_message(sent, kind="session")

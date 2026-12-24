"""User-facing Growth & Monetization handlers:
- `/vip`, `/invite`, `/plan`: VIP status, Referral Hub, Telegram Stars (`XTR`) plans
- `/redeem <CODE>`: activate single-use or campaign VIP codes
- `/model`: per-user Tiered Model Picker (`free` / `vip` profiles)
- `pre_checkout_query` + `successful_payment`: native Telegram Stars checkout
- Unified `growth_*` callback router
"""
from __future__ import annotations

import logging

from telebot import types

from ai import agnes
from bots import admin_notifier, bot, get_bot_identity
from handlers.shared import is_admin
from services import growth as growth_svc
from services import llm_profiles as llm_prof
from services import panel_controls as pc
from services import panel_settings as ps
from services.streaming import _safe_reply_to, escape_markdown

log = logging.getLogger("L-bot")


def _build_vip_hub(user_id: int):
    ident = get_bot_identity()
    username = (ident.get("username") or "").strip()
    prog = growth_svc.referral_progress(user_id)
    bonus_today = pc.get_bonus_quota_today(user_id)
    status_line = growth_svc.format_vip_status_fa(user_id)

    lines = [
        "💎 **اشتراک ویژه (VIP) و دعوت دوستان**\n",
        f"📊 وضعیت فعلی: **{status_line}**",
    ]
    if bonus_today > 0:
        lines.append(f"🎁 پیام هدیه امروز شما: `+{bonus_today}`")
    lines.extend([
        "",
        "✨ **امکانات VIP:**",
        "• پیام، عکس، ویس، فایل و دانلود نامحدود (بدون سهمیه روزانه)",
        "• انتخاب مدل‌های هوش مصنوعی پیشرفته (`/model`)",
        "• بدون محدودیت سرعت و معاف از عضویت اجباری",
        "",
        f"🎁 **دعوت رایگان:** به ازای هر دوست `+{growth_svc.REFERRAL_BONUS_CHAT_REFERRER}` پیام هدیه امروز، "
        f"و هر **{prog['every_n']} دعوت** ← **{prog['vip_days']} روز VIP رایگان**!",
        f"👥 دعوت‌های شما: `{prog['total']}` _(تا هدیه بعدی: {prog['needed']} نفر)_",
        "",
        "🎫 کد اشتراک داری؟ بفرست: `/redeem CODE`",
    ])

    kb = types.InlineKeyboardMarkup()
    if growth_svc.stars_enabled():
        for plan_key in growth_svc.STAR_PLAN_ORDER:
            plan = growth_svc.STAR_PLANS[plan_key]
            kb.row(types.InlineKeyboardButton(plan["short"], callback_data=f"growth_buy_{plan_key}"))
    if username:
        ref_url = f"https://t.me/{username}?start=ref_{user_id}"
        share_url = (
            f"https://t.me/share/url?url={ref_url}"
            "&text=با این ربات هوش مصنوعی ال (چت، ویس، PDF، دانلود اینستا/یوتیوب و حکم و شطرنج آنلاین) کار کن!"
        )
        kb.row(
            types.InlineKeyboardButton("🔗 لینک دعوت من", callback_data="growth_ref"),
            types.InlineKeyboardButton("📤 اشتراک‌گذاری سریع", url=share_url),
        )
    else:
        kb.row(types.InlineKeyboardButton("🔗 لینک دعوت من", callback_data="growth_ref"))
    kb.row(
        types.InlineKeyboardButton("🧠 انتخاب مدل AI", callback_data="growth_model"),
        types.InlineKeyboardButton("⬅️ منوی اصلی", callback_data="start_hub_home"),
    )
    return "\n".join(lines), kb


def _build_referral_view(user_id: int):
    ident = get_bot_identity()
    username = (ident.get("username") or "").strip()
    prog = growth_svc.referral_progress(user_id)
    ref_link = f"https://t.me/{username}?start=ref_{user_id}" if username else "(یوزرنیم ربات نامشخص)"
    filled = "🟩" * prog["into_cycle"] + "⬜" * (prog["every_n"] - prog["into_cycle"])

    text = (
        "🎁 **دعوت از دوستان و دریافت VIP رایگان**\n\n"
        f"🔗 لینک اختصاصی شما:\n`{ref_link}`\n\n"
        f"👥 تعداد دعوت‌های موفق: `{prog['total']}` نفر\n"
        f"📊 پیشرفت تا ۳ روز VIP بعدی: {filled} (`{prog['into_cycle']}/{prog['every_n']}`)\n\n"
        f"• با عضویت هر دوست جدید: شما `+{growth_svc.REFERRAL_BONUS_CHAT_REFERRER}` پیام و دوستتان `+{growth_svc.REFERRAL_BONUS_CHAT_REFERRED}` پیام هدیه امروز می‌گیرید.\n"
        f"• به محض رسیدن به هر **{prog['every_n']} نفر**، **{prog['vip_days']} روز اشتراک VIP** به‌صورت خودکار برای شما فعال می‌شود!\n"
        f"• 🏘 **پاداش گروه:** با اضافه کردن ال به یک گروه بالای **{growth_svc.GROUP_ADD_MIN_MEMBERS} عضو** هم **{growth_svc.GROUP_ADD_VIP_DAYS} روز VIP رایگان** می‌گیرید!"
    )
    kb = types.InlineKeyboardMarkup()
    if username:
        share_url = (
            f"https://t.me/share/url?url={ref_link}"
            "&text=بیا با ربات هوشمند ال چت کن، فایل و ویس خلاصه کن و آنلاین حکم و شطرنج بازی کن!"
        )
        kb.row(types.InlineKeyboardButton("📤 ارسال لینک برای دوستان", url=share_url))
    kb.row(types.InlineKeyboardButton("⬅️ بازگشت به اشتراک VIP", callback_data="growth_vip"))
    return text, kb


def _build_model_picker_view(user_id: int):
    is_priv_vip = is_admin(user_id) or pc.is_vip(user_id)
    cur_pid = llm_prof.get_user_model_profile_id(user_id)
    global_model = agnes.get_active_config().get("chat_model", "default")
    profiles = llm_prof.list_selectable_profiles(include_admin=is_admin(user_id))

    active_label = f"پیش‌فرض ربات (`{escape_markdown(global_model)}`)"
    if cur_pid:
        p_cur = llm_prof.get_profile(cur_pid)
        if p_cur and llm_prof.user_can_use_profile(user_id, p_cur):
            active_label = f"**{escape_markdown(p_cur['name'])}** (`{escape_markdown(p_cur['model'])}`)"

    lines = [
        "🧠 **انتخاب مدل هوش مصنوعی**\n",
        f"⚡ مدل فعال شما: {active_label}\n",
    ]
    kb = types.InlineKeyboardMarkup()
    if not profiles:
        lines.append("_فعلاً مدل اضافی برای انتخاب کاربران تعریف نشده است؛ از مدل پیش‌فرض ربات استفاده می‌کنید._")
    else:
        for p in profiles:
            pid = p["id"]
            acc = p.get("access", "admin")
            locked = acc == "vip" and not is_priv_vip
            mark = "✅ " if cur_pid == pid and not locked else ("🔒 " if locked else "🔘 ")
            tier_tag = " ⭐VIP" if acc == "vip" else (" 🛡Admin" if acc == "admin" else "")
            lines.append(f"{mark}**{escape_markdown(p['name'])}**{tier_tag} — `{escape_markdown(p['model'])}`")
            kb.row(types.InlineKeyboardButton(
                f"{mark}{p['name'][:26]}{tier_tag}",
                callback_data=f"growth_mset_{pid}",
            ))
    kb.row(types.InlineKeyboardButton(
        f"{'✅ ' if not cur_pid else ''}↩️ مدل پیش‌فرض ربات",
        callback_data="growth_mset_default",
    ))
    if not is_priv_vip:
        kb.row(types.InlineKeyboardButton("💎 ارتقا به VIP برای مدل‌های پیشرفته", callback_data="growth_vip"))
    kb.row(types.InlineKeyboardButton("⬅️ منوی اصلی", callback_data="start_hub_home"))
    return "\n".join(lines), kb


@bot.message_handler(commands=["vip", "invite", "plan"])
def handle_vip_command(message):
    try:
        if message.chat.type != "private":
            ident = get_bot_identity()
            uname = ident.get("username") or ""
            kb = types.InlineKeyboardMarkup()
            if uname:
                kb.row(types.InlineKeyboardButton("💎 مشاهده اشتراک VIP و دعوت دوستان", url=f"https://t.me/{uname}?start=vip"))
            _safe_reply_to(
                bot, message,
                "💎 مدیریت اشتراک VIP، دعوت دوستان و پرداخت استارز در پی‌وی ربات در دسترس است.",
                reply_markup=kb if uname else None,
            )
            return
        text, kb = _build_vip_hub(message.from_user.id)
        _safe_reply_to(bot, message, text, parse_mode="Markdown", reply_markup=kb)
    except Exception:
        log.error("VIP COMMAND ERROR", exc_info=True)
        _safe_reply_to(bot, message, "❌ خطا در بارگذاری صفحه VIP.")


@bot.message_handler(commands=["redeem"])
def handle_redeem_command(message):
    try:
        if message.chat.type != "private":
            _safe_reply_to(bot, message, "🎫 برای امنیت کد هدیه، دستور `/redeem` را فقط در پی‌وی ربات ارسال کنید.", parse_mode="Markdown")
            return
        parts = (message.text or "").split(maxsplit=1)
        raw_code = parts[1].strip() if len(parts) > 1 else ""
        res = growth_svc.redeem_code_for_user(message.from_user.id, raw_code)
        if res["ok"]:
            ps.audit(message.from_user.id, "redeem_code", res["code"], f"days={res['vip_days']}")
        _safe_reply_to(bot, message, res["message"], parse_mode="Markdown")
    except Exception:
        log.error("REDEEM COMMAND ERROR", exc_info=True)
        _safe_reply_to(bot, message, "❌ خطا در بررسی کد هدیه.")


@bot.message_handler(commands=["model"])
def handle_model_command(message):
    try:
        if message.chat.type != "private":
            _safe_reply_to(bot, message, "🧠 انتخاب مدل شخصی در پی‌وی ربات انجام می‌شود (`/model`).", parse_mode="Markdown")
            return
        text, kb = _build_model_picker_view(message.from_user.id)
        _safe_reply_to(bot, message, text, parse_mode="Markdown", reply_markup=kb)
    except Exception:
        log.error("MODEL COMMAND ERROR", exc_info=True)
        _safe_reply_to(bot, message, "❌ خطا در بارگذاری لیست مدل‌ها.")


@bot.pre_checkout_query_handler(func=lambda q: True)
def handle_pre_checkout(pre_checkout_query):
    """Validate Telegram Stars (XTR) pre-checkout within 10s."""
    try:
        parsed = growth_svc.parse_invoice_payload(getattr(pre_checkout_query, "invoice_payload", ""))
        if not parsed or not growth_svc.stars_enabled():
            bot.answer_pre_checkout_query(
                pre_checkout_query.id,
                ok=False,
                error_message="این پلن در حال حاضر در دسترس نیست.",
            )
            return
        plan_key, _uid = parsed
        plan = growth_svc.STAR_PLANS[plan_key]
        if int(getattr(pre_checkout_query, "total_amount", 0)) < int(plan["stars"]):
            bot.answer_pre_checkout_query(
                pre_checkout_query.id,
                ok=False,
                error_message="مبلغ پرداخت با پلن انتخابی مطابقت ندارد.",
            )
            return
        bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)
    except Exception:
        log.error("PRE_CHECKOUT ERROR", exc_info=True)
        try:
            bot.answer_pre_checkout_query(pre_checkout_query.id, ok=False, error_message="خطای موقت؛ دوباره تلاش کنید.")
        except Exception:
            pass


@bot.message_handler(content_types=["successful_payment"])
def handle_successful_payment(message):
    """Idempotently fulfill a completed Telegram Stars (`XTR`) payment."""
    try:
        sp = getattr(message, "successful_payment", None)
        if not sp:
            return
        uid = message.from_user.id
        payload = getattr(sp, "invoice_payload", "")
        amount = int(getattr(sp, "total_amount", 0) or 0)
        charge_id = getattr(sp, "telegram_payment_charge_id", "") or ""
        res = growth_svc.fulfill_star_payment(uid, payload, amount, charge_id)
        if not res["ok"]:
            log.warning("Star payment fulfillment failed for uid=%s: %s", uid, res)
            _safe_reply_to(bot, message, "⚠️ پرداخت دریافت شد اما در فعال‌سازی خطا رخ داد. لطفاً به ادمین اطلاع دهید.")
            return
        plan = res["plan"]
        if not res["duplicate"]:
            ps.audit(uid, "star_payment", plan["key"], f"{amount}XTR")
            admin_notifier.notify(
                "star_payment_received",
                f"User {uid} purchased {plan['key']} for {amount} Stars (charge={charge_id[:20]}).",
            )
        _safe_reply_to(
            bot,
            message,
            f"🎉 **پرداخت با موفقیت انجام شد!**\n\n"
            f"⭐ پلن: **{plan['title']}**\n"
            f"📊 وضعیت فعلی: {growth_svc.format_vip_status_fa(uid)}\n\n"
            "هم‌اکنون می‌توانید بدون محدودیت استفاده کنید و از `/model` مدل دلخواهتان را انتخاب کنید!",
            parse_mode="Markdown",
        )
    except Exception:
        log.error("SUCCESSFUL PAYMENT ERROR", exc_info=True)


@bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("growth_"))
def handle_growth_callback(call):
    """Unified callback router for VIP hub, Referral view, Stars checkout, and /model picker."""
    try:
        data = call.data or ""
        chat = call.message.chat
        uid = call.from_user.id

        def _edit_view(text, kb):
            try:
                bot.edit_message_text(
                    text, chat_id=chat.id, message_id=call.message.message_id,
                    parse_mode="Markdown", reply_markup=kb, disable_web_page_preview=True,
                )
            except Exception as e:
                if "message is not modified" not in str(e).lower():
                    try:
                        bot.edit_message_text(
                            text, chat_id=chat.id, message_id=call.message.message_id,
                            reply_markup=kb, disable_web_page_preview=True,
                        )
                    except Exception:
                        pass

        if data == "growth_vip":
            if getattr(chat, "type", "private") != "private":
                bot.answer_callback_query(call.id, "این بخش در چت خصوصی با ربات فعال است.", show_alert=True)
                return
            text, kb = _build_vip_hub(uid)
            _edit_view(text, kb)
            bot.answer_callback_query(call.id)
            return

        if data == "growth_ref":
            if getattr(chat, "type", "private") != "private":
                bot.answer_callback_query(call.id, "این بخش در چت خصوصی با ربات فعال است.", show_alert=True)
                return
            text, kb = _build_referral_view(uid)
            _edit_view(text, kb)
            bot.answer_callback_query(call.id)
            return

        if data.startswith("growth_buy_"):
            plan_key = data[len("growth_buy_"):]
            if not growth_svc.stars_enabled():
                bot.answer_callback_query(call.id, "پرداخت با استارز فعلاً غیرفعال است.", show_alert=True)
                return
            plan = growth_svc.STAR_PLANS.get(plan_key)
            if not plan:
                bot.answer_callback_query(call.id, "پلن نامعتبر است.")
                return
            bot.answer_callback_query(call.id, "⭐ در حال ارسال فاکتور استارز")
            sent_inv = bot.send_invoice(
                chat_id=chat.id,
                title=plan["title"],
                description=plan["description"],
                invoice_payload=growth_svc.build_invoice_payload(plan_key, uid),
                provider_token="",  # Required empty string for Telegram Stars (XTR)
                currency="XTR",
                prices=[types.LabeledPrice(label=plan["title"], amount=int(plan["stars"]))],
            )
            from services.reactions import mark_non_chat_message

            mark_non_chat_message(sent_inv, kind="invoice")
            return

        if data == "growth_model":
            if getattr(chat, "type", "private") != "private":
                bot.answer_callback_query(call.id, "انتخاب مدل در چت خصوصی با ربات فعال است.", show_alert=True)
                return
            text, kb = _build_model_picker_view(uid)
            _edit_view(text, kb)
            bot.answer_callback_query(call.id)
            return

        if data.startswith("growth_mset_"):
            target = data[len("growth_mset_"):]
            if target == "default":
                llm_prof.set_user_model_profile_id(uid, None)
                text, kb = _build_model_picker_view(uid)
                _edit_view(text, kb)
                bot.answer_callback_query(call.id, "✅ مدل روی پیش‌فرض ربات تنظیم شد.")
                return
            prof = llm_prof.get_profile(target)
            if not prof:
                bot.answer_callback_query(call.id, "❌ این مدل دیگر موجود نیست.", show_alert=True)
                return
            if not llm_prof.user_can_use_profile(uid, prof):
                text, kb = _build_vip_hub(uid)
                _edit_view(text, kb)
                bot.answer_callback_query(
                    call.id,
                    "🔒 این مدل مخصوص کاربران VIP است! می‌توانید با دعوت دوستان یا استارز VIP شوید.",
                    show_alert=True,
                )
                return
            llm_prof.set_user_model_profile_id(uid, target)
            text, kb = _build_model_picker_view(uid)
            _edit_view(text, kb)
            bot.answer_callback_query(call.id, f"✅ مدل فعال شما: {prof['name']}")
            return
    except Exception:
        log.error("GROWTH CALLBACK ERROR", exc_info=True)
        try:
            bot.answer_callback_query(call.id, "❌ خطا رخ داد.")
        except Exception:
            pass

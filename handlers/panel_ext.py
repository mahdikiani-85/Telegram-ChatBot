"""Extended Admin Panel inline UI & security controls:
- Force-Join multi-channel management + user `fsub_check` callback
- Global & per-user Daily Quota manager
- Per-user VIP, Temporary Mute, and Per-User Feature Blocks
- Live Games Arena dashboard
- Security & anti-spam center

Registers exactly TWO callback handlers (`pnl_x_*` guarded by `panel_guard`,
and `fsub_check` for end-users) so handler count stays compact and auditable.
"""
from __future__ import annotations

import logging
import secrets
import threading
import time

from telebot import types

from ai import agnes, agnes_decision, agnes_vision
from bots import bot, bot_light
from db import repo
from handlers.shared import is_admin, is_owner
from limits import spam_tracker
from services import decision_api as decision_svc
from services import digest as digest_svc
from services import growth as growth_svc
from services import llm_profiles as llm_prof
from services import media as media_svc
from services import panel_controls as pc
from services import panel_settings as ps
from services import personas as persona_svc
from services.streaming import _safe_reply_to, escape_markdown, to_fa_digits
from sessions import (
    PANEL_CUSTOM_PROMPT_BODY,
    PANEL_CUSTOM_PROMPT_EDIT,
    PANEL_CUSTOM_PROMPT_NAME,
    PANEL_DELMSG_LINK,
    PANEL_DIGEST_CUSTOM_ADD_TOPIC,
    PANEL_FSUB_ADD,
    PANEL_FSUB_TEXT,
    PANEL_LLM_ADD_ENDPOINT,
    PANEL_LLM_ADD_KEY,
    PANEL_LLM_ADD_MODEL,
    PANEL_LLM_GDEC_KEY,
    PANEL_LLM_GDEC_MODEL,
    PANEL_LLM_PICKER_SEARCH,
    PANEL_QUOTA_GLOBAL,
    PANEL_QUOTA_USER,
    PANEL_SHOP_CUSTOM_CODE,
    _llm_model_pickers,
    _panel_input_sessions,
)

log = logging.getLogger("L-bot")


def _btn(label, data):
    return types.InlineKeyboardButton(label, callback_data=data)


def _nav_markup(rows, back="pnl_home"):
    kb = types.InlineKeyboardMarkup()
    for row in rows:
        kb.row(*row)
    nav = []
    if back:
        nav.append(_btn("⬅️ بازگشت", back))
    if back != "pnl_home":
        nav.append(_btn("🏠 منوی اصلی", "pnl_home"))
    if nav:
        kb.row(*nav)
    return kb


def _edit(call, text, markup=None, parse_mode="Markdown"):
    try:
        bot.edit_message_text(
            text,
            chat_id=call.message.chat.id,
            message_id=call.message.message_id,
            parse_mode=parse_mode,
            reply_markup=markup,
            disable_web_page_preview=True,
        )
    except Exception as e:
        if "message is not modified" not in str(e).lower():
            try:
                bot.edit_message_text(
                    text,
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    reply_markup=markup,
                    disable_web_page_preview=True,
                )
            except Exception:
                log.debug("panel_ext edit failed", exc_info=True)
    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass


def _alert(call, text):
    try:
        bot.answer_callback_query(call.id, text[:190], show_alert=True)
    except Exception:
        pass


# =========================
# Helpers consumed by handlers/panel.py
# =========================
def user_extra_summary_lines(uid: int) -> list:
    """Extra status lines appended to the existing user detail card."""
    lines = []
    vip = pc.is_vip(uid)
    rem = pc.mute_remaining(uid)
    blocked = sorted(pc.get_user_blocked_features(uid))
    today = pc.today_iran_str()
    try:
        usage = repo.get_user_daily_usage(uid, today)
    except Exception:
        usage = {}

    if vip:
        vrem = pc.vip_remaining(uid)
        if vrem < 0:
            lines.append("⭐ وضعیت VIP: `فعال (دائمی · معاف از محدودیت‌ها)`")
        else:
            lines.append(f"⭐ وضعیت VIP: `فعال ({pc.format_duration_fa(vrem)} باقی‌مانده)`")
    if rem > 0:
        lines.append(f"🔇 سکوت موقت: `{pc.format_duration_fa(rem)} باقی‌مانده`")
    if blocked:
        lines.append("🚫 ویژگی‌های مسدود: `" + ", ".join(blocked) + "`")

    q_parts = []
    for cat in pc.DAILY_CATEGORIES:
        used = usage.get(cat, 0)
        ov = pc.get_user_daily_override(uid, cat)
        eff = pc.effective_daily_limit(uid, cat)
        if used or ov is not None or eff:
            cap_str = "∞" if eff == 0 else str(eff)
            tag = "★" if ov is not None else ""
            q_parts.append(f"{cat}:{used}/{cap_str}{tag}")
    if q_parts:
        lines.append("📊 مصرف امروز: `" + " | ".join(q_parts) + "`")
    return lines


def user_extra_buttons(uid: int, viewer_uid: int) -> list:
    """Extra inline button rows appended to the user detail keyboard."""
    if is_admin(uid):
        return []  # Admins/owner are always protected from user restrictions
    vip = pc.is_vip(uid)
    rem = pc.mute_remaining(uid)
    rows = [
        (
            _btn("⭐ حذف VIP" if vip else "⭐ ارتقا به VIP", f"pnl_x_uvip_{uid}"),
            _btn("🔊 لغو سکوت" if rem > 0 else "🔇 سکوت موقت", f"pnl_x_umute_{uid}"),
        ),
        (
            _btn("📊 سهمیه روزانه کاربر", f"pnl_x_uquota_{uid}"),
            _btn("🚫 محدودیت ویژگی‌ها", f"pnl_x_ublock_{uid}"),
        ),
    ]
    return rows


# =========================
# 1. Force-Join UI
# =========================
def _render_fsub(call):
    enabled = pc.fsub_enabled()
    scope = pc.fsub_scope()
    channels = pc.get_fsub_channels()
    custom_text = pc.fsub_custom_text()

    lines = [
        "🔒 **مدیریت عضویت اجباری (Force Join)**\n",
        f"• وضعیت: `{'فعال ✅' if enabled else 'غیرفعال ⏸'}`",
        f"• محدوده اعمال: `{'پی‌وی و گروه‌ها' if scope == 'all' else 'فقط چت خصوصی (پی‌وی)'}`",
        f"• تعداد کانال‌ها: `{len(channels)}/{pc.MAX_FSUB_CHANNELS}`",
        f"• مسدودشده‌ها (از شروع): `{pc.SECURITY_COUNTERS['fsub_blocked']}`",
        f"• متن سفارشی: `{'تنظیم شده' if custom_text else 'پیش‌فرض'}`",
        "",
    ]
    if channels:
        lines.append("**کانال‌های فعال:**")
        for idx, ch in enumerate(channels, 1):
            safe_title = escape_markdown(ch["title"])
            lines.append(f"{idx}. {safe_title} (`{ch['chat_id']}`)")
    else:
        lines.append("_هنوز کانالی اضافه نشده است. ربات باید در کانال ادمین باشد._")

    rows = [
        (
            _btn("⏸ غیرفعال کن" if enabled else "✅ فعال کن", "pnl_x_fsub_toggle"),
            _btn(
                "🎯 محدوده: همه" if scope == "all" else "🎯 محدوده: فقط پی‌وی",
                "pnl_x_fsub_scope",
            ),
        ),
        (
            _btn("➕ افزودن کانال", "pnl_x_fsub_add"),
            _btn("✏️ متن پیام", "pnl_x_fsub_text"),
        ),
    ]
    for idx, ch in enumerate(channels):
        rows.append((_btn(f"🗑 حذف {ch['title'][:22]}", f"pnl_x_fsub_del_{idx}"),))
    if custom_text:
        rows.append((_btn("♻️ ریست متن پیام", "pnl_x_fsub_text_reset"),))
    rows.append((_btn("🔄 پاکسازی کش عضویت", "pnl_x_fsub_clear"),))

    _edit(call, "\n".join(lines), _nav_markup(rows, back="pnl_home"))


# =========================
# 2. Global Daily Quota UI
# =========================
def _render_quota(call):
    today = pc.today_iran_str()
    try:
        totals = repo.get_daily_usage_totals(today)
    except Exception:
        totals = {}

    lines = [
        f"📊 **سهمیه روزانه پیام‌ها** (`{today}` ایران)\n",
        "_مقدار `۰` یعنی نامحدود. ادمین‌ها و کاربران VIP همیشه معاف‌اند._\n",
    ]
    rows = []
    for cat in pc.DAILY_CATEGORIES:
        cap = pc.get_global_daily_limit(cat)
        total_cnt, uniq_u = totals.get(cat, (0, 0))
        cap_lbl = "نامحدود" if cap == 0 else f"{cap}/روز"
        lines.append(
            f"• {pc.DAILY_LABELS[cat]}: `{cap_lbl}`  (امروز: `{total_cnt}` پیام · `{uniq_u}` کاربر)"
        )
        rows.append((_btn(f"{pc.DAILY_LABELS[cat]} ({cap_lbl})", f"pnl_x_qcat_{cat}"),))

    _edit(call, "\n".join(lines), _nav_markup(rows, back="pnl_home"))


def _render_quota_cat(call, cat: str):
    if cat not in pc.DAILY_CATEGORIES:
        return _alert(call, "دسته نامعتبر")
    cap = pc.get_global_daily_limit(cat)
    cap_lbl = "نامحدود (۰)" if cap == 0 else str(cap)
    text = (
        f"📊 **تنظیم سهمیه روزانه: {pc.DAILY_LABELS[cat]}**\n\n"
        f"سقف فعلی هر کاربر در روز: `{cap_lbl}`\n\n"
        "یکی از مقادیر آماده را انتخاب کنید یا عدد دلخواه بفرستید:"
    )
    rows = [
        (_btn("♾ نامحدود", f"pnl_x_qset_{cat}_0"), _btn("۱۰", f"pnl_x_qset_{cat}_10"), _btn("۲۰", f"pnl_x_qset_{cat}_20")),
        (_btn("۵۰", f"pnl_x_qset_{cat}_50"), _btn("۱۰۰", f"pnl_x_qset_{cat}_100"), _btn("۲۵۰", f"pnl_x_qset_{cat}_250")),
        (_btn("⌨️ وارد کردن عدد دلخواه", f"pnl_x_qcustom_{cat}"),),
    ]
    _edit(call, text, _nav_markup(rows, back="pnl_x_quota"))


# =========================
# 3. Per-User Controls UI (Mute / Quota / Feature Block / VIP)
# =========================
def _render_user_mute(call, uid: int):
    if is_admin(uid):
        return _alert(call, "ادمین‌ها را نمی‌توان سکوت کرد.")
    rem = pc.mute_remaining(uid)
    status = f"🔇 سکوت فعال (`{pc.format_duration_fa(rem)}` باقی‌مانده)" if rem > 0 else "🔊 فعال (بدون سکوت)"
    text = (
        f"🔇 **سکوت موقت کاربر `{uid}`**\n\n"
        f"وضعیت فعلی: {status}\n\n"
        "مدت زمان سکوت موقت را انتخاب کنید:"
    )
    rows = [
        (_btn("۱۵ دقیقه", f"pnl_x_umuteset_{uid}_900"), _btn("۱ ساعت", f"pnl_x_umuteset_{uid}_3600")),
        (_btn("۶ ساعت", f"pnl_x_umuteset_{uid}_21600"), _btn("۲۴ ساعت", f"pnl_x_umuteset_{uid}_86400")),
        (_btn("۷ روز", f"pnl_x_umuteset_{uid}_604800"), _btn("🔊 لغو سکوت", f"pnl_x_umuteset_{uid}_0")),
    ]
    _edit(call, text, _nav_markup(rows, back=f"pnl_user_{uid}"))


def _render_user_quota(call, uid: int):
    today = pc.today_iran_str()
    try:
        usage = repo.get_user_daily_usage(uid, today)
    except Exception:
        usage = {}
    lines = [
        f"📊 **سهمیه روزانه اختصاصی کاربر `{uid}`**\n",
        f"تاریخ: `{today}` | VIP: `{'بله ⭐' if pc.is_vip(uid) else 'خیر'}`\n",
    ]
    rows = []
    for cat in pc.DAILY_CATEGORIES:
        used = usage.get(cat, 0)
        ov = pc.get_user_daily_override(uid, cat)
        eff = pc.effective_daily_limit(uid, cat)
        ov_txt = "سراسری" if ov is None else ("نامحدود" if ov == -1 else f"اختصاصی {ov}")
        cap_txt = "∞" if eff == 0 else str(eff)
        lines.append(f"• {pc.DAILY_LABELS[cat]}: `{used}/{cap_txt}` ({ov_txt})")
        rows.append((_btn(f"{pc.DAILY_LABELS[cat]} ({ov_txt})", f"pnl_x_uqcat_{uid}_{cat}"),))
    rows.append((_btn("♻️ صفر کردن مصرف امروز کاربر", f"pnl_x_uqreset_{uid}"),))
    _edit(call, "\n".join(lines), _nav_markup(rows, back=f"pnl_user_{uid}"))


def _render_user_quota_cat(call, uid: int, cat: str):
    if cat not in pc.DAILY_CATEGORIES:
        return _alert(call, "دسته نامعتبر")
    ov = pc.get_user_daily_override(uid, cat)
    gcap = pc.get_global_daily_limit(cat)
    ov_txt = "پیش‌فرض سراسری" if ov is None else ("نامحدود (∞)" if ov == -1 else str(ov))
    text = (
        f"📊 **سهمیه `{pc.DAILY_LABELS[cat]}` برای کاربر `{uid}`**\n\n"
        f"• تنظیم اختصاصی فعلی: `{ov_txt}`\n"
        f"• سقف سراسری: `{'نامحدود' if gcap == 0 else gcap}`\n"
    )
    rows = [
        (_btn("↩ پیش‌فرض سراسری", f"pnl_x_uqset_{uid}_{cat}_0"), _btn("♾ نامحدود", f"pnl_x_uqset_{uid}_{cat}_-1")),
        (_btn("۵", f"pnl_x_uqset_{uid}_{cat}_5"), _btn("۱۵", f"pnl_x_uqset_{uid}_{cat}_15"), _btn("۵۰", f"pnl_x_uqset_{uid}_{cat}_50")),
        (_btn("⌨️ عدد دلخواه", f"pnl_x_uqcustom_{uid}_{cat}"),),
    ]
    _edit(call, text, _nav_markup(rows, back=f"pnl_x_uquota_{uid}"))


def _render_user_blocks(call, uid: int):
    if is_admin(uid):
        return _alert(call, "ویژگی‌های ادمین قابل مسدودسازی نیست.")
    blocked = pc.get_user_blocked_features(uid)
    lines = [
        f"🚫 **محدودیت ویژگی‌ها برای کاربر `{uid}`**\n",
        "با کلیک روی هر ویژگی، دسترسی این کاربر را باز یا بسته کنید:",
    ]
    rows = []
    pair = []
    for feat in pc.BLOCKABLE_FEATURES:
        is_blk = feat in blocked
        pair.append(_btn(f"{'🚫' if is_blk else '✅'} {feat}", f"pnl_x_ubflip_{uid}_{feat}"))
        if len(pair) == 2:
            rows.append(tuple(pair))
            pair = []
    if pair:
        rows.append(tuple(pair))
    _edit(call, "\n".join(lines), _nav_markup(rows, back=f"pnl_user_{uid}"))


# =========================
# 4. Live Games Arena Dashboard
# =========================
def _render_arena(call):
    from games.hub import hub
    from games.store import arena_store

    stats = hub.live_stats()
    playing = stats.get("playing_by_game", {})
    miniapp_on = ps.feature_enabled("miniapp")
    try:
        conn = arena_store._conn()
        total_matches = conn.execute("SELECT COUNT(*) FROM arena_matches").fetchone()[0]
        total_players = conn.execute("SELECT COUNT(*) FROM arena_players").fetchone()[0]
    except Exception:
        total_matches, total_players = 0, 0

    lines = [
        "🎮 **داشبورد زنده سالن بازی‌ها (Arena)**\n",
        f"• وضعیت مینی‌اپ: `{'فعال ✅' if miniapp_on else 'غیرفعال ⏸'}`",
        f"• کاربران آنلاین لحظه‌ای: `{stats.get('online', 0)}`",
        f"• اتاق‌های فعال کل: `{len(hub.rooms)}` (منتظر بازیکن: `{stats.get('open_rooms', 0)}`)",
        f"• در حال بازی: شطرنج `{playing.get('chess', 0)}` | حکم `{playing.get('hokm', 0)}` | ۴درردیف `{playing.get('connect4', 0)}` | دوز `{playing.get('xo', 0)}`",
        f"• کل بازیکنان ثبت‌شده: `{total_players}` | کل مسابقات: `{total_matches}`",
    ]
    rows = [
        (
            _btn("🔄 بروزرسانی", "pnl_x_arena"),
            _btn("⏸ خاموش کردن بازی‌ها" if miniapp_on else "✅ روشن کردن بازی‌ها", "pnl_x_arena_toggle"),
        ),
    ]
    _edit(call, "\n".join(lines), _nav_markup(rows, back="pnl_home"))


# =========================
# 5. Security Center
# =========================
def _render_security(call):
    from handlers.shared import get_cached_ban_ids

    owner = is_owner(call.from_user.id)
    vip_only = pc.vip_only_active()
    vips = pc.get_vip_ids()
    mutes = pc.get_active_mutes()
    bans = get_cached_ban_ids()

    lines = [
        "🔐 **مرکز امنیت و کنترل دسترسی**\n",
        f"• قفل حالت فقط-VIP: `{'فعال 🔒' if vip_only else 'غیرفعال 🔓'}`",
        f"• ضداسپم فعلی: `{spam_tracker.threshold}` پیام در ۱۵ث ← سکوت `{spam_tracker.mute_seconds}`ث",
        f"• کاربران VIP: `{len(vips)}` | سکوت موقت فعال: `{len(mutes)}` | بن دائم: `{len(bans)}`",
        "",
        "**آمار مسدودسازی (از شروع اجرا):**",
        f"• عضویت اجباری: `{pc.SECURITY_COUNTERS['fsub_blocked']}`",
        f"• سقف سهمیه روزانه: `{pc.SECURITY_COUNTERS['quota_blocked']}`",
        f"• سکوت موقت: `{pc.SECURITY_COUNTERS['mute_blocked']}`",
        f"• قفل VIP-Only: `{pc.SECURITY_COUNTERS['vip_only_blocked']}`",
    ]
    rows = [
        (
            _btn(f"⭐ لیست VIP ({len(vips)})", "pnl_x_sec_vips"),
            _btn(f"🔇 سکوت‌های فعال ({len(mutes)})", "pnl_x_sec_mutes"),
        ),
        (
            _btn("🛡 ضداسپم ملایم", "pnl_x_sec_spam_5_30"),
            _btn("🛡 استاندارد", "pnl_x_sec_spam_3_60"),
            _btn("🛡 سخت‌گیر", "pnl_x_sec_spam_2_300"),
        ),
    ]
    if owner:
        rows.insert(
            0,
            (_btn("🔓 لغو قفل VIP-Only" if vip_only else "🔒 فعال‌سازی قفل VIP-Only", "pnl_x_sec_viponly"),),
        )
    _edit(call, "\n".join(lines), _nav_markup(rows, back="pnl_home"))


def _render_uid_list(call, title: str, items: list, empty_msg: str):
    lines = [f"**{title}**\n"]
    rows = []
    if not items:
        lines.append(f"_{empty_msg}_")
    else:
        for uid, note in items[:15]:
            lines.append(f"• `{uid}` — {note}")
            rows.append((_btn(f"👤 مدیریت {uid}", f"pnl_user_{uid}"),))
    _edit(call, "\n".join(lines), _nav_markup(rows, back="pnl_x_sec"))


# =========================
# 6. Per-Group Custom Daily Digest
# =========================
_SRC_LANG_LABELS = {
    "fa": "🇮🇷 منابع فارسی",
    "en": "🇬🇧 منابع انگلیسی",
    "both": "🌐 هر دو (فارسی + انگلیسی)",
}
_OUT_LANG_LABELS = {
    "fa": "🇮🇷 فارسی",
    "en": "🇬🇧 انگلیسی",
}


def _parse_cid(raw_s: str):
    if not raw_s or not raw_s.lstrip("-").isdigit():
        return None
    try:
        return int(raw_s)
    except ValueError:
        return None


def _render_group_custom_digest(call, cid: int):
    if not repo.is_known_digest_group(cid):
        return _alert(call, "❌ گروه در دسترس نیست.")
    known = repo.get_known_chat(str(cid))
    title = (known[3] or known[2] or str(cid)) if known else str(cid)
    cfg = digest_svc.get_or_init_group_custom_digest(cid)
    enabled = bool(cfg.get("enabled") and cfg.get("topics"))
    topics = cfg.get("topics") or []
    src_lang = cfg.get("source_lang", "fa")
    out_lang = cfg.get("output_lang", "fa")

    try:
        mode = ps.get_digest_modes().get(str(cid), ("standard", None))[0]
    except Exception:
        mode = "standard"

    lines = [
        f"⚙️ **شخصی‌سازی دایجست گروه**\n",
        f"💬 گروه: **{escape_markdown(str(title)[:50])}** (`{cid}`)",
        f"🔘 وضعیت شخصی‌سازی: `{'فعال ✅' if enabled else 'غیرفعال ⚪ (حالت پیش‌فرض/پروفایل)'}`",
    ]
    if mode == "off":
        lines.append("⚠️ _توجه: دایجست این گروه در حالت خاموش (Off) است و ارسال نخواهد شد._")
    lines.extend([
        f"🌐 زبان منابع خبر: `{_SRC_LANG_LABELS.get(src_lang, src_lang)}`",
        f"📝 زبان خبر نهایی: `{_OUT_LANG_LABELS.get(out_lang, out_lang)}`",
        f"\n📋 **موضوعات فعال ({len(topics)}/{digest_svc.CUSTOM_DIGEST_MAX_TOPICS}):**",
    ])
    if not topics:
        lines.append("_هیچ موضوعی تعریف نشده است. یک موضوع اضافه کنید._")
    else:
        for i, t in enumerate(topics, 1):
            t_title = escape_markdown(t["title"])
            if t.get("query") and t["query"] != t["title"]:
                lines.append(f"{i}. **{t_title}** — `{escape_markdown(t['query'][:60])}`")
            else:
                lines.append(f"{i}. **{t_title}**")

    rows = [
        (
            _btn(
                "🔴 غیرفعال‌سازی شخصی‌سازی" if enabled else "🟢 فعال‌سازی شخصی‌سازی",
                f"pnl_x_dgctog_{cid}",
            ),
        ),
        (
            _btn("➕ افزودن موضوع", f"pnl_x_dgcadd_{cid}"),
            _btn("♻️ موضوعات پیش‌فرض", f"pnl_x_dgcreset_{cid}"),
        ),
    ]
    for i, t in enumerate(topics):
        short_title = t["title"][:24] + ("…" if len(t["title"]) > 24 else "")
        rows.append((_btn(f"🗑 حذف: {short_title}", f"pnl_x_dgcdel_{cid}_{i}"),))

    rows.append((
        _btn(f"{'✅ ' if src_lang == 'fa' else ''}🇮🇷 منبع فارسی", f"pnl_x_dgcsrc_{cid}_fa"),
        _btn(f"{'✅ ' if src_lang == 'en' else ''}🇬🇧 منبع انگلیسی", f"pnl_x_dgcsrc_{cid}_en"),
        _btn(f"{'✅ ' if src_lang == 'both' else ''}🌐 هر دو", f"pnl_x_dgcsrc_{cid}_both"),
    ))
    rows.append((
        _btn(f"{'✅ ' if out_lang == 'fa' else ''}🇮🇷 خروجی فارسی", f"pnl_x_dgcout_{cid}_fa"),
        _btn(f"{'✅ ' if out_lang == 'en' else ''}🇬🇧 خروجی انگلیسی", f"pnl_x_dgcout_{cid}_en"),
    ))
    rows.append((
        _btn("👁 پیش‌نمایش در پی‌وی", f"pnl_x_dgcprev_{cid}"),
        _btn("📤 ارسال الان به گروه", f"pnl_x_dgcsend_{cid}"),
    ))
    _edit(call, "\n".join(lines), _nav_markup(rows, back=f"pnl_dggrp_{cid}"))


# =========================
# 7. LLM Model & Endpoint Manager (Owner-Only)
# =========================
def _render_llm_home(call):
    chat_cfg = agnes.get_active_config()
    vis_cfg = agnes_vision.get_active_config()
    dec_cfg = agnes_decision.get_active_config()
    img_cfg = agnes.get_active_image_config()
    fb_cfg = agnes.get_fallback_config()
    active = llm_prof.get_active_ids()
    profiles = llm_prof.list_profiles()

    chat_host = llm_prof.endpoint_host(chat_cfg["chat_base"])
    vis_host = llm_prof.endpoint_host(vis_cfg["chat_base"])
    img_host = llm_prof.endpoint_host(img_cfg["image_base"])
    lines = [
        "🤖 **مدیریت مدل و اندپوینت هوش مصنوعی**\n",
        f"💬 **مدل پاسخ نهایی (چت):** `{escape_markdown(chat_cfg['chat_model'])}`",
        f"   🌐 اندپوینت: `{escape_markdown(chat_host)}`"
        + (" _(سفارشی)_" if active["chat"] else " _(پیش‌فرض .env)_"),
    ]
    if active.get("decision"):
        dec_host = llm_prof.endpoint_host(dec_cfg["chat_base"])
        lines.append(f"🧭 **مدل تصمیم‌گیرنده / اقدام‌کننده:** `{escape_markdown(dec_cfg['chat_model'])}`")
        lines.append(f"   🌐 اندپوینت: `{escape_markdown(dec_host)}` _(جداگانه)_")
    else:
        lines.append("🧭 **مدل تصمیم‌گیرنده / اقدام‌کننده:** `مشترک با مدل پاسخ نهایی`")
    lines.extend([
        f"👁 **مدل ویژن (تحلیل عکس):** `{escape_markdown(vis_cfg['chat_model'])}`",
        f"   🌐 اندپوینت: `{escape_markdown(vis_host)}`"
        + (" _(سفارشی)_" if active["vision"] else " _(پیش‌فرض .env)_"),
        f"🎨 **مدل تصویرسازی (/pic):** `{escape_markdown(img_cfg['image_model'])}`",
        f"   🌐 اندپوینت: `{escape_markdown(img_host)}`"
        + (" _(سفارشی)_" if active.get("image") else " _(پیش‌فرض .env)_"),
    ])
    if fb_cfg:
        lines.append(
            f"🛡 **مدل پشتیبان (Auto-Failover):** `{escape_markdown(fb_cfg['chat_model'])}` "
            f"@ `{escape_markdown(llm_prof.endpoint_host(fb_cfg['chat_base']))}`"
        )
    else:
        lines.append("🛡 **مدل پشتیبان (Auto-Failover):** `تنظیم نشده`")
    gd_cfg = decision_svc.get_config()
    if gd_cfg["active"]:
        gd_src = "پنل" if gd_cfg["key_source"] == "panel" else ".env"
        lines.append(
            f"⚡ **روتر Gemini Decision:** `{escape_markdown(gd_cfg['model'])}` _(فعال · {gd_src})_"
        )
    elif gd_cfg["api_key"] and not gd_cfg["enabled"]:
        lines.append(f"⚡ **روتر Gemini Decision:** `{escape_markdown(gd_cfg['model'])}` _(غیرفعال موقت)_")
    else:
        lines.append("⚡ **روتر Gemini Decision:** `تنظیم نشده`")
    lines.append(f"\n📋 **لیست پروفایل‌های ذخیره‌شده ({len(profiles)}/{llm_prof.MAX_LLM_PROFILES}):**")
    rows = [
        (
            _btn("➕ افزودن مدل چت/متنی", "pnl_x_llm_add"),
            _btn("🎨 افزودن مدل تصویرساز", "pnl_x_llm_addimg"),
        ),
        (
            _btn("⚡ Gemini Decision 2", "pnl_x_llm_gdec"),
            _btn("📊 مصرف توکن و آمار", "pnl_x_llm_usage"),
        ),
    ]
    if not profiles:
        lines.append("_هنوز پروفایلی اضافه نشده است. دکمه «افزودن» را بزنید._")
    else:
        for i, p in enumerate(profiles, 1):
            pid = p["id"]
            badges = []
            if active["chat"] == pid:
                badges.append("✅ پاسخ نهایی")
            if active.get("decision") == pid:
                badges.append("🧭 تصمیم‌گیرنده")
            if active["vision"] == pid:
                badges.append("👁 ویژن")
            if active.get("image") == pid:
                badges.append("🎨 تصویرساز")
            if active.get("fallback") == pid:
                badges.append("🛡 پشتیبان")
            badge_str = f" ({' · '.join(badges)})" if badges else (" _(تصویرساز)_" if p.get("kind") == "image" else "")
            lines.append(
                f"{i}. **{escape_markdown(p['name'])}**{badge_str}\n"
                f"   `{escape_markdown(p['model'])}` @ `{escape_markdown(llm_prof.endpoint_host(p['endpoint']))}`"
            )
            icon = (
                "🎨 " if (active.get("image") == pid or p.get("kind") == "image")
                else ("✅ " if active["chat"] == pid
                      else ("🧭 " if active.get("decision") == pid
                            else ("🛡 " if active.get("fallback") == pid
                                  else ("👁 " if active["vision"] == pid else "🔘 "))))
            )
            label = f"{icon}{p['name'][:30]}"
            rows.append((_btn(label, f"pnl_x_llm_view_{pid}"),))

    rst_row = []
    if active["chat"]:
        rst_row.append(_btn("↩️ چت به .env", "pnl_x_llm_rst_chat"))
    if active.get("decision"):
        rst_row.append(_btn("↩️ تصمیم‌گیرنده به چت", "pnl_x_llm_rst_dec"))
    if active["vision"]:
        rst_row.append(_btn("↩️ ویژن به .env", "pnl_x_llm_rst_vis"))
    if active.get("image"):
        rst_row.append(_btn("↩️ تصویرساز به .env", "pnl_x_llm_rst_img"))
    if active.get("fallback"):
        rst_row.append(_btn("↩️ حذف پشتیبان", "pnl_x_llm_rst_fb"))
    if rst_row:
        for idx in range(0, len(rst_row), 2):
            rows.append(tuple(rst_row[idx : idx + 2]))
    _edit(call, "\n".join(lines), _nav_markup(rows, back="pnl_home"))


def _render_llm_gdec(call, extra_note: str = ""):
    cfg = decision_svc.get_config()
    st = decision_svc.get_stats()
    src_lbl = {"panel": "پنل", "env": ".env", "none": "تنظیم نشده"}.get(cfg["key_source"], cfg["key_source"])
    m_src_lbl = "پنل" if cfg["model_source"] == "panel" else ".env"
    state_lbl = (
        "فعال ✅" if cfg["active"]
        else ("غیرفعال موقت ⏸" if cfg["api_key"] else "کلید تنظیم نشده ⚪️")
    )
    lines = [
        "⚡ **تنظیمات روتر Gemini Decision 2 (Decisions API)**\n",
        "_در یک پاس سریع (~۱۵۰ms، بدون توکن خروجی) تصمیم می‌گیرد پیام کاربر چت است، سرچ وب، "
        "ساخت عکس، سرچ عکس، PDF، کد، یا فکت مهم برای حافظه بلندمدت._\n",
        f"• وضعیت: `{state_lbl}`",
        f"• مدل: `{escape_markdown(cfg['model'])}` _(منبع: {m_src_lbl})_",
        f"• کلید API: `{escape_markdown(cfg['masked_key'])}` _(منبع: {src_lbl})_",
        f"• آمار زنده: `{st['calls']}` درخواست · `{st['ok']}` موفق · `{st['errors']}` خطا"
        + (f" · آخرین تأخیر: `{st['last_ms']}ms`" if st["last_ms"] else ""),
    ]
    if st.get("last_error"):
        lines.append(f"• آخرین خطا: `{escape_markdown(st['last_error'][:120])}`")
    if extra_note:
        lines.append(f"\n{extra_note}")
    rows = [
        (
            _btn("⏸ غیرفعال کن" if cfg["enabled"] else "✅ فعال کن", "pnl_x_llm_gdec_toggle"),
            _btn("🧪 تست اتصال", "pnl_x_llm_gdec_test"),
        ),
        (
            _btn("🔑 تنظیم/تغییر کلید API", "pnl_x_llm_gdec_key"),
            _btn("🤖 تغییر مدل", "pnl_x_llm_gdec_model"),
        ),
    ]
    if cfg["key_source"] == "panel" or cfg["model_source"] == "panel" or cfg["enabled_source"] == "panel":
        rows.append((_btn("♻️ بازگشت به تنظیمات .env", "pnl_x_llm_gdec_reset"),))
    _edit(call, "\n".join(lines), _nav_markup(rows, back="pnl_x_llm"))


def _render_llm_usage(call):
    from datetime import timedelta
    from metrics import METRICS
    from timeutil import iran_now

    now_ir = iran_now()
    today_s = now_ir.strftime("%Y-%m-%d")
    cutoff_s = (now_ir - timedelta(days=6)).strftime("%Y-%m-%d")
    summary = repo.get_llm_usage_summary(today_s, cutoff_s)
    t_req, t_in, t_out = summary["today"]
    w_req, w_in, w_out = summary["window"]

    def _fmt(n):
        if n >= 1_000_000:
            return f"{n / 1_000_000:.2f}M"
        if n >= 1_000:
            return f"{n / 1_000:.1f}K"
        return str(n)

    t_usd = llm_prof.estimate_usage_usd(t_in, t_out)
    w_usd = llm_prof.estimate_usage_usd(w_in, w_out)
    lines = [
        "📊 **گزارش مصرف توکن و مدل‌ها**\n",
        f"📅 امروز (`{today_s}`): `{t_req}` درخواست · ورودی `{_fmt(t_in)}` · خروجی `{_fmt(t_out)}` · کل `{_fmt(t_in + t_out)}` · 💰 ~`${t_usd:.4f}`",
        f"📈 ۷ روز اخیر: `{w_req}` درخواست · کل توکن `{_fmt(w_in + w_out)}` · 💰 ~`${w_usd:.4f}`",
        f"🛡 تعداد Auto-Failover موفق (از ری‌استارت): `{METRICS.get('llm_failovers', 0)}`",
    ]
    if summary["by_model"]:
        lines.append("\n🤖 **تفکیک بر اساس مدل (۷ روز):**")
        for m, reqs, pin, pout in summary["by_model"]:
            lines.append(f"• `{escape_markdown(m[:36])}`: `{reqs}` req · `{_fmt(pin + pout)}` tok")
    if summary["by_feature"]:
        lines.append("\n🧩 **تفکیک بر اساس بخش (۷ روز):**")
        for feat, reqs, pin, pout in summary["by_feature"]:
            lines.append(f"• `{escape_markdown(feat)}`: `{reqs}` req · `{_fmt(pin + pout)}` tok")
    if summary["top_users"]:
        lines.append("\n👤 **پرمصرف‌ترین کاربران (۷ روز):**")
        for uid, reqs, total_tok in summary["top_users"]:
            lines.append(f"• `{uid}`: `{reqs}` req · `{_fmt(total_tok)}` tok")
    rows = [(_btn("🔄 بروزرسانی", "pnl_x_llm_usage"),)]
    _edit(call, "\n".join(lines), _nav_markup(rows, back="pnl_x_llm"))


_LLM_ACCESS_LABELS = {
    "admin": "🛡 فقط پیش‌فرض ادمین",
    "vip": "⭐ قابل انتخاب برای VIP",
    "free": "🌐 قابل انتخاب برای همه",
}


def _render_llm_detail(call, pid: str):
    p = llm_prof.get_profile(pid)
    if not p:
        _alert(call, "پروفایل پیدا نشد.")
        return _render_llm_home(call)
    active = llm_prof.get_active_ids()
    is_chat = active["chat"] == pid
    is_dec = active.get("decision") == pid
    is_vis = active["vision"] == pid
    is_img = active.get("image") == pid
    is_fb = active.get("fallback") == pid
    acc = p.get("access", "admin")
    p_kind = p.get("kind", "chat")
    cf_badge = " ☁️ _(Cloudflare Workers AI)_" if llm_prof.is_cloudflare_endpoint(p["endpoint"]) else ""
    lines = [
        "🤖 **جزئیات پروفایل مدل**\n",
        f"🏷 نام: **{escape_markdown(p['name'])}**{cf_badge}",
        f"🧠 مدل: `{escape_markdown(p['model'])}` (`{'🎨 تصویرساز' if p_kind == 'image' else '💬 متنی/چت'}`)",
        f"🌐 اندپوینت: `{escape_markdown(p['endpoint'])}`",
        f"🔑 API Key: `{escape_markdown(llm_prof.mask_api_key(p['api_key']))}`",
        f"🔐 دسترسی `/model`: `{_LLM_ACCESS_LABELS.get(acc, acc)}`",
        f"💬 مدل پاسخ نهایی (چت): `{'✅ فعال' if is_chat else 'غیرفعال'}`",
        f"🧭 مدل تصمیم‌گیرنده / اقدام‌کننده: `{'✅ فعال' if is_dec else 'غیرفعال'}`",
        f"🛡 پشتیبان (Auto-Failover): `{'✅ فعال' if is_fb else 'غیرفعال'}`",
        f"👁 ویژن (تحلیل عکس): `{'✅ فعال' if is_vis else 'غیرفعال'}`",
        f"🎨 تصویرساز (/pic): `{'✅ فعال' if is_img else 'غیرفعال'}`",
    ]
    rows = [
        (
            _btn("✅ فعال (تصمیم تصویرساز)" if is_img else "🎨 فعال برای تصویرسازی (/pic)", f"pnl_x_llm_img_{pid}"),
        ),
        (
            _btn("✅ فعال (پاسخ نهایی)" if is_chat else "⚡ پاسخ نهایی (چت)", f"pnl_x_llm_use_{pid}"),
            _btn("✅ فعال (تصمیم‌گیرنده)" if is_dec else "🧭 تصمیم‌گیرنده / اقدام", f"pnl_x_llm_dec_{pid}"),
        ),
        (
            _btn("✅ فعال (ویژن)" if is_vis else "👁 ویژن (تحلیل عکس)", f"pnl_x_llm_vis_{pid}"),
            _btn("✅ پشتیبان (Failover)" if is_fb else "🛡 پشتیبان (Failover)", f"pnl_x_llm_fb_{pid}"),
        ),
        (
            _btn(f"🔐 دسترسی: {_LLM_ACCESS_LABELS.get(acc, acc)}", f"pnl_x_llm_acc_{pid}"),
        ),
        (
            _btn("➕ مدل متنی روی این اندپوینت", f"pnl_x_llm_clone_{pid}"),
            _btn("🎨 مدل تصویرساز روی این اندپوینت", f"pnl_x_llm_cloneimg_{pid}"),
        ),
        (
            _btn("🧪 تست اتصال", f"pnl_x_llm_test_{pid}"),
            _btn("🗑 حذف این پروفایل", f"pnl_x_llm_del_{pid}"),
        ),
    ]
    _edit(call, "\n".join(lines), _nav_markup(rows, back="pnl_x_llm"))


_LLM_PICKER_PAGE_SIZE = 8


def _picker_filtered_models(picker: dict) -> list[str]:
    """Return the currently visible list of accessible models for `picker`,
    applying chat-only/all toggle, search filter, and live-probe denial filter."""
    base = picker.get("all_models") if picker.get("show_all") else picker.get("models")
    base = list(base or [])
    verified = picker.get("verified") or {}
    if picker.get("hide_denied", True):
        base = [m for m in base if verified.get(m) != "denied"]
    q = (picker.get("query") or "").strip().lower()
    if q:
        base = [m for m in base if q in m.lower()]
    return base


def _build_llm_picker_view(tok: str, picker: dict, page: int | None = None, notice: str = ""):
    """Build `(text, InlineKeyboardMarkup)` for the paginated accessible-model picker."""
    models = _picker_filtered_models(picker)
    total = len(models)
    pages = max(1, (total + _LLM_PICKER_PAGE_SIZE - 1) // _LLM_PICKER_PAGE_SIZE)
    cur_page = picker.get("page", 0) if page is None else int(page)
    cur_page = max(0, min(cur_page, pages - 1))
    picker["page"] = cur_page

    endpoint = picker.get("endpoint", "")
    masked_key = llm_prof.mask_api_key(picker.get("api_key", ""))
    query = (picker.get("query") or "").strip()
    verified = picker.get("verified") or {}
    picker_kind = picker.get("kind", "chat")
    is_img_picker = picker_kind == "image"
    denied_cnt = sum(1 for v in verified.values() if v == "denied")
    ok_cnt = sum(1 for v in verified.values() if v == "ok")

    hdr = (
        "🎨 **مرحله ۳ از ۳ — انتخاب مدل تصویرسازی**"
        if is_img_picker
        else "🤖 **مرحله ۳ از ۳ — انتخاب مدل از لیست قابل‌دسترس**"
    )
    cf_note = " ☁️ _(Cloudflare Workers AI)_" if llm_prof.is_cloudflare_endpoint(endpoint) else ""
    lines = [
        f"{hdr}\n",
        f"🌐 اندپوینت: `{escape_markdown(llm_prof.endpoint_host(endpoint))}`{cf_note}",
        f"🔑 کلید: `{escape_markdown(masked_key)}`",
        f"📋 مدل‌های قابل‌دسترس: `{to_fa_digits(total)}` مورد · صفحه `{to_fa_digits(cur_page + 1)}` از `{to_fa_digits(pages)}`",
    ]
    if query:
        lines.append(f"🔍 فیلتر فعال: `{escape_markdown(query)}`")
    if ok_cnt or denied_cnt:
        lines.append(
            f"🧪 نتیجه تست دسترسی: `{to_fa_digits(ok_cnt)}` تاییدشده"
            + (f" · `{to_fa_digits(denied_cnt)}` بدون دسترسی مخفی شد" if denied_cnt else "")
        )
    if notice:
        lines.append(f"\n{notice}")

    rows = []
    start = cur_page * _LLM_PICKER_PAGE_SIZE
    page_items = models[start : start + _LLM_PICKER_PAGE_SIZE]
    if not page_items:
        lines.append("\n_مدلی مطابق این فیلتر یافت نشد. فیلتر را پاک کنید یا نام مدل را دستی بفرستید._")
    else:
        lines.append("\nروی هر مدل بزنید تا اضافه شود _(یا نام دلخواه را مستقیم تایپ کنید)_:")
        for offset, mid in enumerate(page_items):
            abs_idx = start + offset
            st = verified.get(mid)
            prefix = "✅ " if st == "ok" else ("⏳ " if st == "transient" else ("🎨 " if is_img_picker else "🧠 "))
            btn_label = f"{prefix}{mid[:36]}"
            rows.append((_btn(btn_label, f"pnl_x_llm_pk_{tok}_{abs_idx}"),))

    if pages > 1:
        nav_row = []
        if cur_page > 0:
            nav_row.append(_btn("◀️ قبلی", f"pnl_x_llm_pg_{tok}_{cur_page - 1}"))
        nav_row.append(_btn(f"📄 {to_fa_digits(cur_page + 1)}/{to_fa_digits(pages)}", "pnl_x_llm_noop"))
        if cur_page < pages - 1:
            nav_row.append(_btn("بعدی ▶️", f"pnl_x_llm_pg_{tok}_{cur_page + 1}"))
        rows.append(tuple(nav_row))

    tool_row = []
    if query:
        tool_row.append(_btn("❌ حذف فیلتر", f"pnl_x_llm_pc_{tok}"))
    else:
        tool_row.append(_btn("🔍 جستجو در مدل‌ها", f"pnl_x_llm_ps_{tok}"))
    if page_items and not is_img_picker:
        tool_row.append(_btn("🧪 تست دسترسی این صفحه", f"pnl_x_llm_pv_{tok}_{cur_page}"))
    if tool_row:
        rows.append(tuple(tool_row))

    all_cnt = len(picker.get("all_models") or [])
    chat_cnt = len(picker.get("models") or [])
    if all_cnt > chat_cnt:
        toggle_lbl = (
            ("🎨 فقط مدل‌های تصویرساز" if is_img_picker else "💬 فقط مدل‌های چت")
            if picker.get("show_all")
            else f"📦 نمایش همه ({to_fa_digits(all_cnt)})"
        )
        rows.append((_btn(toggle_lbl, f"pnl_x_llm_pa_{tok}"),))

    rows.append((_btn("❌ انصراف", "pnl_cancel"), _btn("🤖 لیست پروفایل‌ها", "pnl_x_llm")))
    kb = types.InlineKeyboardMarkup()
    for r in rows:
        kb.row(*r)
    return "\n".join(lines), kb


def _create_llm_picker_session(
    owner_id: int, endpoint: str, api_key: str, discovery: dict, kind: str = "chat",
) -> tuple[str, dict]:
    tok = secrets.token_hex(3)
    picker = {
        "owner_id": int(owner_id),
        "endpoint": endpoint,
        "api_key": api_key,
        "kind": "image" if kind == "image" else "chat",
        "models": list(discovery.get("models") or []),
        "all_models": list(discovery.get("all_models") or []),
        "show_all": False,
        "query": "",
        "verified": {},
        "hide_denied": True,
        "page": 0,
    }
    _llm_model_pickers.set(tok, picker)
    return tok, picker


def _build_profile_saved_view(entry: dict, picker_tok: str = "", picker_page: int = 0):
    kb = types.InlineKeyboardMarkup()
    if entry.get("kind") == "image":
        kb.row(_btn("🎨 فعال برای تصویرسازی (/pic)", f"pnl_x_llm_img_{entry['id']}"))
    kb.row(
        _btn("⚡ پاسخ نهایی (چت)", f"pnl_x_llm_use_{entry['id']}"),
        _btn("🧭 تصمیم‌گیرنده / اقدام", f"pnl_x_llm_dec_{entry['id']}"),
    )
    kb.row(
        _btn("👁 ویژن (تحلیل عکس)", f"pnl_x_llm_vis_{entry['id']}"),
        _btn("🛡 پشتیبان (Failover)", f"pnl_x_llm_fb_{entry['id']}"),
    )
    if entry.get("kind") != "image":
        kb.row(_btn("🎨 فعال برای تصویرسازی (/pic)", f"pnl_x_llm_img_{entry['id']}"))
    kb.row(_btn("🧪 تست اتصال", f"pnl_x_llm_test_{entry['id']}"))
    if picker_tok and _llm_model_pickers.get(picker_tok):
        kb.row(_btn("➕ انتخاب مدل دیگر از همین لیست", f"pnl_x_llm_pg_{picker_tok}_{picker_page}"))
    kb.row(_btn("🤖 لیست مدل‌ها", "pnl_x_llm"))
    kind_lbl = "🎨 تصویرساز" if entry.get("kind") == "image" else "💬 متنی/چت"
    text = (
        "✅ **پروفایل جدید ذخیره شد!**\n\n"
        f"🏷 نام: **{escape_markdown(entry['name'])}**\n"
        f"🧩 نوع: `{kind_lbl}`\n"
        f"🧠 مدل: `{escape_markdown(entry['model'])}`\n"
        f"🌐 اندپوینت: `{escape_markdown(entry['endpoint'])}`\n"
        f"🔑 کلید: `{escape_markdown(llm_prof.mask_api_key(entry['api_key']))}`\n\n"
        "نقش این مدل را از دکمه‌های زیر انتخاب کنید:"
    )
    return text, kb


def _render_llm_add_start(call, me: int, kind: str = "chat"):
    """Step 1 of adding a Chat or Image model: lets the admin pick an ALREADY-SAVED
    endpoint+API key in 1 tap (e.g. reuse Cloudflare Workers AI) OR type a new URL."""
    if len(llm_prof.list_profiles()) >= llm_prof.MAX_LLM_PROFILES:
        return _alert(call, f"حداکثر {llm_prof.MAX_LLM_PROFILES} پروفایل قابل ذخیره است.")
    is_img = kind == "image"
    _panel_input_sessions.set(me, {"state": PANEL_LLM_ADD_ENDPOINT, "kind": kind})

    saved_eps = llm_prof.list_saved_endpoints()
    rows = []
    reuse_note = ""
    if saved_eps:
        reuse_note = (
            "♻️ **استفاده فوری از اندپوینت و کلید ذخیره‌شده:**\n"
            "_روی یکی از اندپوینت‌های زیر بزنید تا بدون واردکردن مجدد آدرس و کلید API، مستقیم مدل انتخاب کنید:_\n\n"
        )
        for ep in saved_eps[:6]:
            cf_tag = "☁️ " if ep["is_cloudflare"] else "🌐 "
            lbl = f"♻️ {cf_tag}{ep['host'][:22]} ({ep['masked_key']})"
            rows.append((_btn(lbl, f"pnl_x_llm_reuse_{ep['sample_pid']}_{kind}"),))

    title_line = (
        "🎨 **افزودن مدل تصویرسازی جدید (Cloudflare / OpenAI)**"
        if is_img
        else "➕ **افزودن اندپوینت و مدل جدید**"
    )
    rows.append((_btn("❌ انصراف", "pnl_cancel"),))
    return _edit(
        call,
        f"{title_line}\n\n"
        f"{reuse_note}"
        "🌐 **یا آدرس Endpoint جدید بفرستید (مرحله ۱ از ۳):**\n"
        "• کلادفلر (Cloudflare Workers AI):\n"
        "  `https://api.cloudflare.com/client/v4/accounts/ACCOUNT_ID/ai/v1`\n"
        "• OpenRouter: `https://openrouter.ai/api/v1`\n"
        "• OpenAI: `https://api.openai.com/v1`",
        _nav_markup(rows, back="pnl_x_llm"),
    )


# =========================
# 8. Shop, Stars & Redeem Codes Manager (Owner-Only)
# =========================
def _render_shop(call):
    stars_on = growth_svc.stars_enabled()
    pay_count, pay_stars = repo.star_payment_stats()
    total_refs = repo.total_referrals_count()
    vip_cnt = len(pc.get_vip_ids())
    codes = repo.list_redeem_codes(limit=15)

    lines = [
        "🎁 **فروشگاه VIP، استارز و کدهای اشتراک**\n",
        f"⭐ پرداخت Telegram Stars (XTR): `{'فعال ✅' if stars_on else 'غیرفعال ⛔'}`",
        f"💰 درآمد استارز: `{pay_stars} ⭐` (`{pay_count}` خرید موفق)",
        f"👑 کاربران VIP فعال: `{vip_cnt}` · 👥 کل دعوت‌ها: `{total_refs}`",
        "\n🎫 **کدهای اشتراک اخیر:**",
    ]
    rows = [
        (_btn("⛔ غیرفعال‌سازی استارز" if stars_on else "✅ فعال‌سازی استارز", "pnl_x_shop_stars"),),
        (
            _btn("➕ کد ۷ روزه", "pnl_x_shop_gen_7"),
            _btn("➕ کد ۳۰ روزه", "pnl_x_shop_gen_30"),
        ),
        (
            _btn("➕ کد ۹۰ روزه", "pnl_x_shop_gen_90"),
            _btn("➕ کد دائمی 👑", "pnl_x_shop_gen_0"),
        ),
        (_btn("🎯 ساخت کد کمپینی (چندبارمصرف)", "pnl_x_shop_custom"),),
    ]
    if not codes:
        lines.append("_هنوز کدی ساخته نشده است._")
    else:
        for code, vdays, max_u, used_u, _cby, note, _cat in codes[:10]:
            dur = growth_svc.format_days_fa(vdays)
            st = "✅" if used_u < max_u else "🔒"
            note_s = f" — {escape_markdown(note)}" if note else ""
            lines.append(f"{st} `{code}` · {dur} · مصرف `{used_u}/{max_u}`{note_s}")
            rows.append((_btn(f"🗑 حذف {code}", f"pnl_x_shop_del_{code}"),))
    _edit(call, "\n".join(lines), _nav_markup(rows, back="pnl_home"))


# =========================
# 10. Admin-Only Custom System Prompts / Personas UI
# =========================
def _render_custom_prompts_home(call):
    me = call.from_user.id
    items = persona_svc.list_custom_prompts()
    personal_id = persona_svc.get_admin_custom_prompt_id(me)
    global_id = persona_svc.get_global_custom_prompt_id()
    personal_cp = persona_svc.get_custom_prompt(personal_id) if personal_id else None
    global_cp = persona_svc.get_custom_prompt(global_id) if global_id else None

    personal_lbl = f"🔒 {escape_markdown(personal_cp['name'])}" if personal_cp else "پیش‌فرض (غیرفعال)"
    global_lbl = f"🌐 {escape_markdown(global_cp['name'])}" if global_cp else "پیش‌فرض (شخصیت‌های /mode)"

    lines = [
        "🎭 **مدیریت پرامپت اصلی و شخصیت سفارشی ربات**\n",
        f"• حالت شخصی شما (فقط ادمین): **{personal_lbl}**",
        f"• حالت سراسری (برای همه کاربران و گروه‌ها): **{global_lbl}**",
        f"• تعداد شخصیت‌های ذخیره‌شده: `{to_fa_digits(len(items))}/{to_fa_digits(persona_svc.MAX_CUSTOM_PROMPTS)}`\n",
        "_می‌توانید پرامپت اصلی جدید بسازید و انتخاب کنید فقط برای خودتان فعال شود یا به صورت سراسری برای همه جایگزین شود._",
    ]
    rows = [
        (_btn("➕ ساخت پرامپت / شخصیت جدید", "pnl_x_cp_add"),),
    ]
    if personal_cp or global_cp:
        rst_row = []
        if personal_cp:
            rst_row.append(_btn("♻️ لغو حالت شخصی من", "pnl_x_cp_rst_me"))
        if global_cp:
            rst_row.append(_btn("♻️ لغو حالت سراسری", "pnl_x_cp_rst_all"))
        rows.append(tuple(rst_row))

    if not items:
        lines.append("\n_هنوز پرامپت سفارشی ساخته نشده است._")
    else:
        lines.append("\n**لیست شخصیت‌های ساخته‌شده:**")
        for cp in items:
            badges = []
            if cp["id"] == personal_id:
                badges.append("🔒 شخصی")
            if cp["id"] == global_id:
                badges.append("🌐 سراسری")
            badge_str = f" ({' · '.join(badges)})" if badges else ""
            lines.append(f"• **{escape_markdown(cp['name'])}**{badge_str}")
            btn_prefix = "🌐 " if cp["id"] == global_id else ("🔒 " if cp["id"] == personal_id else "🎭 ")
            rows.append((_btn(f"{btn_prefix}{cp['name'][:34]}", f"pnl_x_cp_view_{cp['id']}"),))

    _edit(call, "\n".join(lines), _nav_markup(rows, back="pnl_home"))


def _render_custom_prompt_detail(call, cpid: str):
    me = call.from_user.id
    cp = persona_svc.get_custom_prompt(cpid)
    if not cp:
        _alert(call, "این پرامپت پیدا نشد.")
        return _render_custom_prompts_home(call)

    personal_id = persona_svc.get_admin_custom_prompt_id(me)
    global_id = persona_svc.get_global_custom_prompt_id()
    is_me = personal_id == cpid
    is_all = global_id == cpid
    preview = cp["prompt"][:900] + ("…" if len(cp["prompt"]) > 900 else "")

    lines = [
        f"🎭 **{escape_markdown(cp['name'])}**\n",
        f"• فعال برای شما (فقط ادمین): `{'بله 🔒' if is_me else 'خیر'}`",
        f"• فعال سراسری برای همه: `{'بله 🌐' if is_all else 'خیر'}`",
        f"• طول پرامپت: `{to_fa_digits(len(cp['prompt']))}` کاراکتر\n",
        f"**متن پرامپت اصلی:**\n`{escape_markdown(preview)}`",
    ]
    rows = [
        (
            _btn("🔓 لغو حالت شخصی من" if is_me else "🔒 فعال فقط برای خودم", f"pnl_x_cp_me_{cpid}"),
            _btn("⛔ لغو حالت سراسری" if is_all else "🌐 فعال سراسری برای همه", f"pnl_x_cp_all_{cpid}"),
        ),
        (
            _btn("✏️ ویرایش متن پرامپت", f"pnl_x_cp_edit_{cpid}"),
            _btn("🗑 حذف", f"pnl_x_cp_del_{cpid}"),
        ),
    ]
    _edit(call, "\n".join(lines), _nav_markup(rows, back="pnl_x_cp"))


# =========================
# Typed input handlers (called from handlers/panel.py: handle_panel_text_input)
# =========================
def handle_ext_text_input(message, session: dict) -> bool:
    """Process typed inputs for panel_ext sessions. Returns True if handled."""
    state = session.get("state")
    me = message.from_user.id
    raw = (message.text or "").strip()

    if state == PANEL_SHOP_CUSTOM_CODE:
        if not is_owner(me):
            return True
        parts = raw.split()
        if len(parts) < 2:
            _panel_input_sessions.set(me, {"state": PANEL_SHOP_CUSTOM_CODE})
            _safe_reply_to(
                bot, message,
                "❌ فرمت صحیح: `CODE DAYS [MAX_USES]`\nمثال: `NOROOZ2026 7 100` (یا `VIP30 30 1`)",
                parse_mode="Markdown",
            )
            return True
        try:
            custom_code = parts[0]
            days = int(parts[1])
            max_uses = int(parts[2]) if len(parts) >= 3 else 1
            created = growth_svc.generate_redeem_code(
                vip_days=days, max_uses=max_uses, created_by=me, custom_code=custom_code,
            )
            ps.audit(me, "shop_code_create", created, f"days={days} max={max_uses}")
            kb = types.InlineKeyboardMarkup()
            kb.row(_btn("🎁 بازگشت به فروشگاه و کدها", "pnl_x_shop"))
            _safe_reply_to(
                bot, message,
                f"✅ کد اشتراک ساخته شد:\n\n"
                f"🎫 `{created}`\n"
                f"⭐ مدت: **{growth_svc.format_days_fa(days)}** · ظرفیت: `{max_uses}` نفر\n\n"
                f"کاربر می‌تواند با دستور زیر فعالش کند:\n`/redeem {created}`",
                parse_mode="Markdown",
                reply_markup=kb,
            )
        except ValueError as e:
            _safe_reply_to(bot, message, f"❌ {e}\nدوباره از /admin تلاش کنید.")
        return True

    if state == PANEL_DELMSG_LINK:
        lines_in = [ln.strip() for ln in raw.splitlines() if ln.strip()][:10]
        if not lines_in:
            _safe_reply_to(bot, message, "❌ هیچ لینکی دریافت نشد. (/admin)")
            return True
        via_labels = {
            "bot_l": "ربات L",
            "bot_light": "ربات Light",
            "userbot": "یوزربات Pyrogram",
        }
        report_lines = ["🗑 **نتیجه حذف پیام**\n"]
        for ln in lines_in:
            res = pc.delete_message_by_link(ln, bot, bot_light)
            if res["ok"]:
                via = via_labels.get(res["via"], res["via"])
                ps.audit(me, "delete_msg_link", f"{res['chat_ref']}:{res['message_id']}", res["via"])
                report_lines.append(
                    f"✅ `{escape_markdown(str(res['chat_ref']))}` / `{res['message_id']}` — حذف شد ({via})"
                )
            else:
                ref_s = f"`{escape_markdown(str(res['chat_ref']))}` / `{res['message_id']}`" if res["chat_ref"] else f"`{escape_markdown(ln[:50])}`"
                report_lines.append(f"❌ {ref_s}\n   {escape_markdown(res['error'])}")
        kb = types.InlineKeyboardMarkup()
        kb.row(_btn("🗑 حذف پیام دیگر", "pnl_x_delmsg"), _btn("🏠 منوی اصلی", "pnl_home"))
        _safe_reply_to(
            bot, message, "\n".join(report_lines),
            parse_mode="Markdown", reply_markup=kb,
        )
        return True

    if state == PANEL_LLM_ADD_ENDPOINT:
        if not is_owner(me):
            return True
        kind = session.get("kind", "chat")
        try:
            norm_ep = llm_prof.normalize_endpoint(raw)
        except ValueError as e:
            _panel_input_sessions.set(me, {"state": PANEL_LLM_ADD_ENDPOINT, "kind": kind})
            _safe_reply_to(bot, message, f"❌ {e}\nدوباره آدرس Endpoint را بفرستید (یا /cancel):")
            return True
        _panel_input_sessions.set(me, {"state": PANEL_LLM_ADD_KEY, "endpoint": norm_ep, "kind": kind})
        kb = types.InlineKeyboardMarkup()
        kb.row(_btn("❌ انصراف", "pnl_cancel"))
        _safe_reply_to(
            bot,
            message,
            f"✅ اندپوینت ثبت شد: `{escape_markdown(norm_ep)}`\n\n"
            "🔑 **مرحله ۲ از ۳ — API Key**\n"
            "کلید API را بفرستید _(پیام شما برای امنیت بلافاصله حذف می‌شود)_.\n"
            "اگر اندپوینت بدون کلید است (مثل Ollama محلی)، `-` بفرستید:",
            parse_mode="Markdown",
            reply_markup=kb,
        )
        return True

    if state == PANEL_LLM_ADD_KEY:
        if not is_owner(me):
            return True
        endpoint = session.get("endpoint", "")
        kind = session.get("kind", "chat")
        # Delete the admin's raw API key message from Telegram history right away
        try:
            bot.delete_message(message.chat.id, message.message_id)
        except Exception:
            pass
        clean_key = raw
        if clean_key.lower() in ("-", "none", "null", "ندارد"):
            clean_key = ""
        if len(clean_key) > 512 or "\n" in clean_key or "\r" in clean_key:
            _panel_input_sessions.set(me, {"state": PANEL_LLM_ADD_KEY, "endpoint": endpoint, "kind": kind})
            bot.send_message(message.chat.id, "❌ کلید API نامعتبر است. دوباره ارسال کنید (یا /cancel):")
            return True
        discovery = (
            llm_prof.discover_image_models(endpoint, clean_key)
            if kind == "image"
            else llm_prof.discover_accessible_models(endpoint, clean_key)
        )
        picker_tok = ""
        if discovery.get("ok") and discovery.get("models"):
            picker_tok, picker = _create_llm_picker_session(me, endpoint, clean_key, discovery, kind=kind)
            _panel_input_sessions.set(
                me,
                {
                    "state": PANEL_LLM_ADD_MODEL,
                    "endpoint": endpoint,
                    "api_key": clean_key,
                    "kind": kind,
                    "picker_token": picker_tok,
                },
            )
            text, kb = _build_llm_picker_view(picker_tok, picker, page=0)
            try:
                bot.send_message(message.chat.id, text, parse_mode="Markdown", reply_markup=kb)
            except Exception:
                bot.send_message(message.chat.id, text, reply_markup=kb)
            return True

        _panel_input_sessions.set(
            me, {"state": PANEL_LLM_ADD_MODEL, "endpoint": endpoint, "api_key": clean_key, "kind": kind},
        )
        kb = types.InlineKeyboardMarkup()
        if discovery.get("auth_error"):
            kb.row(_btn("🔄 ورود مجدد اندپوینت/کلید", "pnl_x_llm_addimg" if kind == "image" else "pnl_x_llm_add"))
        kb.row(_btn("❌ انصراف", "pnl_cancel"))
        warn_line = ""
        if discovery.get("auth_error"):
            warn_line = f"⚠️ {escape_markdown(discovery.get('error', ''))}\n\n"
        elif discovery.get("error"):
            warn_line = f"ℹ️ دریافت خودکار لیست مدل‌ها ممکن نشد ({escape_markdown(discovery['error'])}).\n\n"
        ex_line = (
            "نام دقیق مدل تصویرساز را بفرستید (مثال: `@cf/black-forest-labs/flux-1-schnell` یا `dall-e-3`)."
            if kind == "image"
            else "نام دقیق مدل را بفرستید (مثال: `gpt-4o` یا `anthropic/claude-3.7-sonnet`)."
        )
        bot.send_message(
            message.chat.id,
            f"🔑 کلید ثبت شد (`{escape_markdown(llm_prof.mask_api_key(clean_key))}`)\n\n"
            f"{warn_line}"
            f"🤖 **مرحله ۳ از ۳ — نام مدل**\n{ex_line}\n"
            "برای نام نمایشی دلخواه می‌توانید بنویسید: `فلاکس | @cf/black-forest-labs/flux-1-schnell`",
            parse_mode="Markdown",
            reply_markup=kb,
        )
        return True

    if state == PANEL_LLM_GDEC_KEY:
        if not is_owner(me):
            return True
        # Delete the message containing the secret API key immediately
        try:
            bot.delete_message(message.chat.id, message.message_id)
        except Exception:
            pass
        try:
            decision_svc.set_api_key(raw)
        except ValueError as e:
            _safe_reply_to(bot, message, f"❌ {e}")
            return True
        cfg = decision_svc.get_config()
        ps.audit(me, "gdec_set_key", cfg["masked_key"], cfg["key_source"])
        kb = types.InlineKeyboardMarkup()
        kb.row(_btn("⚡ تنظیمات Gemini Decision 2", "pnl_x_llm_gdec"))
        kb.row(_btn("🏠 منوی اصلی", "pnl_home"))
        if raw.strip().lower() in ("-", "none", "null", "clear", "حذف"):
            _safe_reply_to(bot, message, "♻️ کلید ذخیره شده در پنل حذف شد. (پیام شما پاک شد)", reply_markup=kb)
        else:
            _safe_reply_to(
                bot, message,
                f"✅ کلید Gemini Decision API ذخیره شد (`{escape_markdown(cfg['masked_key'])}`) و پیام حاوی کلید حذف شد.\n\n"
                "می‌توانید از منوی زیر اتصال را تست کنید.",
                parse_mode="Markdown",
                reply_markup=kb,
            )
        return True

    if state == PANEL_LLM_GDEC_MODEL:
        if not is_owner(me):
            return True
        try:
            new_model = decision_svc.set_model(raw)
        except ValueError as e:
            _safe_reply_to(bot, message, f"❌ {e}")
            return True
        ps.audit(me, "gdec_set_model", new_model, "")
        kb = types.InlineKeyboardMarkup()
        kb.row(_btn("⚡ تنظیمات Gemini Decision 2", "pnl_x_llm_gdec"))
        _safe_reply_to(
            bot, message,
            f"✅ مدل Decisions API روی `{escape_markdown(new_model)}` تنظیم شد.",
            parse_mode="Markdown",
            reply_markup=kb,
        )
        return True

    if state == PANEL_LLM_PICKER_SEARCH:
        if not is_owner(me):
            return True
        tok = session.get("picker_token", "")
        picker = _llm_model_pickers.get(tok)
        if not picker or picker.get("owner_id") != me:
            _safe_reply_to(bot, message, "⏳ زمان این لیست مدل تمام شده است. دوباره از /admin وارد شوید.")
            return True
        picker["query"] = "" if raw in ("*", "-", "همه") else raw[:60]
        picker["page"] = 0
        _panel_input_sessions.set(
            me,
            {
                "state": PANEL_LLM_ADD_MODEL,
                "endpoint": picker["endpoint"],
                "api_key": picker["api_key"],
                "kind": picker.get("kind", "chat"),
                "picker_token": tok,
            },
        )
        text, kb = _build_llm_picker_view(tok, picker, page=0)
        try:
            bot.send_message(message.chat.id, text, parse_mode="Markdown", reply_markup=kb)
        except Exception:
            bot.send_message(message.chat.id, text, reply_markup=kb)
        return True

    if state == PANEL_LLM_ADD_MODEL:
        if not is_owner(me):
            return True
        endpoint = session.get("endpoint", "")
        api_key = session.get("api_key", "")
        kind = session.get("kind", "chat")
        picker_tok = session.get("picker_token", "")
        try:
            entry = llm_prof.add_profile(endpoint, api_key, raw, kind=kind)
        except ValueError as e:
            _panel_input_sessions.set(
                me,
                {
                    "state": PANEL_LLM_ADD_MODEL,
                    "endpoint": endpoint,
                    "api_key": api_key,
                    "kind": kind,
                    "picker_token": picker_tok,
                },
            )
            _safe_reply_to(bot, message, f"❌ {e}\nدوباره نام مدل را بفرستید (یا /cancel):")
            return True
        ps.audit(
            me, "llm_profile_add", entry["id"],
            f"{entry['model']}@{llm_prof.endpoint_host(entry['endpoint'])}",
        )
        text, kb = _build_profile_saved_view(entry, picker_tok=picker_tok)
        _safe_reply_to(bot, message, text, parse_mode="Markdown", reply_markup=kb)
        return True

    if state == PANEL_DIGEST_CUSTOM_ADD_TOPIC:
        cid = int(session.get("cid", 0))
        if not repo.is_known_digest_group(cid):
            _safe_reply_to(bot, message, "❌ گروه نامعتبر یا در دسترس نیست. (/admin)")
            return True
        try:
            saved, entry = digest_svc.add_group_custom_topic(cid, raw)
            ps.audit(me, "digest_custom_add_topic", str(cid), entry["title"])
            kb = types.InlineKeyboardMarkup()
            kb.row(_btn("⚙️ بازگشت به تنظیمات دایجست گروه", f"pnl_x_dgc_{cid}"))
            _safe_reply_to(
                bot,
                message,
                f"✅ موضوع **{escape_markdown(entry['title'])}** اضافه شد "
                f"({len(saved['topics'])}/{digest_svc.CUSTOM_DIGEST_MAX_TOPICS}).",
                parse_mode="Markdown",
                reply_markup=kb,
            )
        except ValueError as e:
            _safe_reply_to(bot, message, f"❌ {e}\nدوباره از /admin تلاش کنید.")
        return True

    if state == PANEL_FSUB_ADD:
        try:
            info = pc.verify_channel_for_fsub(bot, raw)
            pc.add_fsub_channel(info["chat_id"], info["title"], info["url"])
            ps.audit(me, "fsub_add", info["chat_id"], info["title"])
            _safe_reply_to(
                bot, message,
                f"✅ کانال **{escape_markdown(info['title'])}** (`{info['chat_id']}`) با موفقیت به عضویت اجباری اضافه شد.\n"
                "برای بازگشت به پنل /admin را بزنید.",
                parse_mode="Markdown",
            )
        except ValueError as e:
            _safe_reply_to(bot, message, f"❌ {e}\nدوباره از /admin تلاش کنید.")
        return True

    if state == PANEL_FSUB_TEXT:
        pc.set_fsub_custom_text(raw)
        ps.audit(me, "fsub_text", "", "updated" if raw else "reset")
        _safe_reply_to(bot, message, "✅ متن پیام عضویت اجباری ذخیره شد. (/admin)")
        return True

    if state == PANEL_QUOTA_GLOBAL:
        cat = session.get("cat")
        try:
            val = int(raw)
            if not (0 <= val <= 10000):
                raise ValueError
            pc.set_global_daily_limit(cat, val)
            ps.audit(me, "quota_global", cat, str(val))
            _safe_reply_to(
                bot, message,
                f"✅ سهمیه روزانه سراسری `{cat}` روی `{'نامحدود' if val == 0 else val}` تنظیم شد. (/admin)",
                parse_mode="Markdown",
            )
        except ValueError:
            _safe_reply_to(bot, message, "❌ لطفاً یک عدد بین ۰ تا ۱۰۰۰۰ وارد کنید. (/admin)")
        return True

    if state == PANEL_QUOTA_USER:
        uid = int(session.get("uid", 0))
        cat = session.get("cat")
        try:
            val = int(raw)
            if val < -1 or val > 10000:
                raise ValueError
            pc.set_user_daily_override(uid, cat, val)
            ps.audit(me, "quota_user", f"{uid}:{cat}", str(val))
            lbl = "پیش‌فرض سراسری" if val == 0 else ("نامحدود" if val == -1 else str(val))
            _safe_reply_to(
                bot, message,
                f"✅ سهمیه `{cat}` برای کاربر `{uid}` روی `{lbl}` تنظیم شد. (/admin)",
                parse_mode="Markdown",
            )
        except ValueError:
            _safe_reply_to(bot, message, "❌ عدد نامعتبر (۰=سراسری، -۱=نامحدود، یا ۱ تا ۱۰۰۰۰). (/admin)")
        return True

    if state == PANEL_CUSTOM_PROMPT_NAME:
        if not is_admin(me):
            return True
        if len(raw) < 2 or len(raw) > 60:
            _panel_input_sessions.set(me, {"state": PANEL_CUSTOM_PROMPT_NAME})
            _safe_reply_to(bot, message, "❌ نام شخصیت باید بین ۲ تا ۶۰ کاراکتر باشد. دوباره بفرستید (یا /cancel):")
            return True
        _panel_input_sessions.set(me, {"state": PANEL_CUSTOM_PROMPT_BODY, "name": raw})
        kb = types.InlineKeyboardMarkup()
        kb.row(_btn("❌ انصراف", "pnl_cancel"))
        _safe_reply_to(
            bot,
            message,
            f"✅ نام شخصیت ثبت شد: **{escape_markdown(raw)}**\n\n"
            "📝 **مرحله ۲ از ۲ — متن پرامپت اصلی (System Prompt)**\n"
            "دستورالعمل کامل شخصیت، لحن، قوانین و رفتار ربات را بفرستید (۱۰ تا ۶۰۰۰ کاراکتر):",
            parse_mode="Markdown",
            reply_markup=kb,
        )
        return True

    if state == PANEL_CUSTOM_PROMPT_BODY:
        if not is_admin(me):
            return True
        name = session.get("name", "")
        try:
            cp = persona_svc.add_custom_prompt(name, raw, created_by=me)
        except ValueError as e:
            _panel_input_sessions.set(me, {"state": PANEL_CUSTOM_PROMPT_BODY, "name": name})
            _safe_reply_to(bot, message, f"❌ {e}\nدوباره متن پرامپت را بفرستید (یا /cancel):")
            return True
        ps.audit(me, "custom_prompt_add", cp["id"], cp["name"])
        kb = types.InlineKeyboardMarkup()
        kb.row(
            _btn("🔒 فعال فقط برای خودم", f"pnl_x_cp_me_{cp['id']}"),
            _btn("🌐 فعال سراسری برای همه", f"pnl_x_cp_all_{cp['id']}"),
        )
        kb.row(_btn("🎭 مدیریت پرامپت‌های سفارشی", "pnl_x_cp"))
        _safe_reply_to(
            bot,
            message,
            f"✅ شخصیت سفارشی **{escape_markdown(cp['name'])}** ساخته شد!\n\n"
            "انتخاب کنید فقط برای **خودتان** فعال شود یا به صورت **سراسری برای همه کاربران و گروه‌ها**:",
            parse_mode="Markdown",
            reply_markup=kb,
        )
        return True

    if state == PANEL_CUSTOM_PROMPT_EDIT:
        if not is_admin(me):
            return True
        cpid = session.get("cpid", "")
        try:
            cp = persona_svc.update_custom_prompt(cpid, raw)
        except ValueError as e:
            _panel_input_sessions.set(me, {"state": PANEL_CUSTOM_PROMPT_EDIT, "cpid": cpid})
            _safe_reply_to(bot, message, f"❌ {e}\nدوباره متن پرامپت را بفرستید (یا /cancel):")
            return True
        ps.audit(me, "custom_prompt_edit", cp["id"], cp["name"])
        kb = types.InlineKeyboardMarkup()
        kb.row(_btn("🎭 مشاهده جزئیات شخصیت", f"pnl_x_cp_view_{cp['id']}"))
        _safe_reply_to(
            bot,
            message,
            f"✅ متن پرامپت **{escape_markdown(cp['name'])}** با موفقیت به‌روزرسانی شد.",
            parse_mode="Markdown",
            reply_markup=kb,
        )
        return True

    return False


# =========================
# Registered Callback Handlers (2 total: pnl_x_* + fsub_check)
# =========================
def register_panel_ext_handlers(panel_guard, show_user_fn):
    """Register the unified `pnl_x_*` admin router + end-user `fsub_check`."""

    @bot.callback_query_handler(func=lambda c: c.data and c.data.startswith("pnl_x_"))
    @panel_guard(owner_only=False)
    def handle_panel_ext(call):
        data = call.data[len("pnl_x_"):]
        me = call.from_user.id

        # ---- Admin Custom System Prompts (Personal or Global) ----
        if data == "cp":
            return _render_custom_prompts_home(call)

        if data == "cp_add":
            if len(persona_svc.list_custom_prompts()) >= persona_svc.MAX_CUSTOM_PROMPTS:
                return _alert(call, f"حداکثر {persona_svc.MAX_CUSTOM_PROMPTS} پرامپت سفارشی قابل ذخیره است.")
            _panel_input_sessions.set(me, {"state": PANEL_CUSTOM_PROMPT_NAME})
            return _edit(
                call,
                "➕ **ساخت شخصیت / پرامپت اصلی جدید (مرحله ۱ از ۲)**\n\n"
                "یک نام کوتاه برای این شخصیت بفرستید (مثلاً `کارآگاه طنزپرداز` یا `مشاور ارشد کد` — ۲ تا ۶۰ کاراکتر):",
                _nav_markup([(_btn("❌ انصراف", "pnl_cancel"),)], back="pnl_x_cp"),
            )

        if data == "cp_rst_me":
            persona_svc.set_admin_custom_prompt(me, None)
            ps.audit(me, "custom_prompt_personal", "", "off")
            return _render_custom_prompts_home(call)

        if data == "cp_rst_all":
            persona_svc.set_global_custom_prompt(None)
            ps.audit(me, "custom_prompt_global", "", "off")
            return _render_custom_prompts_home(call)

        if data.startswith("cp_view_"):
            return _render_custom_prompt_detail(call, data[len("cp_view_"):])

        if data.startswith("cp_me_"):
            cpid = data[len("cp_me_"):]
            cur = persona_svc.get_admin_custom_prompt_id(me)
            try:
                if cur == cpid:
                    persona_svc.set_admin_custom_prompt(me, None)
                    ps.audit(me, "custom_prompt_personal", cpid, "off")
                else:
                    cp = persona_svc.set_admin_custom_prompt(me, cpid)
                    ps.audit(me, "custom_prompt_personal", cpid, cp["name"])
            except ValueError as e:
                return _alert(call, str(e))
            return _render_custom_prompt_detail(call, cpid)

        if data.startswith("cp_all_"):
            cpid = data[len("cp_all_"):]
            cur = persona_svc.get_global_custom_prompt_id()
            try:
                if cur == cpid:
                    persona_svc.set_global_custom_prompt(None)
                    ps.audit(me, "custom_prompt_global", cpid, "off")
                else:
                    cp = persona_svc.set_global_custom_prompt(cpid)
                    ps.audit(me, "custom_prompt_global", cpid, cp["name"])
            except ValueError as e:
                return _alert(call, str(e))
            return _render_custom_prompt_detail(call, cpid)

        if data.startswith("cp_edit_"):
            cpid = data[len("cp_edit_"):]
            cp = persona_svc.get_custom_prompt(cpid)
            if not cp:
                return _alert(call, "این پرامپت پیدا نشد.")
            _panel_input_sessions.set(me, {"state": PANEL_CUSTOM_PROMPT_EDIT, "cpid": cpid})
            return _edit(
                call,
                f"✏️ **ویرایش متن پرامپت «{escape_markdown(cp['name'])}»**\n\n"
                "متن جدید پرامپت اصلی (System Prompt) را بفرستید (۱۰ تا ۶۰۰۰ کاراکتر):",
                _nav_markup([(_btn("❌ انصراف", "pnl_cancel"),)], back=f"pnl_x_cp_view_{cpid}"),
            )

        if data.startswith("cp_del_"):
            cpid = data[len("cp_del_"):]
            removed = persona_svc.delete_custom_prompt(cpid)
            if removed:
                ps.audit(me, "custom_prompt_del", cpid, removed["name"])
            return _render_custom_prompts_home(call)

        # ---- Force-Join ----
        if data == "fsub":
            return _render_fsub(call)
        if data == "fsub_toggle":
            nxt = not pc.fsub_enabled()
            if nxt and not pc.get_fsub_channels():
                return _alert(call, "ابتدا حداقل یک کانال اضافه کنید.")
            pc.set_fsub_enabled(nxt)
            ps.audit(me, "fsub_toggle", "", "on" if nxt else "off")
            return _render_fsub(call)
        if data == "fsub_scope":
            nxt = "all" if pc.fsub_scope() == "private" else "private"
            pc.set_fsub_scope(nxt)
            ps.audit(me, "fsub_scope", "", nxt)
            return _render_fsub(call)
        if data == "fsub_add":
            _panel_input_sessions.set(me, {"state": PANEL_FSUB_ADD})
            return _edit(
                call,
                "➕ **افزودن کانال عضویت اجباری**\n\n"
                "یوزرنیم یا آیدی عددی کانال را بفرستید (ربات باید در کانال **ادمین** باشد):\n"
                "• کانال عمومی: `@MyChannel`\n"
                "• کانال خصوصی: `-1001234567890 | https://t.me/+InviteLink`",
                _nav_markup([(_btn("❌ انصراف", "pnl_cancel"),)], back="pnl_x_fsub"),
            )
        if data == "fsub_text":
            _panel_input_sessions.set(me, {"state": PANEL_FSUB_TEXT})
            return _edit(
                call,
                "✏️ **متن سفارشی عضویت اجباری**\n\n"
                "متنی که به کاربران غیرعضو نمایش داده می‌شود را بفرستید (حداکثر ۵۰۰ کاراکتر):",
                _nav_markup([(_btn("❌ انصراف", "pnl_cancel"),)], back="pnl_x_fsub"),
            )
        if data == "fsub_text_reset":
            pc.set_fsub_custom_text("")
            ps.audit(me, "fsub_text", "", "reset")
            return _render_fsub(call)
        if data == "fsub_clear":
            pc.clear_fsub_cache()
            _alert(call, "✅ کش عضویت همه کاربران پاک شد.")
            return _render_fsub(call)
        if data.startswith("fsub_del_"):
            try:
                idx = int(data.split("_")[-1])
            except ValueError:
                return _alert(call, "نامعتبر")
            removed = pc.remove_fsub_channel(idx)
            if removed:
                ps.audit(me, "fsub_del", removed["chat_id"], removed["title"])
                if not pc.get_fsub_channels() and pc.fsub_enabled():
                    pc.set_fsub_enabled(False)
            return _render_fsub(call)

        # ---- Global Daily Quota ----
        if data == "quota":
            return _render_quota(call)
        if data.startswith("qcat_"):
            return _render_quota_cat(call, data[5:])
        if data.startswith("qset_"):
            parts = data.split("_")
            if len(parts) == 3:
                cat, val_s = parts[1], parts[2]
                try:
                    val = pc.set_global_daily_limit(cat, int(val_s))
                    ps.audit(me, "quota_global", cat, str(val))
                except ValueError:
                    return _alert(call, "مقدار نامعتبر")
                return _render_quota_cat(call, cat)
        if data.startswith("qcustom_"):
            cat = data[8:]
            if cat not in pc.DAILY_CATEGORIES:
                return _alert(call, "دسته نامعتبر")
            _panel_input_sessions.set(me, {"state": PANEL_QUOTA_GLOBAL, "cat": cat})
            return _edit(
                call,
                f"⌨️ عدد سهمیه روزانه سراسری برای **{pc.DAILY_LABELS[cat]}** را بفرستید (`0` = نامحدود، تا `10000`):",
                _nav_markup([(_btn("❌ انصراف", "pnl_cancel"),)], back=f"pnl_x_qcat_{cat}"),
            )

        # ---- Per-User VIP / Mute / Quota / Feature Block ----
        if data.startswith("uvip_"):
            uid = int(data.split("_")[1])
            if is_admin(uid):
                return _alert(call, "ادمین‌ها خودکار معاف هستند.")
            nxt = not pc.is_vip(uid)
            pc.set_vip(uid, nxt)
            ps.audit(me, "user_vip", str(uid), "on" if nxt else "off")
            return show_user_fn(call, uid)

        if data.startswith("umute_"):
            uid = int(data.split("_")[1])
            return _render_user_mute(call, uid)
        if data.startswith("umuteset_"):
            _, uid_s, sec_s = data.split("_", 2)
            uid, sec = int(uid_s), int(sec_s)
            if is_admin(uid):
                return _alert(call, "ادمین‌ها را نمی‌توان سکوت کرد.")
            if sec <= 0:
                pc.unmute_user(uid)
                ps.audit(me, "user_unmute", str(uid), "ok")
            else:
                pc.mute_user(uid, sec)
                ps.audit(me, "user_mute", str(uid), f"{sec}s")
            return _render_user_mute(call, uid)

        if data.startswith("uquota_"):
            return _render_user_quota(call, int(data.split("_")[1]))
        if data.startswith("uqreset_"):
            uid = int(data.split("_")[1])
            repo.reset_user_daily_usage(uid, pc.today_iran_str())
            ps.audit(me, "quota_user_reset", str(uid), "ok")
            return _render_user_quota(call, uid)
        if data.startswith("uqcat_"):
            _, uid_s, cat = data.split("_", 2)
            return _render_user_quota_cat(call, int(uid_s), cat)
        if data.startswith("uqset_"):
            _, uid_s, cat, val_s = data.split("_", 3)
            uid, val = int(uid_s), int(val_s)
            pc.set_user_daily_override(uid, cat, val)
            ps.audit(me, "quota_user", f"{uid}:{cat}", str(val))
            return _render_user_quota_cat(call, uid, cat)
        if data.startswith("uqcustom_"):
            _, uid_s, cat = data.split("_", 2)
            uid = int(uid_s)
            _panel_input_sessions.set(me, {"state": PANEL_QUOTA_USER, "uid": uid, "cat": cat})
            return _edit(
                call,
                f"⌨️ سهمیه روزانه **{pc.DAILY_LABELS.get(cat, cat)}** برای کاربر `{uid}` را بفرستید:\n"
                "• `0` = پیش‌فرض سراسری\n• `-1` = نامحدود\n• `1..10000` = سقف اختصاصی",
                _nav_markup([(_btn("❌ انصراف", "pnl_cancel"),)], back=f"pnl_x_uqcat_{uid}_{cat}"),
            )

        if data.startswith("ublock_"):
            return _render_user_blocks(call, int(data.split("_")[1]))
        if data.startswith("ubflip_"):
            _, uid_s, feat = data.split("_", 2)
            uid = int(uid_s)
            if is_admin(uid):
                return _alert(call, "ادمین‌ها قابل محدودسازی نیستند.")
            nxt = not pc.is_user_feature_blocked(uid, feat)
            pc.set_user_feature_block(uid, feat, nxt)
            ps.audit(me, "user_feature_block", f"{uid}:{feat}", "blocked" if nxt else "unblocked")
            return _render_user_blocks(call, uid)

        # ---- Games Arena Dashboard ----
        if data == "arena":
            return _render_arena(call)
        if data == "arena_toggle":
            nxt = not ps.feature_enabled("miniapp")
            ps.set_feature("miniapp", nxt)
            ps.audit(me, "feature_toggle", "miniapp", "on" if nxt else "off")
            return _render_arena(call)

        # ---- Security Center ----
        if data == "sec":
            return _render_security(call)
        if data == "sec_viponly":
            if not is_owner(me):
                return _alert(call, "فقط مالک ربات می‌تواند قفل VIP-Only را تغییر دهد.")
            nxt = not pc.vip_only_active()
            pc.set_vip_only(nxt)
            ps.audit(me, "sec_vip_only", "", "on" if nxt else "off")
            return _render_security(call)
        if data.startswith("sec_spam_"):
            parts = data.split("_")
            if len(parts) == 4:
                mx, sec = int(parts[2]), int(parts[3])
                ps.set_setting("sec.spam_max", str(mx))
                ps.set_setting("sec.spam_mute_sec", str(sec))
                pc.sync_spam_settings()
                ps.audit(me, "sec_spam", f"max={mx}", f"mute={sec}s")
                return _render_security(call)
        if data == "sec_vips":
            items = [(u, "⭐ VIP") for u in sorted(pc.get_vip_ids())]
            return _render_uid_list(call, "⭐ کاربران ویژه (VIP)", items, "هنوز کاربر VIP ثبت نشده است.")
        if data == "sec_mutes":
            now = time.time()
            items = [
                (u, f"🔇 {pc.format_duration_fa(int(until - now))}")
                for u, until in sorted(pc.get_active_mutes().items(), key=lambda kv: kv[1])
            ]
            return _render_uid_list(call, "🔇 کاربران در سکوت موقت", items, "کاربری در حالت سکوت موقت نیست.")

        # ---- Per-Group Custom Daily Digest ----
        if data.startswith("dgc_"):
            cid = _parse_cid(data[4:])
            if cid is None:
                return _alert(call, "نامعتبر")
            return _render_group_custom_digest(call, cid)

        if data.startswith("dgctog_"):
            cid = _parse_cid(data[7:])
            if cid is None or not repo.is_known_digest_group(cid):
                return _alert(call, "❌ گروه در دسترس نیست.")
            cfg = digest_svc.get_or_init_group_custom_digest(cid)
            nxt = not bool(cfg.get("enabled"))
            if nxt and not cfg.get("topics"):
                return _alert(call, "ابتدا حداقل یک موضوع اضافه کنید.")
            cfg["enabled"] = nxt
            digest_svc.save_group_custom_digest(cid, cfg)
            ps.audit(me, "digest_custom_toggle", str(cid), "on" if nxt else "off")
            return _render_group_custom_digest(call, cid)

        if data.startswith("dgcadd_"):
            cid = _parse_cid(data[7:])
            if cid is None or not repo.is_known_digest_group(cid):
                return _alert(call, "❌ گروه در دسترس نیست.")
            cfg = digest_svc.get_or_init_group_custom_digest(cid)
            if len(cfg.get("topics") or []) >= digest_svc.CUSTOM_DIGEST_MAX_TOPICS:
                return _alert(call, f"حداکثر {digest_svc.CUSTOM_DIGEST_MAX_TOPICS} موضوع مجاز است.")
            _panel_input_sessions.set(me, {"state": PANEL_DIGEST_CUSTOM_ADD_TOPIC, "cid": cid})
            return _edit(
                call,
                "➕ **افزودن موضوع جدید به دایجست گروه**\n\n"
                "موضوع مورد نظر را ارسال کنید (حداکثر ۶۰ کاراکتر):\n"
                "• مثال ساده: `فوتبال اروپا`\n"
                "• با عبارت جستجوی اختصاصی: `کریپتو | Bitcoin Ethereum crypto market`",
                _nav_markup([(_btn("❌ انصراف", "pnl_cancel"),)], back=f"pnl_x_dgc_{cid}"),
            )

        if data.startswith("dgcdel_"):
            parts = data.split("_")
            if len(parts) != 3:
                return _alert(call, "نامعتبر")
            cid = _parse_cid(parts[1])
            if cid is None or not parts[2].isdigit() or not repo.is_known_digest_group(cid):
                return _alert(call, "❌ گروه در دسترس نیست.")
            _saved, removed = digest_svc.remove_group_custom_topic(cid, int(parts[2]))
            if removed:
                ps.audit(me, "digest_custom_del_topic", str(cid), removed["title"])
            return _render_group_custom_digest(call, cid)

        if data.startswith("dgcreset_"):
            cid = _parse_cid(data[9:])
            if cid is None or not repo.is_known_digest_group(cid):
                return _alert(call, "❌ گروه در دسترس نیست.")
            digest_svc.reset_group_custom_topics(cid)
            ps.audit(me, "digest_custom_reset", str(cid), "defaults")
            return _render_group_custom_digest(call, cid)

        if data.startswith("dgcsrc_"):
            parts = data.split("_")
            if len(parts) != 3:
                return _alert(call, "نامعتبر")
            cid, lang = _parse_cid(parts[1]), parts[2]
            if (cid is None or lang not in digest_svc.CUSTOM_DIGEST_SOURCE_LANGS
                    or not repo.is_known_digest_group(cid)):
                return _alert(call, "نامعتبر")
            existed = digest_svc.get_group_custom_digest(cid) is not None
            cfg = digest_svc.get_or_init_group_custom_digest(cid)
            cfg["source_lang"] = lang
            if not existed and cfg.get("topics"):
                cfg["enabled"] = True
            digest_svc.save_group_custom_digest(cid, cfg)
            ps.audit(me, "digest_custom_src", str(cid), lang)
            return _render_group_custom_digest(call, cid)

        if data.startswith("dgcout_"):
            parts = data.split("_")
            if len(parts) != 3:
                return _alert(call, "نامعتبر")
            cid, lang = _parse_cid(parts[1]), parts[2]
            if (cid is None or lang not in digest_svc.CUSTOM_DIGEST_OUTPUT_LANGS
                    or not repo.is_known_digest_group(cid)):
                return _alert(call, "نامعتبر")
            existed = digest_svc.get_group_custom_digest(cid) is not None
            cfg = digest_svc.get_or_init_group_custom_digest(cid)
            cfg["output_lang"] = lang
            if not existed and cfg.get("topics"):
                cfg["enabled"] = True
            digest_svc.save_group_custom_digest(cid, cfg)
            ps.audit(me, "digest_custom_out", str(cid), lang)
            return _render_group_custom_digest(call, cid)

        if data.startswith("dgcprev_"):
            cid = _parse_cid(data[8:])
            if cid is None or not repo.is_known_digest_group(cid):
                return _alert(call, "❌ گروه در دسترس نیست.")
            try:
                bot.answer_callback_query(call.id, "👁 در حال ساخت پیش‌نمایش")
            except Exception:
                pass
            admin_chat_id = call.message.chat.id

            def _run_preview():
                res = digest_svc.preview_custom_group_digest(me, cid)
                if not res.get("ok"):
                    reasons = {
                        "rate_limit": "سقف پیش‌نمایش ساعتی پر شده است.",
                        "budget": "بودجه جستجوی امروز کافی نیست (ذخیره رزرو).",
                        "no_topics": "ابتدا حداقل یک موضوع اضافه کنید.",
                        "no_results": "نتیجه‌ای از جستجو یافت نشد.",
                    }
                    bot.send_message(
                        admin_chat_id,
                        f"❌ پیش‌نمایش انجام نشد: {reasons.get(res.get('reason'), 'خطای نامشخص')}",
                    )
                    return
                for chunk in digest_svc._split_digest_text(
                    f"👁 {res['heading']}", res["text"]
                ):
                    try:
                        bot.send_message(admin_chat_id, chunk, parse_mode="Markdown")
                    except Exception:
                        bot.send_message(admin_chat_id, chunk)

            threading.Thread(target=_run_preview, daemon=True, name="panel-dgc-preview").start()
            return

        if data.startswith("dgcsend_"):
            cid = _parse_cid(data[8:])
            if cid is None or not repo.is_known_digest_group(cid):
                return _alert(call, "❌ گروه در دسترس نیست.")
            try:
                bot.answer_callback_query(call.id, "📤 ارسال دایجست شروع شد...")
            except Exception:
                pass
            admin_chat_id = call.message.chat.id
            force_send = is_owner(me)

            def _run_send():
                res = digest_svc.deliver_to_group(cid, force=force_send)
                status = res.get("status", "failed")
                ps.audit(me, "digest_custom_send", str(cid), status)
                status_fa = {
                    "sent": "✅ دایجست با موفقیت به گروه ارسال شد.",
                    "already_sent": "ℹ️ امروز قبلاً دایجست به این گروه ارسال شده (ارسال مجدد فقط برای مالک).",
                    "skipped_off": "⛔ دایجست این گروه در حالت خاموش (Off) است.",
                    "skipped_no_results": "⚠️ نتیجه‌ای از جستجو یافت نشد و پیامی ارسال نشد.",
                    "busy": "⏳ یک ارسال دایجست دیگر در حال اجراست. لحظه‌ای صبر کنید.",
                    "unreachable": "⚠️ ربات به این گروه دسترسی ندارد.",
                    "failed": f"❌ ارسال ناموفق بود: {res.get('error', '')}",
                }
                bot.send_message(admin_chat_id, status_fa.get(status, f"وضعیت ارسال: {status}"))

            threading.Thread(target=_run_send, daemon=True, name="panel-dgc-send").start()
            return

        # ---- Delete Message by Link ----
        if data == "delmsg":
            _panel_input_sessions.set(me, {"state": PANEL_DELMSG_LINK})
            ub_on = bool(media_svc.userbot_available())
            ub_line = (
                "🟢 یوزربات Pyrogram: `فعال` _(پشتیبانی از گروه‌هایی که ربات عضو نیست)_"
                if ub_on else
                "⚪ یوزربات Pyrogram: `غیرفعال` _(تلاش با ربات L و Light؛ برای گروه‌های غیرعضو، فعال‌سازی یوزربات لازم است)_"
            )
            return _edit(
                call,
                "🗑 **حذف پیام با لینک**\n\n"
                "لینک پیام (یا حداکثر ۱۰ لینک، هر خط یک لینک) را ارسال کنید:\n"
                "• گروه خصوصی: `https://t.me/c/1234567890/456`\n"
                "• گروه/کانال عمومی: `https://t.me/GroupUsername/456`\n"
                "• یا مستقیم: `-1001234567890 456`\n\n"
                f"{ub_line}",
                _nav_markup([(_btn("❌ انصراف", "pnl_cancel"),)], back="pnl_home"),
            )

        # ---- LLM Model & Endpoint Manager (Owner-Only) ----
        if data == "llm" or data.startswith("llm_"):
            if not is_owner(me):
                return _alert(call, "فقط مالک ربات می‌تواند مدل و اندپوینت AI را مدیریت کند.")

        if data == "llm":
            return _render_llm_home(call)

        if data == "llm_usage":
            return _render_llm_usage(call)

        if data == "llm_gdec":
            return _render_llm_gdec(call)

        if data == "llm_gdec_toggle":
            cfg = decision_svc.get_config()
            new_state = not cfg["enabled"]
            decision_svc.set_enabled(new_state)
            ps.audit(me, "gdec_toggle", "on" if new_state else "off", "")
            return _render_llm_gdec(call)

        if data == "llm_gdec_reset":
            decision_svc.clear_panel_overrides()
            ps.audit(me, "gdec_reset", "", "reverted to .env")
            return _render_llm_gdec(call, extra_note="♻️ تنظیمات پنل پاک شد و به `.env` برگشت.")

        if data == "llm_gdec_test":
            res = decision_svc.probe_connection(timeout=10)
            if res["ok"]:
                note = (
                    f"✅ **اتصال موفق!**\n"
                    f"• مدل: `{escape_markdown(res['model'])}` · تأخیر: `{res['latency_ms']}ms` · "
                    f"احتمال تست آب‌وهوا: `{res['prob']:.2f}`"
                )
            else:
                note = f"❌ **تست ناموفق** ({res['latency_ms']}ms):\n`{escape_markdown(res['error'][:160])}`"
            return _render_llm_gdec(call, extra_note=note)

        if data == "llm_gdec_key":
            _panel_input_sessions.set(me, {"state": PANEL_LLM_GDEC_KEY})
            return _edit(
                call,
                "🔑 **تنظیم کلید Gemini Decision API (Google AI Studio)**\n\n"
                "کلید API خود را ارسال کنید. _پیام شما بلافاصله پس از ذخیره برای امنیت پاک می‌شود._\n"
                "برای حذف کلید پنل و برگشت به `.env`، عبارت `-` را بفرستید.",
                _nav_markup([(_btn("❌ انصراف", "pnl_cancel"),)], back="pnl_x_llm_gdec"),
            )

        if data == "llm_gdec_model":
            cfg = decision_svc.get_config()
            _panel_input_sessions.set(me, {"state": PANEL_LLM_GDEC_MODEL})
            return _edit(
                call,
                "🤖 **تغییر مدل Decisions API**\n\n"
                f"مدل فعلی: `{escape_markdown(cfg['model'])}`\n\n"
                "نام مدل جدید را بفرستید (مثلاً `gemini-decision-2` یا `gemini-decision-1`، "
                "یا `default` برای بازگشت به پیش‌فرض `.env`):",
                _nav_markup([(_btn("❌ انصراف", "pnl_cancel"),)], back="pnl_x_llm_gdec"),
            )

        if data == "llm_rst_fb":
            llm_prof.set_fallback_profile(None)
            ps.audit(me, "llm_reset_fallback", "", "cleared")
            return _render_llm_home(call)

        if data.startswith("llm_fb_"):
            pid = data[len("llm_fb_"):]
            try:
                p = llm_prof.set_fallback_profile(pid)
            except ValueError as e:
                return _alert(call, str(e))
            ps.audit(me, "llm_set_fallback", pid, f"{p['model']}@{llm_prof.endpoint_host(p['endpoint'])}")
            return _render_llm_detail(call, pid)

        if data == "llm_add":
            return _render_llm_add_start(call, me, kind="chat")

        if data == "llm_addimg":
            return _render_llm_add_start(call, me, kind="image")

        if data.startswith("llm_reuse_"):
            rest = data[len("llm_reuse_"):]
            parts = rest.rsplit("_", 1)
            if len(parts) != 2 or parts[1] not in ("chat", "image"):
                return _alert(call, "نامعتبر")
            src_pid, kind = parts[0], parts[1]
            p = llm_prof.get_profile(src_pid)
            if not p:
                return _alert(call, "پروفایل مبدا پیدا نشد.")
            if len(llm_prof.list_profiles()) >= llm_prof.MAX_LLM_PROFILES:
                return _alert(call, f"حداکثر {llm_prof.MAX_LLM_PROFILES} پروفایل قابل ذخیره است.")
            discovery = (
                llm_prof.discover_image_models(p["endpoint"], p["api_key"])
                if kind == "image"
                else llm_prof.discover_accessible_models(p["endpoint"], p["api_key"])
            )
            if discovery.get("ok") and discovery.get("models"):
                tok, picker = _create_llm_picker_session(me, p["endpoint"], p["api_key"], discovery, kind=kind)
                _panel_input_sessions.set(
                    me,
                    {
                        "state": PANEL_LLM_ADD_MODEL,
                        "endpoint": p["endpoint"],
                        "api_key": p["api_key"],
                        "kind": kind,
                        "picker_token": tok,
                    },
                )
                text, kb = _build_llm_picker_view(tok, picker, page=0)
                return _edit(call, text, kb)
            _panel_input_sessions.set(
                me,
                {"state": PANEL_LLM_ADD_MODEL, "endpoint": p["endpoint"], "api_key": p["api_key"], "kind": kind},
            )
            hdr = "🎨 **افزودن مدل تصویرساز روی اندپوینت موجود**" if kind == "image" else "➕ **افزودن مدل جدید روی اندپوینت موجود**"
            return _edit(
                call,
                f"{hdr}\n\n"
                f"🌐 اندپوینت: `{escape_markdown(p['endpoint'])}`\n"
                f"🔑 کلید: `{escape_markdown(llm_prof.mask_api_key(p['api_key']))}`\n\n"
                "🤖 نام مدل جدید را بفرستید (یا `نام نمایشی | model-id`):",
                _nav_markup([(_btn("❌ انصراف", "pnl_cancel"),)], back="pnl_x_llm"),
            )

        if data.startswith("llm_view_"):
            return _render_llm_detail(call, data[len("llm_view_"):])

        if data == "llm_noop":
            try:
                bot.answer_callback_query(call.id)
            except Exception:
                pass
            return

        if data.startswith("llm_pg_"):
            parts = data[len("llm_pg_"):].rsplit("_", 1)
            if len(parts) != 2 or not parts[1].lstrip("-").isdigit():
                return _alert(call, "نامعتبر")
            tok, page = parts[0], int(parts[1])
            picker = _llm_model_pickers.get(tok)
            if not picker or picker.get("owner_id") != me:
                return _alert(call, "⏳ این لیست منقضی شده است؛ دوباره اندپوینت/کلید را وارد کنید.")
            _panel_input_sessions.set(
                me,
                {
                    "state": PANEL_LLM_ADD_MODEL,
                    "endpoint": picker["endpoint"],
                    "api_key": picker["api_key"],
                    "kind": picker.get("kind", "chat"),
                    "picker_token": tok,
                },
            )
            text, kb = _build_llm_picker_view(tok, picker, page=page)
            return _edit(call, text, kb)

        if data.startswith("llm_pk_"):
            parts = data[len("llm_pk_"):].rsplit("_", 1)
            if len(parts) != 2 or not parts[1].isdigit():
                return _alert(call, "نامعتبر")
            tok, idx = parts[0], int(parts[1])
            picker = _llm_model_pickers.get(tok)
            if not picker or picker.get("owner_id") != me:
                return _alert(call, "⏳ این لیست منقضی شده است.")
            models = _picker_filtered_models(picker)
            if not (0 <= idx < len(models)):
                return _alert(call, "مدل انتخابی دیگر در این صفحه نیست.")
            chosen_model = models[idx]
            try:
                entry = llm_prof.add_profile(
                    picker["endpoint"], picker["api_key"], chosen_model,
                    kind=picker.get("kind", "chat"),
                )
            except ValueError as e:
                return _alert(call, str(e))
            _panel_input_sessions.discard(me)
            ps.audit(
                me, "llm_profile_add", entry["id"],
                f"{entry['model']}@{llm_prof.endpoint_host(entry['endpoint'])}",
            )
            text, kb = _build_profile_saved_view(entry, picker_tok=tok, picker_page=picker.get("page", 0))
            return _edit(call, text, kb)

        if data.startswith("llm_ps_"):
            tok = data[len("llm_ps_"):]
            picker = _llm_model_pickers.get(tok)
            if not picker or picker.get("owner_id") != me:
                return _alert(call, "⏳ این لیست منقضی شده است.")
            _panel_input_sessions.set(me, {"state": PANEL_LLM_PICKER_SEARCH, "picker_token": tok})
            return _edit(
                call,
                "🔍 **جستجو در لیست مدل‌های قابل‌دسترس**\n\n"
                "بخشی از نام مدل را بفرستید تا لیست فیلتر شود (مثلاً `gemini`، `claude`، `gpt` یا `free`).\n"
                "برای نمایش همه مدل‌ها `*` بفرستید:",
                _nav_markup([(_btn("⬅️ بازگشت به لیست", f"pnl_x_llm_pg_{tok}_{picker.get('page', 0)}"),)], back="pnl_x_llm"),
            )

        if data.startswith("llm_pc_"):
            tok = data[len("llm_pc_"):]
            picker = _llm_model_pickers.get(tok)
            if not picker or picker.get("owner_id") != me:
                return _alert(call, "⏳ این لیست منقضی شده است.")
            picker["query"] = ""
            picker["page"] = 0
            text, kb = _build_llm_picker_view(tok, picker, page=0)
            return _edit(call, text, kb)

        if data.startswith("llm_pa_"):
            tok = data[len("llm_pa_"):]
            picker = _llm_model_pickers.get(tok)
            if not picker or picker.get("owner_id") != me:
                return _alert(call, "⏳ این لیست منقضی شده است.")
            picker["show_all"] = not bool(picker.get("show_all"))
            picker["page"] = 0
            text, kb = _build_llm_picker_view(tok, picker, page=0)
            return _edit(call, text, kb)

        if data.startswith("llm_pv_"):
            parts = data[len("llm_pv_"):].rsplit("_", 1)
            if len(parts) != 2 or not parts[1].isdigit():
                return _alert(call, "نامعتبر")
            tok, page = parts[0], int(parts[1])
            picker = _llm_model_pickers.get(tok)
            if not picker or picker.get("owner_id") != me:
                return _alert(call, "⏳ این لیست منقضی شده است.")
            models = _picker_filtered_models(picker)
            start = page * _LLM_PICKER_PAGE_SIZE
            batch = models[start : start + _LLM_PICKER_PAGE_SIZE]
            if not batch:
                return _alert(call, "مدلی در این صفحه برای تست نیست.")
            try:
                bot.answer_callback_query(call.id, "🧪 در حال بررسی دسترسی واقعی مدل‌های این صفحه")
            except Exception:
                pass
            chat_id_pv = call.message.chat.id
            msg_id_pv = call.message.message_id

            def _run_page_probe():
                try:
                    res_map = llm_prof.probe_models_access(picker["endpoint"], picker["api_key"], batch)
                    picker.setdefault("verified", {}).update(res_map)
                    ok_n = sum(1 for v in res_map.values() if v == "ok")
                    den_n = sum(1 for v in res_map.values() if v == "denied")
                    note = (
                        f"🧪 **بررسی صفحه انجام شد:** `{to_fa_digits(ok_n)}` مدل قابل‌اجرا"
                        + (f" · `{to_fa_digits(den_n)}` مدل بدون دسترسی حذف شد." if den_n else ".")
                    )
                    txt, kb = _build_llm_picker_view(tok, picker, page=page, notice=note)
                    try:
                        bot.edit_message_text(
                            txt, chat_id=chat_id_pv, message_id=msg_id_pv,
                            parse_mode="Markdown", reply_markup=kb,
                        )
                    except Exception:
                        try:
                            bot.edit_message_text(
                                txt, chat_id=chat_id_pv, message_id=msg_id_pv, reply_markup=kb,
                            )
                        except Exception:
                            pass
                except Exception:
                    log.debug("llm page probe failed", exc_info=True)

            threading.Thread(target=_run_page_probe, daemon=True, name="panel-llm-probe").start()
            return

        if data.startswith("llm_dec_"):
            pid = data[len("llm_dec_"):]
            try:
                p = llm_prof.switch_profile("decision", pid)
            except ValueError as e:
                return _alert(call, str(e))
            ps.audit(me, "llm_switch_decision", pid, f"{p['model']}@{llm_prof.endpoint_host(p['endpoint'])}")
            return _render_llm_detail(call, pid)

        if data == "llm_rst_dec":
            llm_prof.switch_profile("decision", None)
            ps.audit(me, "llm_reset_decision", "", "default")
            return _render_llm_home(call)

        if data.startswith("llm_use_"):
            pid = data[len("llm_use_"):]
            try:
                p = llm_prof.switch_profile("chat", pid)
            except ValueError as e:
                return _alert(call, str(e))
            ps.audit(me, "llm_switch_chat", pid, f"{p['model']}@{llm_prof.endpoint_host(p['endpoint'])}")
            return _render_llm_detail(call, pid)

        if data.startswith("llm_vis_"):
            pid = data[len("llm_vis_"):]
            try:
                p = llm_prof.switch_profile("vision", pid)
            except ValueError as e:
                return _alert(call, str(e))
            ps.audit(me, "llm_switch_vision", pid, f"{p['model']}@{llm_prof.endpoint_host(p['endpoint'])}")
            return _render_llm_detail(call, pid)

        if data.startswith("llm_img_"):
            pid = data[len("llm_img_"):]
            try:
                p = llm_prof.switch_profile("image", pid)
            except ValueError as e:
                return _alert(call, str(e))
            ps.audit(me, "llm_switch_image", pid, f"{p['model']}@{llm_prof.endpoint_host(p['endpoint'])}")
            return _render_llm_detail(call, pid)

        if data == "llm_rst_img":
            llm_prof.switch_profile("image", None)
            ps.audit(me, "llm_reset_image", "", "default")
            return _render_llm_home(call)

        if data == "llm_rst_chat":
            llm_prof.switch_profile("chat", None)
            ps.audit(me, "llm_reset_chat", "", "default")
            return _render_llm_home(call)

        if data == "llm_rst_vis":
            llm_prof.switch_profile("vision", None)
            ps.audit(me, "llm_reset_vision", "", "default")
            return _render_llm_home(call)

        if data.startswith("llm_cloneimg_"):
            pid = data[len("llm_cloneimg_"):]
            p = llm_prof.get_profile(pid)
            if not p:
                return _alert(call, "پروفایل پیدا نشد.")
            if len(llm_prof.list_profiles()) >= llm_prof.MAX_LLM_PROFILES:
                return _alert(call, f"حداکثر {llm_prof.MAX_LLM_PROFILES} پروفایل قابل ذخیره است.")
            discovery = llm_prof.discover_image_models(p["endpoint"], p["api_key"])
            if discovery.get("ok") and discovery.get("models"):
                tok, picker = _create_llm_picker_session(me, p["endpoint"], p["api_key"], discovery, kind="image")
                _panel_input_sessions.set(
                    me,
                    {
                        "state": PANEL_LLM_ADD_MODEL,
                        "endpoint": p["endpoint"],
                        "api_key": p["api_key"],
                        "kind": "image",
                        "picker_token": tok,
                    },
                )
                text, kb = _build_llm_picker_view(tok, picker, page=0)
                return _edit(call, text, kb)
            _panel_input_sessions.set(
                me,
                {"state": PANEL_LLM_ADD_MODEL, "endpoint": p["endpoint"], "api_key": p["api_key"], "kind": "image"},
            )
            return _edit(
                call,
                f"🎨 **افزودن مدل تصویرساز روی اندپوینت موجود**\n\n"
                f"🌐 اندپوینت: `{escape_markdown(p['endpoint'])}`\n"
                f"🔑 کلید: `{escape_markdown(llm_prof.mask_api_key(p['api_key']))}`\n\n"
                "🎨 نام مدل تصویرساز را بفرستید (مثلاً `@cf/black-forest-labs/flux-1-schnell`):",
                _nav_markup([(_btn("❌ انصراف", "pnl_cancel"),)], back=f"pnl_x_llm_view_{pid}"),
            )

        if data.startswith("llm_clone_"):
            pid = data[len("llm_clone_"):]
            p = llm_prof.get_profile(pid)
            if not p:
                return _alert(call, "پروفایل پیدا نشد.")
            if len(llm_prof.list_profiles()) >= llm_prof.MAX_LLM_PROFILES:
                return _alert(call, f"حداکثر {llm_prof.MAX_LLM_PROFILES} پروفایل قابل ذخیره است.")
            discovery = llm_prof.discover_accessible_models(p["endpoint"], p["api_key"])
            if discovery.get("ok") and discovery.get("models"):
                tok, picker = _create_llm_picker_session(me, p["endpoint"], p["api_key"], discovery)
                _panel_input_sessions.set(
                    me,
                    {
                        "state": PANEL_LLM_ADD_MODEL,
                        "endpoint": p["endpoint"],
                        "api_key": p["api_key"],
                        "picker_token": tok,
                    },
                )
                text, kb = _build_llm_picker_view(tok, picker, page=0)
                return _edit(call, text, kb)
            _panel_input_sessions.set(
                me,
                {"state": PANEL_LLM_ADD_MODEL, "endpoint": p["endpoint"], "api_key": p["api_key"]},
            )
            return _edit(
                call,
                f"➕ **افزودن مدل جدید روی اندپوینت موجود**\n\n"
                f"🌐 اندپوینت: `{escape_markdown(p['endpoint'])}`\n"
                f"🔑 کلید: `{escape_markdown(llm_prof.mask_api_key(p['api_key']))}`\n\n"
                "🤖 نام مدل جدید را بفرستید (یا `نام نمایشی | model-id`):",
                _nav_markup([(_btn("❌ انصراف", "pnl_cancel"),)], back=f"pnl_x_llm_view_{pid}"),
            )

        if data.startswith("llm_del_"):
            pid = data[len("llm_del_"):]
            removed = llm_prof.delete_profile(pid)
            if removed:
                ps.audit(me, "llm_profile_del", pid, removed["model"])
            return _render_llm_home(call)

        if data.startswith("llm_acc_"):
            pid = data[len("llm_acc_"):]
            p = llm_prof.get_profile(pid)
            if not p:
                return _alert(call, "پروفایل پیدا نشد.")
            order = llm_prof.ACCESS_LEVELS
            cur_idx = order.index(p.get("access", "admin")) if p.get("access", "admin") in order else 0
            nxt = order[(cur_idx + 1) % len(order)]
            llm_prof.set_profile_access(pid, nxt)
            ps.audit(me, "llm_profile_access", pid, nxt)
            return _render_llm_detail(call, pid)

        # ---- Shop, Stars & Redeem Codes (Owner-Only) ----
        if data == "shop" or data.startswith("shop_"):
            if not is_owner(me):
                return _alert(call, "فقط مالک ربات می‌تواند فروشگاه و کدهای اشتراک را مدیریت کند.")

        if data == "shop":
            return _render_shop(call)

        if data == "shop_stars":
            nxt = not growth_svc.stars_enabled()
            growth_svc.set_stars_enabled(nxt)
            ps.audit(me, "shop_stars_toggle", "", "on" if nxt else "off")
            return _render_shop(call)

        if data.startswith("shop_gen_"):
            days_s = data[len("shop_gen_"):]
            if not days_s.isdigit():
                return _alert(call, "نامعتبر")
            days = int(days_s)
            try:
                code = growth_svc.generate_redeem_code(vip_days=days, max_uses=1, created_by=me)
                ps.audit(me, "shop_code_create", code, f"days={days}")
                bot.send_message(
                    call.message.chat.id,
                    f"🎫 کد اشتراک **{growth_svc.format_days_fa(days)}** ساخته شد:\n\n"
                    f"`/redeem {code}`",
                    parse_mode="Markdown",
                )
            except ValueError as e:
                return _alert(call, str(e))
            return _render_shop(call)

        if data == "shop_custom":
            _panel_input_sessions.set(me, {"state": PANEL_SHOP_CUSTOM_CODE})
            return _edit(
                call,
                "🎯 **ساخت کد اشتراک / کمپین دلخواه**\n\n"
                "با فرمت زیر بفرستید:\n"
                "`CODE DAYS MAX_USES`\n\n"
                "• مثال کد کمپینی ۱۰۰ نفره ۷ روزه: `NOROOZ2026 7 100`\n"
                "• مثال کد دائمی تک‌نفره: `VIPKING 0 1`",
                _nav_markup([(_btn("❌ انصراف", "pnl_cancel"),)], back="pnl_x_shop"),
            )

        if data.startswith("shop_del_"):
            code = data[len("shop_del_"):]
            if repo.delete_redeem_code(code):
                ps.audit(me, "shop_code_del", code, "ok")
            return _render_shop(call)

        if data.startswith("llm_test_"):
            pid = data[len("llm_test_"):]
            p = llm_prof.get_profile(pid)
            if not p:
                return _alert(call, "پروفایل پیدا نشد.")
            try:
                bot.answer_callback_query(call.id, "🧪 در حال تست اتصال")
            except Exception:
                pass
            admin_chat_id = call.message.chat.id

            def _run_llm_test():
                res = llm_prof.test_profile(pid)
                if res["ok"]:
                    msg_txt = (
                        f"✅ **اتصال موفق!**\n\n"
                        f"🧠 مدل: `{escape_markdown(p['model'])}`\n"
                        f"🌐 اندپوینت: `{escape_markdown(llm_prof.endpoint_host(p['endpoint']))}`\n"
                        f"⏱ تاخیر: `{res['latency_ms']} ms`\n"
                        f"💬 پاسخ نمونه: `{escape_markdown(res['reply'][:60])}`"
                    )
                else:
                    msg_txt = (
                        f"❌ **تست اتصال ناموفق بود**\n\n"
                        f"🧠 مدل: `{escape_markdown(p['model'])}`\n"
                        f"🌐 اندپوینت: `{escape_markdown(llm_prof.endpoint_host(p['endpoint']))}`\n"
                        f"⏱ تاخیر: `{res['latency_ms']} ms`\n"
                        f"⚠️ خطا: `{escape_markdown(res['error'])}`"
                    )
                try:
                    bot.send_message(admin_chat_id, msg_txt, parse_mode="Markdown")
                except Exception:
                    bot.send_message(admin_chat_id, msg_txt)

            threading.Thread(target=_run_llm_test, daemon=True, name="panel-llm-test").start()
            return

    @bot.callback_query_handler(func=lambda c: c.data == "fsub_check")
    def handle_fsub_check(call):
        """End-user callback for the '✅ عضو شدم · بررسی مجدد' Force-Join button."""
        try:
            uid = call.from_user.id
            pc.clear_fsub_cache(uid)
            missing = pc.missing_fsub_channels(bot, uid, force_refresh=True)
            if not missing:
                try:
                    bot.answer_callback_query(call.id, "✅ عضویت شما تایید شد!")
                except Exception:
                    pass
                try:
                    bot.edit_message_text(
                        "✅ **عضویت شما تایید شد!**\n\nاکنون می‌توانید از همه امکانات ربات استفاده کنید.",
                        chat_id=call.message.chat.id,
                        message_id=call.message.message_id,
                        parse_mode="Markdown",
                    )
                except Exception:
                    pass
                return
            text, markup = pc.build_fsub_prompt(missing)
            try:
                bot.answer_callback_query(
                    call.id,
                    f"هنوز عضو {len(missing)} کانال نشده‌اید. ابتدا عضو شوید و دوباره بزنید.",
                    show_alert=True,
                )
            except Exception:
                pass
            try:
                bot.edit_message_text(
                    text,
                    chat_id=call.message.chat.id,
                    message_id=call.message.message_id,
                    parse_mode="Markdown",
                    reply_markup=markup,
                )
            except Exception:
                pass
        except Exception:
            log.debug("fsub_check failed", exc_info=True)

"""Growth & Monetization engine:
- Viral Referral system (`?start=ref_<uid>`) with bonus daily quota & auto-VIP milestones
- Telegram Stars (`XTR`) native subscription plans + idempotent fulfillment
- Single-use & campaign Redeem Codes (`/redeem <CODE>`) for local/Toman sales & promos
"""
from __future__ import annotations

import logging
import re
import secrets

from db import repo
from handlers.shared import is_admin
from services import panel_controls as pc
from services import panel_settings as ps

log = logging.getLogger("L-bot")

REFERRAL_BONUS_CHAT_REFERRER = 15
REFERRAL_BONUS_CHAT_REFERRED = 10
REFERRAL_VIP_EVERY_N = 3
REFERRAL_VIP_DAYS = 3
GROUP_ADD_MIN_MEMBERS = 20
GROUP_ADD_VIP_DAYS = 3

STAR_PLANS = {
    "vip_7d": {
        "key": "vip_7d",
        "title": "اشتراک VIP هفتگی (۷ روز)",
        "short": "⭐ ۷ روزه — ۵۰ استارز",
        "description": "دسترسی نامحدود روزانه، حذف محدودیت نرخ، انتخاب مدل‌های VIP و معافیت از عضویت اجباری به مدت ۷ روز.",
        "stars": 50,
        "days": 7,
    },
    "vip_30d": {
        "key": "vip_30d",
        "title": "اشتراک VIP ماهانه (۳۰ روز)",
        "short": "🌟 ۳۰ روزه — ۱۵۰ استارز (محبوب)",
        "description": "دسترسی نامحدود روزانه، انتخاب مدل‌های پیشرفته VIP و تمامی امکانات ویژه به مدت ۳۰ روز.",
        "stars": 150,
        "days": 30,
    },
    "vip_90d": {
        "key": "vip_90d",
        "title": "اشتراک VIP سه‌ماهه (۹۰ روز)",
        "short": "💎 ۹۰ روزه — ۳۹۰ استارز",
        "description": "۹۰ روز کامل دسترسی VIP با تخفیف ویژه.",
        "stars": 390,
        "days": 90,
    },
    "vip_perm": {
        "key": "vip_perm",
        "title": "اشتراک VIP دائمی",
        "short": "👑 دائمی — ۹۹۰ استارز",
        "description": "دسترسی VIP همیشگی بدون محدودیت زمانی.",
        "stars": 990,
        "days": 0,  # 0 = permanent
    },
}
STAR_PLAN_ORDER = ("vip_7d", "vip_30d", "vip_90d", "vip_perm")

_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CUSTOM_CODE_RE = re.compile(r"^[A-Z0-9_-]{4,32}$")
_REF_ARG_RE = re.compile(r"^ref_(\d{1,18})$")


def stars_enabled() -> bool:
    return ps.get_setting("shop.stars_enabled", "1") != "0"


def set_stars_enabled(enabled: bool) -> None:
    ps.set_setting("shop.stars_enabled", "1" if enabled else "0")


def format_vip_status_fa(user_id: int) -> str:
    if is_admin(user_id):
        return "🛡 ادمین ربات (دسترسی کامل و بدون محدودیت)"
    rem = pc.vip_remaining(user_id)
    if rem < 0:
        return "👑 اشتراک ویژه (VIP دائمی)"
    if rem > 0:
        days = rem // 86400
        hours = (rem % 86400) // 3600
        if days > 0:
            return f"⭐ اشتراک VIP فعال ({days} روز و {hours} ساعت باقی‌مانده)"
        return f"⭐ اشتراک VIP فعال ({pc.format_duration_fa(rem)} باقی‌مانده)"
    return "⚪ پلن عادی (رایگان)"


def format_days_fa(days: int) -> str:
    return "دائمی 👑" if int(days) <= 0 else f"{int(days)} روزه"


# =========================
# 1. Referral System
# =========================
def parse_referral_arg(start_arg: str):
    """Extract numeric referrer_id from `/start ref_<uid>` payload, or None."""
    m = _REF_ARG_RE.match(str(start_arg or "").strip())
    if not m:
        return None
    val = int(m.group(1))
    return val if val > 0 else None


def process_start_referral(new_user_id: int, start_arg: str) -> dict | None:
    """Credit a referral if `new_user_id` is genuinely new and came via `ref_<uid>`.
    Returns reward info dict on success, or None if ignored/ineligible."""
    referrer_id = parse_referral_arg(start_arg)
    if not referrer_id or referrer_id == int(new_user_id):
        return None
    # Prevent existing active users from gaming referral links
    if repo.has_user_any_messages(new_user_id):
        return None
    ok, total_refs = repo.record_referral(new_user_id, referrer_id)
    if not ok:
        return None

    pc.add_bonus_quota_today(referrer_id, REFERRAL_BONUS_CHAT_REFERRER)
    pc.add_bonus_quota_today(new_user_id, REFERRAL_BONUS_CHAT_REFERRED)
    granted_vip = False
    if total_refs > 0 and total_refs % REFERRAL_VIP_EVERY_N == 0:
        pc.grant_vip_days(referrer_id, REFERRAL_VIP_DAYS)
        granted_vip = True

    return {
        "referrer_id": referrer_id,
        "referred_id": int(new_user_id),
        "total_refs": total_refs,
        "referrer_bonus": REFERRAL_BONUS_CHAT_REFERRER,
        "referred_bonus": REFERRAL_BONUS_CHAT_REFERRED,
        "granted_vip_days": REFERRAL_VIP_DAYS if granted_vip else 0,
    }


def referral_progress(user_id: int) -> dict:
    total = repo.count_referrals(user_id)
    into_cycle = total % REFERRAL_VIP_EVERY_N
    needed = REFERRAL_VIP_EVERY_N - into_cycle
    return {
        "total": total,
        "into_cycle": into_cycle,
        "needed": needed,
        "every_n": REFERRAL_VIP_EVERY_N,
        "vip_days": REFERRAL_VIP_DAYS,
    }


def process_group_add_reward(chat_id: int, adder_id: int, member_count: int) -> dict | None:
    """Grant one-time 3-day VIP to the user who adds the bot to a group with >=20 members.
    Deduplicated per group (`ref.grp_reward.<chat_id>`) so re-adding can never farm VIP."""
    try:
        cid = int(chat_id)
        uid = int(adder_id)
        cnt = int(member_count or 0)
    except (TypeError, ValueError):
        return None
    if cid >= 0 or uid <= 0 or cnt < GROUP_ADD_MIN_MEMBERS:
        return None
    key = f"ref.grp_reward.{cid}"
    if ps.get_setting(key, None):
        return None
    ps.set_setting(key, str(uid))
    pc.grant_vip_days(uid, GROUP_ADD_VIP_DAYS)
    ps.audit(uid, "group_add_vip_reward", str(cid), f"members={cnt} days={GROUP_ADD_VIP_DAYS}")
    return {"adder_id": uid, "chat_id": cid, "member_count": cnt, "vip_days": GROUP_ADD_VIP_DAYS}


# =========================
# 2. Redeem Codes
# =========================
def generate_redeem_code(
    vip_days: int,
    max_uses: int = 1,
    created_by: int = 0,
    custom_code: str = "",
    note: str = "",
) -> str:
    """Create and persist a redeem code (`vip_days=0` means permanent VIP)."""
    vip_days = int(vip_days)
    if vip_days < 0 or vip_days > 3650:
        raise ValueError("تعداد روز باید بین ۰ (دائمی) تا ۳۶۵۰ باشد.")
    max_uses = int(max_uses)
    if max_uses < 1 or max_uses > 10000:
        raise ValueError("تعداد دفعات استفاده باید بین ۱ تا ۱۰۰۰۰ باشد.")
    if custom_code:
        clean = str(custom_code).strip().upper()
        if not _CUSTOM_CODE_RE.match(clean):
            raise ValueError("کد دلخواه باید ۴ تا ۳۲ کاراکتر (حروف انگلیسی، عدد، - یا _) باشد.")
        try:
            return repo.create_redeem_code(clean, vip_days, max_uses, created_by, note)
        except Exception:
            raise ValueError("این کد قبلاً ساخته شده است.")
    for _ in range(10):
        part1 = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(4))
        part2 = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(4))
        code = f"LBOT-{part1}-{part2}"
        try:
            return repo.create_redeem_code(code, vip_days, max_uses, created_by, note)
        except Exception:
            continue
    raise ValueError("خطا در تولید کد یکتا؛ دوباره تلاش کنید.")


def redeem_code_for_user(user_id: int, raw_code: str) -> dict:
    clean = str(raw_code or "").strip().upper()
    if not clean:
        return {"ok": False, "reason": "empty", "message": "❌ لطفاً کد را بعد از دستور بنویسید. مثال:\n`/redeem LBOT-XXXX-XXXX`"}
    status, vip_days = repo.claim_redeem_code(clean, user_id)
    if status == "not_found":
        return {"ok": False, "reason": status, "message": "❌ کد واردشده معتبر نیست."}
    if status == "already_claimed":
        return {"ok": False, "reason": status, "message": "ℹ️ شما قبلاً از این کد استفاده کرده‌اید."}
    if status == "exhausted":
        return {"ok": False, "reason": status, "message": "⚠️ ظرفیت استفاده از این کد به پایان رسیده است."}

    pc.grant_vip_days(user_id, vip_days)
    dur_fa = format_days_fa(vip_days)
    return {
        "ok": True,
        "reason": "ok",
        "code": clean,
        "vip_days": vip_days,
        "message": (
            f"🎉 **کد هدیه با موفقیت فعال شد!**\n\n"
            f"🎫 کد: `{clean}`\n"
            f"⭐ اشتراک اضافه‌شده: **{dur_fa}**\n"
            f"📊 وضعیت فعلی: {format_vip_status_fa(user_id)}"
        ),
    }


# =========================
# 3. Telegram Stars (XTR)
# =========================
def build_invoice_payload(plan_key: str, user_id: int) -> str:
    if plan_key not in STAR_PLANS:
        raise ValueError("Unknown plan")
    return f"vip:{plan_key}:{int(user_id)}"


def parse_invoice_payload(payload: str):
    parts = str(payload or "").strip().split(":")
    if len(parts) != 3 or parts[0] != "vip":
        return None
    plan_key, uid_s = parts[1], parts[2]
    if plan_key not in STAR_PLANS or not uid_s.isdigit():
        return None
    return plan_key, int(uid_s)


def fulfill_star_payment(user_id: int, payload: str, total_amount: int, charge_id: str) -> dict:
    """Idempotently fulfill a verified Telegram Stars (`XTR`) payment."""
    parsed = parse_invoice_payload(payload)
    if not parsed:
        return {"ok": False, "duplicate": False, "error": "invalid_payload"}
    plan_key, _target_uid = parsed
    plan = STAR_PLANS[plan_key]
    if int(total_amount) < int(plan["stars"]):
        return {"ok": False, "duplicate": False, "error": "amount_mismatch"}

    newly_recorded = repo.record_star_payment(
        user_id=int(user_id),
        plan_key=plan_key,
        stars=int(total_amount),
        vip_days=int(plan["days"]),
        charge_id=str(charge_id or f"nocharge_{user_id}_{plan_key}"),
    )
    if not newly_recorded:
        return {"ok": True, "duplicate": True, "plan": plan}

    pc.grant_vip_days(int(user_id), int(plan["days"]))
    return {"ok": True, "duplicate": False, "plan": plan}

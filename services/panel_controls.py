"""Advanced Admin Panel controls: Force-Join (multi-channel), Daily Quotas
(global & per-user), VIP exemptions, Temporary Mute, Per-User Feature Blocks,
and Security lockdown / anti-spam tuning.

Design principles:
- Zero DB hits on the hot message path when caches are warm (10s full-set
  caches for VIP, mutes, user feature blocks, and per-user quotas; 60s
  per-(user, channel) membership cache for Force-Join).
- Admins (and Owner) are ALWAYS exempt and protected from muting, feature
  blocking, quotas, force-join, and lockdown.
- Fail-open on transient DB or Telegram API errors so a network hiccup or
  removed channel never bricks the bot.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from telebot import types

from db import repo
from handlers.shared import is_admin
from limits import spam_tracker
from services import panel_settings as ps
from timeutil import iran_now

log = logging.getLogger("L-bot")

# =========================
# Constants & in-memory counters
# =========================
DAILY_CATEGORIES: Tuple[str, ...] = ("chat", "pic", "vision", "media")
DAILY_LABELS: Dict[str, str] = {
    "chat": "💬 چت هوشمند",
    "pic": "🎨 ساخت عکس (/pic)",
    "vision": "👁 تحلیل تصویر",
    "media": "📥 دانلودر (IG/YT)",
}
BLOCKABLE_FEATURES: Tuple[str, ...] = (
    "chat", "pic", "vision", "tr", "tldr", "instagram", "youtube", "miniapp", "reminders",
)
MAX_FSUB_CHANNELS = 6
FSUB_CACHE_TTL = 60.0
FSUB_CACHE_MAX = 20_000
SNAPSHOT_TTL = 10.0

SECURITY_COUNTERS: Dict[str, int] = {
    "fsub_blocked": 0,
    "quota_blocked": 0,
    "mute_blocked": 0,
    "vip_only_blocked": 0,
}

_lock = threading.Lock()
_vip_snap: Tuple[Dict[int, float], float] = ({}, 0.0)  # uid -> -1.0 (permanent) or unix expiry
_mute_snap: Tuple[Dict[int, float], float] = ({}, 0.0)
_ublock_snap: Tuple[frozenset, float] = (frozenset(), 0.0)
_uquota_snap: Tuple[Dict[Tuple[int, str], int], float] = ({}, 0.0)
_fsub_cache: Dict[Tuple[int, str], Tuple[bool, float]] = {}
_fsub_err_log: Dict[str, float] = {}


def clear_all_caches() -> None:
    """Reset all in-memory snapshots (used by tests and after bulk changes)."""
    global _vip_snap, _mute_snap, _ublock_snap, _uquota_snap
    with _lock:
        _vip_snap = ({}, 0.0)
        _mute_snap = ({}, 0.0)
        _ublock_snap = (frozenset(), 0.0)
        _uquota_snap = ({}, 0.0)
        _fsub_cache.clear()


def today_iran_str() -> str:
    return iran_now().strftime("%Y-%m-%d")


def _prefix_rows(prefix: str) -> List[Tuple[str, str]]:
    try:
        conn = repo._connect()
        rows = conn.execute(
            "SELECT key, value FROM panel_settings WHERE key LIKE ?",
            (f"{prefix}%",),
        ).fetchall()
        return [(str(r[0]), str(r[1])) for r in rows]
    except Exception:
        log.warning("panel_controls DB read failed for %s", prefix, exc_info=True)
        return []


# =========================
# VIP users (permanent "1" or timed unix expiry; exempt from Force-Join, Quota, Rate Limit)
# =========================
def _get_vip_map() -> Dict[int, float]:
    global _vip_snap
    now = time.time()
    with _lock:
        snap, exp = _vip_snap
        if now < exp:
            return {u: t for u, t in snap.items() if t < 0 or t > now}
    vmap: Dict[int, float] = {}
    for k, v in _prefix_rows("vip."):
        try:
            uid = int(k.split(".", 1)[1])
            if uid <= 0:
                continue
            if v == "1":
                vmap[uid] = -1.0
            else:
                until = float(v)
                if until > now:
                    vmap[uid] = until
        except (ValueError, IndexError):
            pass
    with _lock:
        _vip_snap = (vmap, now + SNAPSHOT_TTL)
    return dict(vmap)


def get_vip_ids() -> frozenset:
    return frozenset(_get_vip_map().keys())


def vip_remaining(user_id: int) -> int:
    """Return -1 for permanent VIP, remaining seconds (>0) for timed VIP, or 0 if not VIP."""
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return 0
    val = _get_vip_map().get(uid)
    if val is None:
        return 0
    if val < 0:
        return -1
    rem = int(val - time.time())
    return rem if rem > 0 else 0


def is_vip(user_id: int) -> bool:
    return vip_remaining(user_id) != 0


def set_vip(user_id: int, enabled: bool) -> None:
    global _vip_snap
    uid = int(user_id)
    if enabled:
        ps.set_setting(f"vip.{uid}", "1")
    else:
        ps.delete_setting(f"vip.{uid}")
    with _lock:
        _vip_snap = ({}, 0.0)


def grant_vip_days(user_id: int, days: int) -> int:
    """Grant or extend VIP by `days` (days <= 0 grants permanent VIP).
    Returns -1 for permanent, or the new remaining seconds."""
    global _vip_snap
    uid = int(user_id)
    days = int(days)
    if days <= 0:
        set_vip(uid, True)
        return -1
    cur = _get_vip_map().get(uid)
    if cur is not None and cur < 0:
        return -1  # already permanent VIP; never downgrade to timed
    now = time.time()
    base = cur if (cur is not None and cur > now) else now
    new_until = base + days * 86400
    ps.set_setting(f"vip.{uid}", str(int(new_until)))
    with _lock:
        _vip_snap = ({}, 0.0)
    return int(new_until - now)


def get_bonus_quota_today(user_id: int) -> int:
    try:
        val = ps.get_setting(f"bonus.{today_iran_str()}.{int(user_id)}", "0")
        return max(0, int(val or 0))
    except Exception:
        return 0


def add_bonus_quota_today(user_id: int, extra: int) -> int:
    uid = int(user_id)
    cur = get_bonus_quota_today(uid)
    nxt = min(10000, cur + max(0, int(extra)))
    ps.set_setting(f"bonus.{today_iran_str()}.{uid}", str(nxt))
    return nxt


# =========================
# Temporary Mute (mute.<uid> = epoch_until)
# =========================
def get_active_mutes() -> Dict[int, float]:
    global _mute_snap
    now = time.time()
    with _lock:
        snap, exp = _mute_snap
        if now < exp:
            return {u: t for u, t in snap.items() if t > now}
    mutes: Dict[int, float] = {}
    for k, v in _prefix_rows("mute."):
        try:
            uid = int(k.split(".", 1)[1])
            until = float(v)
            if uid > 0 and until > now:
                mutes[uid] = until
        except (ValueError, IndexError):
            pass
    with _lock:
        _mute_snap = (mutes, now + SNAPSHOT_TTL)
    return dict(mutes)


def mute_remaining(user_id: int) -> int:
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return 0
    if is_admin(uid):
        return 0
    until = get_active_mutes().get(uid, 0.0)
    rem = int(until - time.time())
    return rem if rem > 0 else 0


def mute_user(user_id: int, duration_seconds: int) -> float:
    global _mute_snap
    uid = int(user_id)
    if is_admin(uid):
        raise ValueError("cannot mute admin")
    sec = max(60, min(30 * 86400, int(duration_seconds)))
    until = time.time() + sec
    ps.set_setting(f"mute.{uid}", str(int(until)))
    with _lock:
        _mute_snap = ({}, 0.0)
    return until


def unmute_user(user_id: int) -> None:
    global _mute_snap
    uid = int(user_id)
    ps.delete_setting(f"mute.{uid}")
    with _lock:
        _mute_snap = ({}, 0.0)


def format_duration_fa(seconds: int) -> str:
    sec = max(0, int(seconds))
    if sec < 60:
        return f"{sec} ثانیه"
    mins = sec // 60
    if mins < 60:
        return f"{mins} دقیقه"
    hours = mins // 60
    rem_m = mins % 60
    if hours < 24:
        return f"{hours} ساعت" + (f" و {rem_m} دقیقه" if rem_m else "")
    days = hours // 24
    rem_h = hours % 24
    return f"{days} روز" + (f" و {rem_h} ساعت" if rem_h else "")


# =========================
# Per-User Feature Block (ublock.<uid>.<feature> = "1")
# =========================
def _get_ublock_set() -> frozenset:
    global _ublock_snap
    now = time.time()
    with _lock:
        snap, exp = _ublock_snap
        if now < exp:
            return snap
    pairs = set()
    for k, v in _prefix_rows("ublock."):
        if v != "1":
            continue
        parts = k.split(".", 2)
        if len(parts) == 3:
            try:
                uid = int(parts[1])
                feat = parts[2]
                if uid > 0 and feat in BLOCKABLE_FEATURES:
                    pairs.add((uid, feat))
            except ValueError:
                pass
    fresh = frozenset(pairs)
    with _lock:
        _ublock_snap = (fresh, now + SNAPSHOT_TTL)
    return fresh


def is_user_feature_blocked(user_id: int, feature: str) -> bool:
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return False
    if is_admin(uid):
        return False
    return (uid, str(feature)) in _get_ublock_set()


def get_user_blocked_features(user_id: int) -> Set[str]:
    uid = int(user_id)
    return {feat for u, feat in _get_ublock_set() if u == uid}


def set_user_feature_block(user_id: int, feature: str, blocked: bool) -> None:
    global _ublock_snap
    uid = int(user_id)
    if is_admin(uid):
        raise ValueError("cannot block admin features")
    if feature not in BLOCKABLE_FEATURES:
        raise ValueError("unknown feature")
    key = f"ublock.{uid}.{feature}"
    if blocked:
        ps.set_setting(key, "1")
    else:
        ps.delete_setting(key)
    with _lock:
        _ublock_snap = (frozenset(), 0.0)


# =========================
# Daily Quota (global + per-user overrides)
# =========================
def get_global_daily_limit(category: str) -> int:
    if category not in DAILY_CATEGORIES:
        return 0
    return ps.get_clamped_int(f"daily.global.{category}", 0, 0, 10000)


def set_global_daily_limit(category: str, limit: int) -> int:
    if category not in DAILY_CATEGORIES:
        raise ValueError("unknown quota category")
    val = max(0, min(10000, int(limit)))
    if val == 0:
        ps.delete_setting(f"daily.global.{category}")
    else:
        ps.set_setting(f"daily.global.{category}", str(val))
    return val


def _get_user_quota_map() -> Dict[Tuple[int, str], int]:
    global _uquota_snap
    now = time.time()
    with _lock:
        snap, exp = _uquota_snap
        if now < exp:
            return snap
    out: Dict[Tuple[int, str], int] = {}
    for k, v in _prefix_rows("daily.user."):
        parts = k.split(".", 3)
        if len(parts) == 4:
            try:
                uid = int(parts[2])
                cat = parts[3]
                val = int(v)
                if uid > 0 and cat in DAILY_CATEGORIES and (-1 <= val <= 10000) and val != 0:
                    out[(uid, cat)] = val
            except ValueError:
                pass
    with _lock:
        _uquota_snap = (out, now + SNAPSHOT_TTL)
    return out


def get_user_daily_override(user_id: int, category: str) -> Optional[int]:
    """Return None (use global), -1 (unlimited), or positive int."""
    return _get_user_quota_map().get((int(user_id), str(category)))


def set_user_daily_override(user_id: int, category: str, limit: Optional[int]) -> None:
    """Set per-user daily quota.
    limit=None or 0 -> remove override (inherit global)
    limit=-1        -> unlimited for this user
    limit=1..10000  -> custom daily cap for this user
    """
    global _uquota_snap
    uid = int(user_id)
    if category not in DAILY_CATEGORIES:
        raise ValueError("unknown quota category")
    key = f"daily.user.{uid}.{category}"
    if limit is None or int(limit) == 0:
        ps.delete_setting(key)
    else:
        val = int(limit)
        if val < -1 or val > 10000:
            raise ValueError("quota out of range")
        ps.set_setting(key, str(val))
    with _lock:
        _uquota_snap = ({}, 0.0)


def effective_daily_limit(user_id: int, category: str) -> int:
    """Return effective daily cap for (user_id, category). 0 = unlimited."""
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return 0
    if is_admin(uid) or is_vip(uid):
        return 0
    override = get_user_daily_override(uid, category)
    if override == -1:
        return 0
    base = override if (override is not None and override > 0) else get_global_daily_limit(category)
    if base > 0 and category == "chat":
        base += get_bonus_quota_today(uid)
    return base


def normalize_quota_category(rate_category: str) -> Optional[str]:
    if rate_category in ("chat", "pic", "vision"):
        return rate_category
    if rate_category in ("instagram", "youtube", "media"):
        return "media"
    return None


def check_and_consume_daily_quota(user_id: int, rate_category: str) -> Tuple[bool, int, int]:
    """Check daily quota and increment usage if allowed.

    Returns (allowed, used, limit). When limit == 0 (unlimited), performs
    zero DB writes and returns (True, 0, 0).
    """
    cat = normalize_quota_category(rate_category)
    if not cat:
        return True, 0, 0
    limit = effective_daily_limit(user_id, cat)
    if limit <= 0:
        return True, 0, 0
    date_str = today_iran_str()
    try:
        used_map = repo.get_user_daily_usage(user_id, date_str)
        current = used_map.get(cat, 0)
        if current >= limit:
            SECURITY_COUNTERS["quota_blocked"] += 1
            return False, current, limit
        new_count = repo.increment_daily_usage(user_id, date_str, cat, 1)
        return True, new_count, limit
    except Exception:
        log.warning("daily quota check failed (fail-open) for user %s", user_id, exc_info=True)
        return True, 0, limit


def quota_guard_reply(bot_instance, message, rate_category: str) -> bool:
    """Enforce daily quota for a message; reply nicely and return False if over cap."""
    user = getattr(message, "from_user", None)
    if user is None:
        return True
    allowed, used, limit = check_and_consume_daily_quota(user.id, rate_category)
    if allowed:
        return True
    cat = normalize_quota_category(rate_category) or "chat"
    label = DAILY_LABELS.get(cat, cat)
    try:
        from services.streaming import _safe_reply_to

        _safe_reply_to(
            bot_instance,
            message,
            f"⏳ سهمیه روزانه شما در بخش **{label}** به پایان رسیده است "
            f"(`{used}/{limit}`).\nسهمیه هر شب ساعت ۰۰:۰۰ به وقت ایران ریست می‌شود.\n\n"
            "💎 با دعوت دوستان یا فعال‌سازی اشتراک ویژه (`/vip`) سهمیه نامحدود بگیرید!",
            parse_mode="Markdown",
        )
    except Exception:
        pass
    return False


# =========================
# Force-Join (multi-channel mandatory subscription)
# =========================
def fsub_enabled() -> bool:
    return ps.get_setting("fsub.enabled", "0") == "1"


def set_fsub_enabled(enabled: bool) -> None:
    ps.set_setting("fsub.enabled", "1" if enabled else "0")


def fsub_scope() -> str:
    val = ps.get_setting("fsub.scope", "private")
    return val if val in ("private", "all") else "private"


def set_fsub_scope(scope: str) -> None:
    if scope not in ("private", "all"):
        raise ValueError("scope must be private or all")
    ps.set_setting("fsub.scope", scope)


def fsub_custom_text() -> str:
    return (ps.get_setting("fsub.text", "") or "").strip()


def set_fsub_custom_text(text: str) -> None:
    clean = (text or "").strip()[:500]
    if not clean:
        ps.delete_setting("fsub.text")
    else:
        ps.set_setting("fsub.text", clean)


def get_fsub_channels() -> List[Dict[str, str]]:
    raw = ps.get_setting("fsub.channels", "[]") or "[]"
    try:
        data = json.loads(raw)
        if not isinstance(data, list):
            return []
        out = []
        for item in data[:MAX_FSUB_CHANNELS]:
            if isinstance(item, dict) and item.get("chat_id"):
                out.append(
                    {
                        "chat_id": str(item["chat_id"]).strip(),
                        "title": str(item.get("title") or item["chat_id"]).strip()[:64],
                        "url": str(item.get("url") or "").strip()[:256],
                    }
                )
        return out
    except Exception:
        return []


def _save_fsub_channels(channels: List[Dict[str, str]]) -> None:
    ps.set_setting("fsub.channels", json.dumps(channels[:MAX_FSUB_CHANNELS], ensure_ascii=False))


def add_fsub_channel(chat_id: str, title: str, url: str) -> List[Dict[str, str]]:
    channels = get_fsub_channels()
    cid = str(chat_id).strip()
    if any(c["chat_id"] == cid for c in channels):
        raise ValueError("این کانال قبلاً اضافه شده است.")
    if len(channels) >= MAX_FSUB_CHANNELS:
        raise ValueError(f"حداکثر {MAX_FSUB_CHANNELS} کانال مجاز است.")
    channels.append({"chat_id": cid, "title": title[:64], "url": url[:256]})
    _save_fsub_channels(channels)
    clear_fsub_cache()
    return channels


def remove_fsub_channel(index: int) -> Optional[Dict[str, str]]:
    channels = get_fsub_channels()
    if not (0 <= index < len(channels)):
        return None
    removed = channels.pop(index)
    _save_fsub_channels(channels)
    clear_fsub_cache()
    return removed


def clear_fsub_cache(user_id: Optional[int] = None) -> None:
    with _lock:
        if user_id is None:
            _fsub_cache.clear()
        else:
            uid = int(user_id)
            for k in [k for k in _fsub_cache if k[0] == uid]:
                _fsub_cache.pop(k, None)


def verify_channel_for_fsub(bot_instance, raw_input: str) -> Dict[str, str]:
    """Validate a channel reference before adding it to Force-Join.

    Accepted formats:
      @channel_username
      https://t.me/channel_username
      -1001234567890 | https://t.me/+inviteLink
      -1001234567890
    Verifies the bot can query the chat and is an administrator there.
    """
    raw = (raw_input or "").strip()
    if not raw:
        raise ValueError("شناسه کانال خالی است.")

    custom_url = ""
    if "|" in raw:
        left, right = raw.split("|", 1)
        raw = left.strip()
        custom_url = right.strip()

    if raw.startswith("https://t.me/") or raw.startswith("http://t.me/"):
        slug = raw.split("t.me/", 1)[1].strip("/").split("?")[0]
        if slug and not slug.startswith("+"):
            raw = f"@{slug}"

    target: Any = raw
    if raw.lstrip("-").isdigit():
        target = int(raw)
    elif not raw.startswith("@"):
        target = f"@{raw}"

    try:
        chat = bot_instance.get_chat(target)
    except Exception as e:
        raise ValueError(f"کانال پیدا نشد یا ربات به آن دسترسی ندارد: {e}")

    cid = str(getattr(chat, "id", ""))
    title = (getattr(chat, "title", None) or getattr(chat, "username", None) or cid).strip()
    username = (getattr(chat, "username", None) or "").strip()
    invite_link = custom_url or (f"https://t.me/{username}" if username else (getattr(chat, "invite_link", None) or ""))

    if not invite_link:
        raise ValueError(
            "برای کانال خصوصی لینک دعوت پیدا نشد. به شکل زیر بفرستید:\n"
            "`-1001234567890 | https://t.me/+InviteLink`"
        )
    if not (invite_link.startswith("https://t.me/") or invite_link.startswith("http://t.me/")):
        raise ValueError("لینک دعوت باید یک لینک معتبر تلگرام (https://t.me/...) باشد.")

    # Verify the bot itself is an admin so get_chat_member works reliably
    try:
        me = bot_instance.get_me()
        bot_member = bot_instance.get_chat_member(chat.id, me.id)
        status = getattr(bot_member, "status", "")
        if status not in ("administrator", "creator"):
            raise ValueError("ربات باید حتماً در این کانال ادمین باشد تا بتواند عضویت کاربران را بررسی کند.")
    except ValueError:
        raise
    except Exception as e:
        raise ValueError(f"امکان بررسی ادمین بودن ربات در کانال وجود ندارد: {e}")

    return {"chat_id": cid, "title": title[:64], "url": invite_link[:256]}


def _check_single_channel_member(bot_instance, user_id: int, chat_id: str, force_refresh: bool = False) -> bool:
    now = time.time()
    key = (int(user_id), str(chat_id))
    if not force_refresh:
        with _lock:
            cached = _fsub_cache.get(key)
            if cached and now < cached[1]:
                return cached[0]

    try:
        cid_arg: Any = int(chat_id) if str(chat_id).lstrip("-").isdigit() else str(chat_id)
        member = bot_instance.get_chat_member(cid_arg, int(user_id))
        status = getattr(member, "status", "")
        if status in ("creator", "administrator", "member"):
            ok = True
        elif status == "restricted":
            ok = bool(getattr(member, "is_member", True))
        else:
            ok = False
    except Exception as e:
        # Fail-open if channel is unreachable or bot lost admin rights
        with _lock:
            last_log = _fsub_err_log.get(chat_id, 0.0)
            if now - last_log >= 300:
                _fsub_err_log[chat_id] = now
                log.warning("Force-Join check failed for channel %s (fail-open): %s", chat_id, e)
        return True

    with _lock:
        if len(_fsub_cache) >= FSUB_CACHE_MAX:
            _fsub_cache.clear()
        _fsub_cache[key] = (ok, now + FSUB_CACHE_TTL)
    return ok


def missing_fsub_channels(bot_instance, user_id: int, force_refresh: bool = False) -> List[Dict[str, str]]:
    """Return the list of Force-Join channels that `user_id` has NOT joined."""
    if not fsub_enabled():
        return []
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return []
    if is_admin(uid) or is_vip(uid):
        return []
    channels = get_fsub_channels()
    if not channels:
        return []
    missing = []
    for ch in channels:
        if not _check_single_channel_member(bot_instance, uid, ch["chat_id"], force_refresh=force_refresh):
            missing.append(ch)
    return missing


def build_fsub_prompt(missing: List[Dict[str, str]]) -> Tuple[str, types.InlineKeyboardMarkup]:
    custom = fsub_custom_text()
    header = custom or (
        "🔒 **عضویت اجباری**\n\n"
        "برای استفاده از امکانات ربات، ابتدا در کانال‌های زیر عضو شوید و سپس دکمه **«✅ عضو شدم»** را بزنید:"
    )
    markup = types.InlineKeyboardMarkup()
    for ch in missing:
        if ch.get("url"):
            markup.add(types.InlineKeyboardButton(f"📢 عضویت در {ch['title']}", url=ch["url"]))
    markup.add(types.InlineKeyboardButton("✅ عضو شدم · بررسی مجدد", callback_data="fsub_check"))
    return header, markup


# =========================
# Security settings & anti-spam sync
# =========================
def vip_only_active() -> bool:
    return ps.get_setting("sec.vip_only", "0") == "1"


def set_vip_only(enabled: bool) -> None:
    ps.set_setting("sec.vip_only", "1" if enabled else "0")


def sync_spam_settings() -> None:
    threshold = ps.get_clamped_int("sec.spam_max", 3, 2, 20)
    mute_sec = ps.get_clamped_int("sec.spam_mute_sec", 60, 10, 3600)
    spam_tracker.configure(threshold=threshold, mute_seconds=mute_sec)


# =========================
# Delete Message by Telegram Link (Bot L → Bot Light → Pyrogram Userbot)
# =========================
_TG_LINK_PRIVATE_RE = re.compile(
    r"(?:https?://)?(?:t\.me|telegram\.me|telegram\.dog)/c/(\d+)/(?:\d+/)?(\d+)(?:[/?#].*)?$",
    re.IGNORECASE,
)
_TG_LINK_PUBLIC_RE = re.compile(
    r"(?:https?://)?(?:t\.me|telegram\.me|telegram\.dog)/([A-Za-z][A-Za-z0-9_]{3,31})/(?:\d+/)?(\d+)(?:[/?#].*)?$",
    re.IGNORECASE,
)
_TG_DIRECT_REF_RE = re.compile(
    r"^(-?\d+|@[A-Za-z][A-Za-z0-9_]{3,31})[\s:/]+(\d+)$"
)
_TG_RESERVED_PATHS = frozenset({
    "c", "s", "addstickers", "addemoji", "joinchat", "proxy", "socks",
    "share", "iv", "bg", "login", "boost", "giftcode", "invoice", "m",
})


def parse_telegram_message_link(raw: str):
    """Parse a Telegram message link (or `chat_id msg_id`) into `(chat_ref, message_id)`.
    Supports:
    - https://t.me/c/<internal_id>/<msg_id> (and forum /<topic_id>/<msg_id>)
    - https://t.me/<username>/<msg_id> (and forum /<topic_id>/<msg_id>)
    - `-1001234567890 456` or `@username 456`
    Returns `(chat_ref, int_msg_id)` or `None`.
    """
    text = str(raw or "").strip()
    if not text:
        return None
    m = _TG_LINK_PRIVATE_RE.match(text)
    if m:
        internal_id, msg_id = m.group(1), int(m.group(2))
        if msg_id <= 0:
            return None
        return int(f"-100{internal_id}"), msg_id
    m = _TG_LINK_PUBLIC_RE.match(text)
    if m:
        username, msg_id = m.group(1), int(m.group(2))
        if username.lower() in _TG_RESERVED_PATHS or msg_id <= 0:
            return None
        return f"@{username}", msg_id
    m = _TG_DIRECT_REF_RE.match(text)
    if m:
        ref, msg_id = m.group(1), int(m.group(2))
        if msg_id <= 0:
            return None
        return (ref if ref.startswith("@") else int(ref)), msg_id
    return None


def _friendly_delete_error(raw_err: str, userbot_tried: bool, userbot_ready: bool) -> str:
    low = str(raw_err or "").lower()
    if "message to delete not found" in low or "message_id_invalid" in low:
        return "پیام پیدا نشد (ممکن است قبلاً حذف شده باشد یا آیدی اشتباه باشد)."
    if "message can't be deleted" in low or "message_delete_forbidden" in low:
        return "تلگرام اجازه حذف این پیام را نداد (محدودیت زمان یا نبود دسترسی ادمین حذف پیام)."
    if "not a member" in low or "chat not found" in low or "forbidden" in low or "kicked" in low:
        if userbot_tried:
            return "ربات و یوزربات هیچ‌کدام دسترسی حذف این پیام را در گروه مقصد ندارند."
        if not userbot_ready:
            return (
                "ربات عضو این گروه نیست (یا دسترسی ندارد) و یوزربات Pyrogram هم روی سرور فعال نیست. "
                "برای حذف پیام در گروه‌هایی که ربات عضو نیست، فعال‌سازی یوزربات (TG_API_ID/TG_API_HASH + فایل session) لازم است."
            )
    return f"خطای تلگرام: {str(raw_err)[:140]}"


def delete_message_by_link(raw_link: str, main_bot, light_bot=None) -> dict:
    """Attempt to delete a Telegram message referenced by link across:
    1. Main bot (`L`)
    2. Light bot (if configured)
    3. Pyrogram userbot (if configured & running — works even when bots aren't in the group)
    Returns `{ok, via, chat_ref, message_id, error}`."""
    parsed = parse_telegram_message_link(raw_link)
    if not parsed:
        return {
            "ok": False,
            "via": "",
            "chat_ref": None,
            "message_id": None,
            "error": "فرمت لینک نامعتبر است. مثال: https://t.me/c/1234567890/456 یا https://t.me/group/456",
        }
    chat_ref, msg_id = parsed
    last_err = ""

    # 1. Try main bot (L)
    try:
        main_bot.delete_message(chat_ref, msg_id)
        return {"ok": True, "via": "bot_l", "chat_ref": chat_ref, "message_id": msg_id, "error": ""}
    except Exception as e:
        last_err = str(e)

    # 2. Try Light bot (if present)
    if light_bot is not None:
        try:
            light_bot.delete_message(chat_ref, msg_id)
            return {"ok": True, "via": "bot_light", "chat_ref": chat_ref, "message_id": msg_id, "error": ""}
        except Exception as e:
            if not last_err:
                last_err = str(e)

    # 3. Fallback to Pyrogram userbot (works even if bots are NOT members of the group)
    from services import media as media_svc

    ub_ready = bool(media_svc.userbot_available())
    ub_tried = False
    if ub_ready:
        ub_tried = True
        ok, ub_err = media_svc.delete_message_via_userbot(chat_ref, msg_id)
        if ok:
            return {"ok": True, "via": "userbot", "chat_ref": chat_ref, "message_id": msg_id, "error": ""}
        if ub_err:
            last_err = ub_err

    return {
        "ok": False,
        "via": "",
        "chat_ref": chat_ref,
        "message_id": msg_id,
        "error": _friendly_delete_error(last_err, userbot_tried=ub_tried, userbot_ready=ub_ready),
    }

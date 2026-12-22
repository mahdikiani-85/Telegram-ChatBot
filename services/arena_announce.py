"""Viral Group Game Result Cards & Live Room Invite Cards for Games Arena.

When a public human-vs-human room opens or finishes in a group scope (`g<chat_id>`),
posts clean Persian cards (live roster, winners, Elo deltas, duration, and direct
group-scoped Play/Join/Leaderboard deep-links) back to that Telegram group on a
background daemon thread so the WebSocket loop is never blocked.

Sent messages are marked in `bot_media_messages` (`kind="arena_invite"` /
`kind="arena_result"`) so replies to game cards never trigger unwanted AI chat.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from telebot import types

import bots
from bots import bot, get_bot_identity
_ORIG_GET_BOT_IDENTITY = get_bot_identity
from config import MINIAPP_PUBLIC_URL
from db import repo
from services import panel_settings as ps
from services.streaming import escape_markdown, sanitize_backtick_span

log = logging.getLogger("L-bot")

_GAME_LABELS = {
    "billiards": ("🎱", "بیلیارد ۸-بال"),
    "ludo": ("🎲", "منچ آنلاین"),
    "snakes": ("🐍", "مار و پله"),
    "hokm": ("👑", "حکم آنلاین"),
    "chess": ("♟️", "شطرنج آنلاین"),
    "connect4": ("🔴", "چهار در ردیف"),
    "xo": ("❌", "دوز آنلاین"),
}

_GROUP_SCOPE_RE = re.compile(r"^g(-[0-9]+)$", re.ASCII)
_INVITE_COOLDOWN_S = 15.0

# Per-room ordered invite card state (prevents lost updates & out-of-order concurrent edits)
_invite_meta_lock = threading.Lock()
_invite_states: Dict[str, Dict[str, Any]] = {}
_invite_cooldowns: Dict[Tuple[int, int], float] = {}


def parse_group_chat_id(scope: str) -> Optional[int]:
    """Extract numeric Telegram group chat_id from a Mini App scope (`g-100...`), else None."""
    s = str(scope or "").strip()
    m = _GROUP_SCOPE_RE.fullmatch(s)
    if not m:
        return None
    val = int(m.group(1))
    return val if val < 0 else None


def _bot_username() -> str:
    try:
        fn = get_bot_identity if get_bot_identity is not _ORIG_GET_BOT_IDENTITY else bots.get_bot_identity
        ident = fn()
        if isinstance(ident, dict):
            return str(ident.get("username") or "").strip()
        if isinstance(ident, (tuple, list)) and len(ident) >= 2:
            return str(ident[1] or "").strip()
    except Exception:
        pass
    return ""


def _esc_md(text: Any) -> str:
    """Escape Telegram legacy Markdown safely (including trailing backslashes)."""
    s = str(text or "").replace("\\", "\\\\")
    return escape_markdown(s)


def _is_md_parse_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "parse entities" in msg
        or "can't find end" in msg
        or ("400" in msg and "bad request" in msg and "not modified" not in msg)
    )


def _plain_fallback(text: str) -> str:
    return text.replace("*", "").replace("`", "")


def _fmt_duration_fa(seconds: int) -> str:
    sec = max(0, int(seconds or 0))
    mins, rem = divmod(sec, 60)
    if mins > 0:
        return f"{mins} دقیقه و {rem} ثانیه"
    return f"{rem} ثانیه"


def build_match_result_card(
    *,
    game: str,
    summary: str,
    seats: list[dict],
    winner_seats: list[int],
    draw: bool,
    rating_deltas: dict,
    duration_s: int,
    scope: str,
    bot_username: str = "",
):
    """Build `(markdown_text, InlineKeyboardMarkup | None)` for a finished group match."""
    emoji, title = _GAME_LABELS.get(game, ("🎮", game))
    winner_set = set(winner_seats or [])
    winners = [s for s in seats if s.get("seat") in winner_set]
    losers = [s for s in seats if s.get("seat") not in winner_set]

    lines = [f"{emoji} *پایان مسابقه {title}*\n"]
    if draw:
        names = " و ".join(_esc_md(s.get("name") or "بازیکن") for s in seats)
        lines.append(f"🤝 *تساوی!* ({names})")
    elif winners:
        w_names = " و ".join(f"*{_esc_md(s.get('name') or 'بازیکن')}*" for s in winners)
        l_names = " و ".join(_esc_md(s.get("name") or "بازیکن") for s in losers)
        lines.append(f"🏆 برنده: {w_names}")
        if l_names:
            lines.append(f"⚔️ حریف: {l_names}")
    if summary:
        lines.append(f"📌 نتیجه: `{sanitize_backtick_span(summary)}`")
    lines.append(f"⏱ مدت بازی: `{_fmt_duration_fa(duration_s)}`")

    if rating_deltas:
        lines.append("\n📈 *تغییر امتیاز (Elo):*")
        for s in seats:
            uid = s.get("user_id")
            if uid is None or uid not in rating_deltas:
                continue
            d = rating_deltas[uid]
            delta = int(d.get("delta", 0))
            after = int(d.get("after", 1200))
            arrow = "🟢 +" if delta > 0 else ("🔴 " if delta < 0 else "⚪ ")
            lines.append(
                f"• {_esc_md(s.get('name') or 'بازیکن')}: `{after}` ({arrow}{delta})"
            )

    kb = None
    uname = (bot_username or "").strip()
    if MINIAPP_PUBLIC_URL and uname and scope.startswith("g"):
        play_url = f"https://t.me/{uname}?startapp={scope}"
        board_url = f"https://t.me/{uname}?startapp={scope}_lb"
        kb = types.InlineKeyboardMarkup()
        kb.row(
            types.InlineKeyboardButton("⚔️ انتقام / بازی مجدد", url=play_url),
            types.InlineKeyboardButton("🏆 رتبه‌بندی گروه", url=board_url),
        )
    return "\n".join(lines), kb


def announce_group_match_result(
    *,
    game: str,
    summary: str,
    seats: list[dict],
    winner_seats: list[int],
    draw: bool,
    rating_deltas: dict,
    duration_s: int,
    scope: str,
    has_bot: bool = False,
) -> bool:
    """Fire-and-forget group announcement for real human matches played from a group.
    Returns True if dispatched to background thread, False if skipped."""
    if has_bot:
        return False
    chat_id = parse_group_chat_id(scope)
    if chat_id is None:
        return False
    # Skip matches with browser guest accounts (negative user_ids)
    human_uids = [s.get("user_id") for s in seats if not s.get("bot")]
    if len(human_uids) < 2 or any((u is None or int(u) <= 0) for u in human_uids):
        return False
    try:
        if not ps.feature_enabled("miniapp", chat_id=chat_id):
            return False
    except Exception:
        pass

    # Immutable snapshot before leaving caller thread
    seats_copy = [dict(s) for s in seats]
    deltas_copy = {k: dict(v) for k, v in (rating_deltas or {}).items()}
    winners_copy = list(winner_seats or [])

    def _send():
        try:
            uname = _bot_username()
            text, kb = build_match_result_card(
                game=game,
                summary=summary,
                seats=seats_copy,
                winner_seats=winners_copy,
                draw=draw,
                rating_deltas=deltas_copy,
                duration_s=duration_s,
                scope=scope,
                bot_username=uname,
            )
            try:
                sent = bot.send_message(
                    chat_id, text, parse_mode="Markdown",
                    reply_markup=kb, disable_web_page_preview=True,
                )
            except Exception as exc:
                if not _is_md_parse_error(exc):
                    raise
                sent = bot.send_message(
                    chat_id, _plain_fallback(text),
                    reply_markup=kb, disable_web_page_preview=True,
                )
            msg_id = getattr(sent, "message_id", None)
            if msg_id:
                try:
                    repo.mark_bot_media_message(str(chat_id), msg_id, kind="arena_result")
                except Exception:
                    pass
        except Exception:
            log.debug("announce_group_match_result failed for %s", chat_id, exc_info=True)

    threading.Thread(target=_send, daemon=True, name="arena-group-announce").start()
    return True


def _extract_seat_names(seats: list) -> List[str]:
    names: List[str] = []
    for s in seats:
        if s is None:
            continue
        if isinstance(s, str):
            nm = s
        elif isinstance(s, dict):
            nm = s.get("name") or "بازیکن"
        else:
            nm = getattr(s, "name", None) or "بازیکن"
        names.append(str(nm))
    return names


def build_room_invite_card(
    *,
    game: str,
    code: str,
    seats: list,
    seats_count: int,
    status: str = "waiting",
    bot_username: str = "",
    scope: str = "",
):
    """Build `(markdown_text, InlineKeyboardMarkup | None)` for a live group game invite card."""
    emoji, title = _GAME_LABELS.get(game, ("🎮", game))
    seated_names = [_esc_md(nm) for nm in _extract_seat_names(seats)]
    have = len(seated_names)
    if status == "playing":
        status_line = "🟢 *مسابقه شروع شد!*"
    elif status == "finished":
        status_line = "🏁 *مسابقه به پایان رسید.*"
    elif status == "closed":
        status_line = "🔴 *اتاق بسته شد.*"
    else:
        status_line = f"⏳ *در انتظار بازیکن ({have} از {seats_count})*"
    roster = "\n".join(f"• {nm}" for nm in seated_names) if seated_names else "• (خالی)"
    safe_code = sanitize_backtick_span(code)
    text = (
        f"{emoji} *میز {title} باز شد!*\n\n"
        f"{status_line}\n"
        f"🪑 بازیکنان حاضر:\n{roster}\n\n"
        f"🔑 کد اتاق: `{safe_code}`"
    )
    kb = None
    uname = (bot_username or "").strip()
    if MINIAPP_PUBLIC_URL and uname and status == "waiting":
        # Preserve group scope in the invite deep-link so joiners stay scoped to this group!
        if scope and parse_group_chat_id(scope) is not None:
            start_arg = f"{scope}_r_{code}"
        else:
            start_arg = f"r_{code}"
        url = f"https://t.me/{uname}?startapp={start_arg}"
        kb = types.InlineKeyboardMarkup()
        kb.row(types.InlineKeyboardButton(f"🎮 نشستن سر میز · {code}", url=url))
    return text, kb


def _drain_invite_worker(room_id: str, room_ref: Any) -> None:
    """Single-flight ordered worker per room: sends initial card then applies latest update."""
    while True:
        with _invite_meta_lock:
            st = _invite_states.get(room_id)
            if not st:
                return
            seq = st["seq"]
            snap = dict(st["latest"])
            msg_id = st["msg_id"]

        chat_id = snap["chat_id"]
        uname = _bot_username()
        text, kb = build_room_invite_card(
            game=snap["game"],
            code=snap["code"],
            seats=snap["names"],
            seats_count=snap["seats_count"],
            status=snap["status"],
            bot_username=uname,
            scope=snap["scope"],
        )

        if msg_id is None:
            try:
                try:
                    sent = bot.send_message(
                        chat_id, text, parse_mode="Markdown",
                        reply_markup=kb, disable_web_page_preview=True,
                    )
                except Exception as exc:
                    if not _is_md_parse_error(exc):
                        raise
                    sent = bot.send_message(
                        chat_id, _plain_fallback(text),
                        reply_markup=kb, disable_web_page_preview=True,
                    )
                new_mid = getattr(sent, "message_id", None)
                if new_mid:
                    room_ref.invite_msg_id = new_mid
                    with _invite_meta_lock:
                        if room_id in _invite_states:
                            _invite_states[room_id]["msg_id"] = new_mid
                    try:
                        repo.mark_bot_media_message(str(chat_id), new_mid, kind="arena_invite")
                    except Exception:
                        pass
            except Exception:
                log.debug("announce_group_room_invite failed for %s", chat_id, exc_info=True)
                with _invite_meta_lock:
                    _invite_states.pop(room_id, None)
                return
        else:
            try:
                try:
                    bot.edit_message_text(
                        text, chat_id=chat_id, message_id=msg_id,
                        parse_mode="Markdown", reply_markup=kb, disable_web_page_preview=True,
                    )
                except Exception as exc:
                    if not _is_md_parse_error(exc):
                        raise
                    bot.edit_message_text(
                        _plain_fallback(text), chat_id=chat_id, message_id=msg_id,
                        reply_markup=kb, disable_web_page_preview=True,
                    )
            except Exception:
                log.debug("update_group_room_invite skipped", exc_info=True)

        with _invite_meta_lock:
            st = _invite_states.get(room_id)
            if not st:
                return
            if st["seq"] == seq:
                st["running"] = False
                # Garbage-collect terminal room state once final card edit completes
                if snap["status"] in ("playing", "finished", "closed"):
                    _invite_states.pop(room_id, None)
                return


def announce_group_room_invite(room, *, force_private: bool = False) -> bool:
    """Post a live room invite card into the group when a human multiplayer room opens.
    When `force_private=True` (host explicitly enabled group invite), posts even for private friend rooms."""
    if getattr(room, "vs_bot", False):
        return False
    if not force_private and not getattr(room, "public", True):
        return False
    chat_id = parse_group_chat_id(getattr(room, "scope", ""))
    if chat_id is None:
        return False
    if any(s is not None and (s.bot or (s.user_id is not None and int(s.user_id) <= 0)) for s in room.seats):
        return False
    try:
        if not ps.feature_enabled("miniapp", chat_id=chat_id):
            return False
    except Exception:
        pass

    host_id = int(getattr(room, "host_id", 0) or 0)
    now_m = time.monotonic()
    with _invite_meta_lock:
        last_at = _invite_cooldowns.get((chat_id, host_id), 0.0)
        if host_id and (now_m - last_at) < _INVITE_COOLDOWN_S:
            return False
        if host_id:
            _invite_cooldowns[(chat_id, host_id)] = now_m
            if len(_invite_cooldowns) > 1000:
                cutoff = now_m - _INVITE_COOLDOWN_S * 4
                for k in list(_invite_cooldowns):
                    if _invite_cooldowns[k] < cutoff:
                        _invite_cooldowns.pop(k, None)

        room_id = str(getattr(room, "id", room.code))
        snap = {
            "chat_id": chat_id,
            "scope": str(getattr(room, "scope", "")),
            "game": room.game,
            "code": room.code,
            "seats_count": room.seats_count,
            "names": _extract_seat_names(room.seats),
            "status": "waiting",
        }
        _invite_states[room_id] = {
            "msg_id": getattr(room, "invite_msg_id", None),
            "seq": 1,
            "latest": snap,
            "running": True,
        }

    threading.Thread(
        target=_drain_invite_worker, args=(room_id, room),
        daemon=True, name="arena-group-invite",
    ).start()
    return True


def update_group_room_invite(room) -> bool:
    """Live-edit the posted group invite card in-order when players join, leave, start, or close."""
    chat_id = parse_group_chat_id(getattr(room, "scope", ""))
    if chat_id is None:
        return False
    room_id = str(getattr(room, "id", room.code))
    msg_id = getattr(room, "invite_msg_id", None)

    snap = {
        "chat_id": chat_id,
        "scope": str(getattr(room, "scope", "")),
        "game": room.game,
        "code": room.code,
        "seats_count": room.seats_count,
        "names": _extract_seat_names(room.seats),
        "status": room.status,
    }

    spawn = False
    with _invite_meta_lock:
        st = _invite_states.get(room_id)
        if st is None:
            if not msg_id:
                return False
            st = {
                "msg_id": msg_id,
                "seq": 1,
                "latest": snap,
                "running": True,
            }
            _invite_states[room_id] = st
            spawn = True
        else:
            if msg_id and not st["msg_id"]:
                st["msg_id"] = msg_id
            st["seq"] += 1
            st["latest"] = snap
            if not st["running"]:
                st["running"] = True
                spawn = True

    if spawn:
        threading.Thread(
            target=_drain_invite_worker, args=(room_id, room),
            daemon=True, name="arena-group-invite-upd",
        ).start()
    return True

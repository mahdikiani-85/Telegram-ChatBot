"""Authentication for the Games Arena Mini App.

1. Telegram `initData` is verified with the Bot API HMAC-SHA256 scheme
   (`telebot.util.parse_web_app_data`). Any non-empty invalid/expired
   `initData` is rejected strictly.
2. Verified users receive a short-lived HMAC-signed session token used for
   REST calls and the `/ws` WebSocket upgrade (stateless — zero server memory).
3. Direct browser visitors (empty `initData`, e.g. PC web browser outside
   Telegram) can optionally enter as a guest with a server-assigned negative
   `user_id`, so they can never impersonate a Telegram user (`user_id > 0`).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from typing import Any, Dict, Optional

log = logging.getLogger("L-bot")

TOKEN_TTL_SECONDS = 12 * 3600
INIT_DATA_MAX_AGE = 86400
_SCOPE_RE = re.compile(r"^(g-?[0-9]+)(?:_(?:r_[A-Za-z0-9]{4,12}|lb))?$", re.ASCII)
_EPHEMERAL_FALLBACK = secrets.token_bytes(32)


def _signing_key(bot_token: str) -> bytes:
    src = (bot_token or "").encode("utf-8") or _EPHEMERAL_FALLBACK
    return hmac.new(b"ArenaSessionKeyV1", src, hashlib.sha256).digest()


def scope_from_start_param(start_param: Optional[str]) -> str:
    sp = (start_param or "").strip()
    if sp:
        m = _SCOPE_RE.fullmatch(sp)
        if m:
            return m.group(1)
    return "global"


def validate_telegram_init_data(bot_token: str, raw_init_data: Optional[str]) -> Optional[Dict[str, Any]]:
    """Verify Telegram Mini App `initData`. Returns user dict or None."""
    if not raw_init_data or not bot_token:
        return None
    try:
        from telebot import util

        parsed = util.parse_web_app_data(str(bot_token), str(raw_init_data))
        if not parsed:
            return None
        user = parsed.get("user")
        if not isinstance(user, dict):
            return None
        uid = int(user.get("id"))
        if uid <= 0:
            return None
        auth_date = parsed.get("auth_date")
        if auth_date is None or isinstance(auth_date, bool):
            return None
        try:
            ad_int = int(auth_date)
        except (TypeError, ValueError):
            return None
        if ad_int <= 0 or (time.time() - ad_int) > INIT_DATA_MAX_AGE:
            return None
        first = str(user.get("first_name") or "").strip()
        last = str(user.get("last_name") or "").strip()
        name = f"{first} {last}".strip()[:64] or f"کاربر {uid}"
        start_param = str(parsed.get("start_param") or "")
        return {
            "user_id": uid,
            "name": name,
            "username": str(user.get("username") or ""),
            "scope": scope_from_start_param(start_param),
            "start_param": start_param,
            "guest": False,
        }
    except Exception:
        log.debug("initData validation failed", exc_info=True)
        return None


def make_guest_user(name: Optional[str] = None, existing_guest_id: Optional[int] = None) -> Dict[str, Any]:
    """Create a server-owned negative ID for direct browser visitors."""
    if isinstance(existing_guest_id, int) and -999_999_999 <= existing_guest_id <= -100_000:
        gid = existing_guest_id
    else:
        gid = -(100_000 + secrets.randbelow(899_000_000))
    clean = (name or "").strip()[:32] or f"مهمان {abs(gid) % 10000}"
    return {
        "user_id": gid,
        "name": clean,
        "username": "",
        "scope": "global",
        "start_param": "",
        "guest": True,
    }


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(txt: str) -> bytes:
    pad = "=" * (-len(txt) % 4)
    return base64.urlsafe_b64decode(txt + pad)


def issue_token(bot_token: str, user: Dict[str, Any], ttl: int = TOKEN_TTL_SECONDS) -> str:
    payload = {
        "uid": int(user["user_id"]),
        "name": str(user["name"])[:64],
        "scope": str(user.get("scope") or "global"),
        "guest": bool(user.get("guest", False)),
        "exp": int(time.time()) + int(ttl),
    }
    body = _b64e(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    sig = _b64e(hmac.new(_signing_key(bot_token), body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{sig}"


def verify_token(bot_token: str, token: Optional[str]) -> Optional[Dict[str, Any]]:
    if not token or "." not in token:
        return None
    try:
        body, sig = token.split(".", 1)
        expected = _b64e(hmac.new(_signing_key(bot_token), body.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_b64d(body).decode("utf-8"))
        exp = int(payload.get("exp", 0))
        if exp < int(time.time()):
            return None
        uid = int(payload["uid"])
        return {
            "user_id": uid,
            "name": str(payload.get("name") or f"کاربر {uid}")[:64],
            "scope": str(payload.get("scope") or "global"),
            "guest": bool(payload.get("guest", False)),
            "exp": exp,
        }
    except Exception:
        return None

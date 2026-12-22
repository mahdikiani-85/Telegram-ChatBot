"""Unified FastAPI ASGI app for the Games Arena.

Routes:
  GET  /health             -> liveness + live stats
  POST /api/session        -> exchange Telegram initData (or browser guest) for session token
  GET  /api/catalog        -> games catalog + live player/room counts
  GET  /api/rooms          -> open waiting rooms (?game=...)
  GET  /api/profile        -> authenticated player's ratings, stats & recent matches
  GET  /api/leaderboard    -> per-game or overall Elo leaderboard
  WS   /ws?token=...       -> multiplexed real-time game & lobby WebSocket
  POST /api/submit         -> legacy score endpoint (compat)
  POST /api/leaderboard    -> legacy leaderboard endpoint (compat)
  GET  /{path:path}        -> built unified SPA from miniapp/static/
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional, Tuple

from fastapi import FastAPI, Header, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse

from config import TELEGRAM_TOKEN
from db import repo as db_repo
from games import SPECS
from games.hub import ArenaHub, Client, hub as default_hub
from games.store import ArenaStore, arena_store as default_store
from realtime.auth import (
    issue_token,
    make_guest_user,
    scope_from_start_param,
    validate_telegram_init_data,
    verify_token,
)

log = logging.getLogger("L-bot")

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_STATIC_DIR = os.path.join(_ROOT, "miniapp", "static")
_GAME_RE = re.compile(r"[a-z][a-z0-9_]{0,31}")
_MAX_SCORE = 10_000_000

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".webp": "image/webp",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".json": "application/json; charset=utf-8",
    ".ico": "image/x-icon",
}

_GUEST_MINT_WINDOW_S = 60.0
_GUEST_MINT_MAX_PER_IP = 12


def create_app(
    *,
    hub: Optional[ArenaHub] = None,
    store: Optional[ArenaStore] = None,
    bot_token: Optional[str] = None,
    static_dir: Optional[str] = None,
) -> FastAPI:
    active_store = store or default_store
    active_hub = hub or default_hub
    token_fn = (lambda: bot_token) if bot_token is not None else (lambda: TELEGRAM_TOKEN)
    sdir = os.path.abspath(static_dir or _STATIC_DIR)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        active_hub.start()
        try:
            yield
        finally:
            await active_hub.stop()

    app = FastAPI(title="L-Bot Games Arena", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.add_middleware(GZipMiddleware, minimum_size=700)

    guest_mint_hits: Dict[str, List[float]] = {}

    def _auth_header(authorization: Optional[str]) -> Optional[Dict[str, Any]]:
        if not authorization:
            return None
        parts = authorization.split(" ", 1)
        tok = parts[1].strip() if len(parts) == 2 and parts[0].lower() == "bearer" else authorization.strip()
        return verify_token(token_fn(), tok)

    def _access_block_reason(user_id: Optional[int]) -> Optional[Tuple[int, str, str]]:
        """Enforce global ban, temp-mute, maintenance mode, and miniapp feature gate.

        Returns `(http_status, error_code, persian_message)` if blocked, else None.
        Admins/owners remain exempt from maintenance/mute/feature gates (matching Telegram bot policy).
        """
        uid = int(user_id) if user_id is not None else 0
        try:
            from handlers.shared import is_admin as _is_admin
            from services import panel_controls as pc
            from services import panel_settings as ps

            if uid > 0 and _is_admin(uid):
                return None
            if uid > 0 and ps.is_banned(uid):
                return (403, "banned", "دسترسی شما به ربات مسدود شده است.")
            if ps.maintenance_active():
                return (503, "maintenance", "ربات در حال تعمیرات است. لطفاً کمی بعد تلاش کنید.")
            if not ps.feature_enabled("miniapp"):
                return (403, "feature_disabled", "بخش بازی‌ها موقتاً توسط ادمین غیرفعال شده است.")
            if uid > 0 and pc.is_user_feature_blocked(uid, "miniapp"):
                return (403, "feature_blocked", "دسترسی شما به سالن بازی‌ها محدود شده است.")
            if uid > 0 and pc.mute_remaining(uid) > 0:
                return (403, "muted", "حساب شما موقتاً محدود شده است.")
        except Exception:
            log.debug("MiniApp access check failed (fail-open)", exc_info=True)
        return None

    def _allow_guest_mint(ip: str) -> bool:
        now = time.monotonic()
        buf = guest_mint_hits.setdefault(ip or "unknown", [])
        cutoff = now - _GUEST_MINT_WINDOW_S
        while buf and buf[0] < cutoff:
            buf.pop(0)
        if len(buf) >= _GUEST_MINT_MAX_PER_IP:
            return False
        buf.append(now)
        if len(guest_mint_hits) > 2000:
            for k in list(guest_mint_hits):
                if not guest_mint_hits[k] or guest_mint_hits[k][-1] < cutoff:
                    guest_mint_hits.pop(k, None)
        return True

    # ------------------------------------------------------------------
    # Health & public info
    # ------------------------------------------------------------------
    @app.get("/health")
    async def health():
        return {"ok": True, "online": len(active_hub.clients), "rooms": len(active_hub.rooms)}

    @app.get("/api/catalog")
    async def catalog():
        return {"ok": True, **active_hub.live_stats()}

    @app.get("/api/rooms")
    async def open_rooms(game: Optional[str] = Query(default=None)):
        if game and game not in SPECS:
            return JSONResponse({"ok": False, "error": "bad_game"}, status_code=400)
        return {"ok": True, "rooms": active_hub.list_open_rooms(game)}

    # ------------------------------------------------------------------
    # Session & player endpoints
    # ------------------------------------------------------------------
    @app.post("/api/session")
    async def create_session(request: Request):
        try:
            data = await request.json()
        except Exception:
            data = {}
        if not isinstance(data, dict):
            return JSONResponse({"ok": False, "error": "bad_json"}, status_code=400)
        raw_init = data.get("initData") or ""
        tok_secret = token_fn()
        if raw_init:
            user = validate_telegram_init_data(tok_secret, raw_init)
            if not user:
                return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        elif data.get("guest"):
            # Resume existing guest token if valid, else mint a rate-limited server-owned guest ID
            existing = verify_token(tok_secret, data.get("token")) if data.get("token") else None
            gid = existing["user_id"] if (existing and existing.get("guest")) else None
            if gid is None:
                client_ip = request.client.host if request.client else "unknown"
                if not _allow_guest_mint(client_ip):
                    return JSONResponse(
                        {"ok": False, "error": "rate_limited", "message": "تعداد درخواست‌های مهمان بیش از حد مجاز است."},
                        status_code=429,
                    )
            user = make_guest_user(name=data.get("name"), existing_guest_id=gid)
        else:
            return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)

        blocked = _access_block_reason(user["user_id"])
        if blocked:
            code, err, msg_fa = blocked
            return JSONResponse({"ok": False, "error": err, "message": msg_fa}, status_code=code)

        active_store.touch_player(user["user_id"], user["name"], user["scope"])
        token = issue_token(tok_secret, user)
        scope_title = ""
        if user["scope"] != "global":
            try:
                scope_title = db_repo.miniapp_scope_title(user["scope"]) or "این گروه"
            except Exception:
                scope_title = "این گروه"

        rid = active_hub.user_room.get(user["user_id"])
        active_room = active_hub.rooms.get(rid) if rid else None
        is_owner_flag = False
        if not user.get("guest"):
            try:
                from handlers.shared import is_owner as _is_owner

                is_owner_flag = bool(_is_owner(user["user_id"]))
            except Exception:
                is_owner_flag = False

        bot_username = ""
        try:
            from bots import _bot_identity

            bot_username = str(_bot_identity.get("username") or "").strip()
        except Exception:
            bot_username = ""

        return {
            "ok": True,
            "token": token,
            "bot_username": bot_username,
            "user": {
                "id": user["user_id"],
                "name": user["name"],
                "scope": user["scope"],
                "scope_title": scope_title,
                "guest": bool(user.get("guest", False)),
                "is_owner": is_owner_flag,
            },
            "active_room_id": active_room.id if active_room else None,
            "stats": active_hub.live_stats(),
        }

    @app.get("/api/profile")
    async def get_profile(authorization: Optional[str] = Header(default=None)):
        user = _auth_header(authorization)
        if not user:
            return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        blocked = _access_block_reason(user["user_id"])
        if blocked:
            code, err, msg_fa = blocked
            return JSONResponse({"ok": False, "error": err, "message": msg_fa}, status_code=code)
        return {"ok": True, "profile": active_store.player_profile(user["user_id"])}

    @app.get("/api/leaderboard")
    async def get_leaderboard(
        game: str = Query(default="overall"),
        scope: str = Query(default="global"),
        authorization: Optional[str] = Header(default=None),
    ):
        if game != "overall" and game not in SPECS:
            return JSONResponse({"ok": False, "error": "bad_game"}, status_code=400)
        user = _auth_header(authorization)
        # Group leaderboard scope ONLY comes from the authenticated user's signed token scope
        # (prevents unauthenticated IDOR disclosure of private Telegram group titles & rosters).
        eff_scope = "global"
        if scope == "group":
            if user and user.get("scope") and user.get("scope") != "global":
                eff_scope = user["scope"]
        elif scope.startswith("g"):
            if not user or user.get("scope") != scope_from_start_param(scope):
                return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
            eff_scope = user["scope"]
        board = active_store.leaderboard(
            game=game,
            scope=eff_scope,
            user_id=user["user_id"] if user else None,
        )
        title = "رتبه‌بندی سراسری"
        if eff_scope != "global":
            try:
                title = db_repo.miniapp_scope_title(eff_scope) or "رتبه‌بندی گروه"
            except Exception:
                title = "رتبه‌بندی گروه"
        return {"ok": True, "title": title, **board}

    # ------------------------------------------------------------------
    # User Account Hub (VIP, Referrals, Persona, Model, Todos, Reminders, Facts)
    # ------------------------------------------------------------------
    def _require_tg_user(authorization: Optional[str]):
        user = _auth_header(authorization)
        if not user or user.get("guest"):
            return None
        try:
            from handlers.shared import is_admin as _is_admin
            from services import panel_settings as ps

            uid = int(user["user_id"])
            if not _is_admin(uid) and ps.is_banned(uid):
                return None
        except Exception:
            pass
        return user

    def _require_owner_user(authorization: Optional[str]):
        user = _require_tg_user(authorization)
        if not user:
            return None
        from handlers.shared import is_owner as _is_owner

        return user if _is_owner(user["user_id"]) else None

    @app.get("/api/me/hub")
    async def get_my_hub(authorization: Optional[str] = Header(default=None)):
        user = _require_tg_user(authorization)
        if not user:
            return JSONResponse({"ok": False, "error": "telegram_auth_required"}, status_code=401)
        uid = int(user["user_id"])

        from ai import agnes
        from bots import get_bot_identity
        from handlers.shared import is_admin as _is_admin
        from services import growth as growth_svc
        from services import llm_profiles as llm_prof
        from services import panel_controls as pc
        from services import personas as persona_svc
        from timeutil import format_deadline_display, format_trigger_time_iran

        uname = ""
        try:
            uname = (get_bot_identity().get("username") or "").strip()
        except Exception:
            pass

        vrem = pc.vip_remaining(uid)
        prog = growth_svc.referral_progress(uid)
        ref_link = f"https://t.me/{uname}?start=ref_{uid}" if uname else ""

        today = pc.today_iran_str()
        usage_map = db_repo.get_user_daily_usage(uid, today)
        chat_used = int(usage_map.get("chat", 0))
        chat_limit = pc.effective_daily_limit(uid, "chat")
        chat_bonus = pc.get_bonus_quota_today(uid)

        active_persona = persona_svc.get_user_persona(uid)
        persona_options = [
            {
                "key": k,
                "emoji": persona_svc.PERSONAS[k]["emoji"],
                "title": persona_svc.PERSONAS[k]["title"],
                "short_desc": persona_svc.PERSONAS[k]["short_desc"],
            }
            for k in persona_svc.PERSONA_ORDER
        ]

        is_priv_vip = _is_admin(uid) or pc.is_vip(uid)
        cur_model_pid = llm_prof.get_user_model_profile_id(uid)
        global_model = agnes.get_active_config().get("chat_model", "default")
        sel_profiles = llm_prof.list_selectable_profiles(include_admin=_is_admin(uid))
        model_items = [
            {
                "id": p["id"],
                "name": p["name"],
                "model": p["model"],
                "access": p.get("access", "admin"),
                "locked": p.get("access") == "vip" and not is_priv_vip,
            }
            for p in sel_profiles
        ]

        todo_rows = db_repo.get_active_todos(str(uid))[:15]
        todos = [
            {
                "id": int(r[0]),
                "text": str(r[1]),
                "priority": str(r[2] or "Normal"),
                "category": str(r[3] or "General"),
                "deadline": format_deadline_display(r[5]) if r[5] else "",
            }
            for r in todo_rows
        ]
        rem_rows = db_repo.get_pending_reminders(str(uid))[:10]
        reminders = [
            {
                "id": int(r[0]),
                "text": str(r[3]),
                "trigger": format_trigger_time_iran(r[4]) if r[4] else "",
                "recurrence": str(r[5] or "none"),
            }
            for r in rem_rows
        ]
        facts = list(db_repo.list_user_facts_scoped(uid, source_chat_id=str(uid)))[:25]

        return {
            "ok": True,
            "vip": {
                "active": bool(is_priv_vip),
                "permanent": vrem < 0 or _is_admin(uid),
                "remaining_seconds": max(0, vrem),
                "status_label": growth_svc.format_vip_status_fa(uid),
            },
            "quota": {
                "chat_used": chat_used,
                "chat_limit": chat_limit,
                "chat_bonus": chat_bonus,
            },
            "referrals": {**prog, "link": ref_link},
            "persona": {"active": active_persona, "options": persona_options},
            "models": {
                "active_id": cur_model_pid,
                "global_model": global_model,
                "items": model_items,
            },
            "todos": todos,
            "reminders": reminders,
            "facts": facts,
        }

    @app.post("/api/me/persona")
    async def set_my_persona(request: Request, authorization: Optional[str] = Header(default=None)):
        user = _require_tg_user(authorization)
        if not user:
            return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        try:
            body = await request.json()
        except Exception:
            body = {}
        from services import personas as persona_svc

        key = str(body.get("key") or "").strip().lower()
        if not persona_svc.is_valid_persona(key):
            return JSONResponse({"ok": False, "error": "invalid_persona"}, status_code=400)
        persona_svc.set_user_persona(int(user["user_id"]), key)
        return {"ok": True, "active": key}

    @app.post("/api/me/model")
    async def set_my_model(request: Request, authorization: Optional[str] = Header(default=None)):
        user = _require_tg_user(authorization)
        if not user:
            return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        try:
            body = await request.json()
        except Exception:
            body = {}
        from services import llm_profiles as llm_prof

        uid = int(user["user_id"])
        pid = str(body.get("profile_id") or "").strip()
        if not pid or pid == "default":
            llm_prof.set_user_model_profile_id(uid, None)
            return {"ok": True, "active_id": ""}
        prof = llm_prof.get_profile(pid)
        if not prof:
            return JSONResponse({"ok": False, "error": "not_found"}, status_code=404)
        if not llm_prof.user_can_use_profile(uid, prof):
            return JSONResponse({"ok": False, "error": "vip_required"}, status_code=403)
        llm_prof.set_user_model_profile_id(uid, pid)
        return {"ok": True, "active_id": pid}

    @app.post("/api/me/redeem")
    async def redeem_my_code(request: Request, authorization: Optional[str] = Header(default=None)):
        user = _require_tg_user(authorization)
        if not user:
            return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        try:
            body = await request.json()
        except Exception:
            body = {}
        from services import growth as growth_svc
        from services import panel_settings as ps

        uid = int(user["user_id"])
        res = growth_svc.redeem_code_for_user(uid, str(body.get("code") or ""))
        if res["ok"]:
            ps.audit(uid, "redeem_code_web", res["code"], f"days={res['vip_days']}")
        return {"ok": res["ok"], "reason": res["reason"], "message": res["message"]}

    @app.post("/api/me/todo/{todo_id}/done")
    async def complete_my_todo(todo_id: int, authorization: Optional[str] = Header(default=None)):
        user = _require_tg_user(authorization)
        if not user:
            return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        uid = int(user["user_id"])
        row = db_repo.get_todo_by_id(todo_id)
        if not row or str(row[1]) != str(uid):
            return JSONResponse({"ok": False, "error": "not_found"}, status_code=404)
        db_repo.mark_todo_done(todo_id)
        return {"ok": True, "id": todo_id}

    @app.delete("/api/me/fact/{idx}")
    async def delete_my_fact(idx: int, authorization: Optional[str] = Header(default=None)):
        user = _require_tg_user(authorization)
        if not user:
            return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        uid = int(user["user_id"])
        facts = list(db_repo.list_user_facts_scoped(uid, source_chat_id=str(uid)))
        if idx < 0 or idx >= len(facts):
            return JSONResponse({"ok": False, "error": "not_found"}, status_code=404)
        db_repo.delete_user_fact(uid, facts[idx])
        return {"ok": True}

    # ------------------------------------------------------------------
    # Owner-Only Web Admin Dashboard API (/api/admin/*)
    # ------------------------------------------------------------------
    @app.get("/api/admin/overview")
    async def admin_overview(authorization: Optional[str] = Header(default=None)):
        owner = _require_owner_user(authorization)
        if not owner:
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        from datetime import timedelta
        from ai import agnes, agnes_vision
        from config import IRAN_OFFSET_SECONDS
        from metrics import METRICS, _START_TIME
        from services import growth as growth_svc
        from services import llm_profiles as llm_prof
        from services import panel_controls as pc
        from services import panel_settings as ps
        from timeutil import iran_now
        import time as _time

        now_ir = iran_now()
        today_s = now_ir.strftime("%Y-%m-%d")
        cutoff_s = (now_ir - timedelta(days=6)).strftime("%Y-%m-%d")

        usage = db_repo.get_llm_usage_summary(today_s, cutoff_s)
        pay_count, pay_stars = db_repo.star_payment_stats()
        total_refs = db_repo.total_referrals_count()
        vip_count = len(pc.get_vip_ids())

        # Daily user messages (last 7 days)
        daily_msgs = []
        try:
            offset = f"+{int(IRAN_OFFSET_SECONDS)} seconds"
            rows = db_repo._connect().execute(
                "SELECT date(timestamp, ?) AS day, COUNT(*) FROM messages "
                "WHERE timestamp > datetime('now', '-7 days') AND role = 'user' "
                "AND chat_id NOT LIKE 'debate\\_%' ESCAPE '\\' "
                "AND chat_id NOT LIKE 'tldr\\_%' ESCAPE '\\' "
                "GROUP BY day ORDER BY day ASC",
                (offset,),
            ).fetchall()
            daily_msgs = [{"day": str(r[0]), "count": int(r[1])} for r in rows]
        except Exception:
            pass

        # Active chats 1d / 7d
        activity = {}
        for days in (1, 7, 30):
            try:
                counts = dict(db_repo._connect().execute(
                    "SELECT type, COUNT(*) FROM known_chats "
                    "WHERE last_seen > datetime('now', ?) GROUP BY type",
                    (f"-{days} days",),
                ).fetchall())
                activity[f"d{days}"] = {
                    "users": int(counts.get("private", 0)),
                    "groups": int(counts.get("group", 0) + counts.get("supergroup", 0)),
                }
            except Exception:
                activity[f"d{days}"] = {"users": 0, "groups": 0}

        active_ids = llm_prof.get_active_ids()
        profiles = [
            {
                "id": p["id"],
                "name": p["name"],
                "model": p["model"],
                "host": llm_prof.endpoint_host(p["endpoint"]),
                "masked_key": llm_prof.mask_api_key(p["api_key"]),
                "access": p.get("access", "admin"),
            }
            for p in llm_prof.list_profiles()
        ]
        _feat_labels = {
            "chat": "چت AI", "pic": "ساخت تصویر", "tr": "ترجمه", "tldr": "خلاصه گروه",
            "instagram": "اینستاگرام", "youtube": "یوتیوب", "debate": "مناظره",
            "inline": "اینلاین", "guest": "حالت مهمان", "reminders": "یادآور/تسک",
            "relay": "ریلی اینستا", "miniapp": "سالن بازی",
        }
        features = [
            {"key": k, "label": _feat_labels.get(k, k), "enabled": ps.feature_enabled(k)}
            for k in ps.FEATURES
        ]
        codes = [
            {
                "code": str(r[0]),
                "vip_days": int(r[1]),
                "max_uses": int(r[2]),
                "used_count": int(r[3]),
            }
            for r in db_repo.list_redeem_codes(limit=12)
        ]
        audit = [
            {
                "id": int(r[0]),
                "admin_id": int(r[1]),
                "action": str(r[2]),
                "target": str(r[3] or ""),
                "result": str(r[4] or ""),
                "created_at": str(r[5] or ""),
            }
            for r in db_repo.list_panel_audit(limit=15, offset=0)
        ]
        return {
            "ok": True,
            "uptime_s": int(_time.time() - _START_TIME),
            "maintenance": ps.maintenance_active(),
            "stars_enabled": growth_svc.stars_enabled(),
            "kpis": {
                "arena_online": len(active_hub.clients),
                "arena_rooms": len(active_hub.rooms),
                "vip_count": vip_count,
                "stars_total": pay_stars,
                "stars_orders": pay_count,
                "referrals_total": total_refs,
                "handled": int(METRICS.get("handled", 0)),
                "llm_errors": int(METRICS.get("llm_errors", 0)),
                "llm_failovers": int(METRICS.get("llm_failovers", 0)),
            },
            "activity": activity,
            "daily_msgs": daily_msgs,
            "usage": {
                "today": {"requests": usage["today"][0], "prompt_tokens": usage["today"][1], "completion_tokens": usage["today"][2]},
                "window": {"requests": usage["window"][0], "prompt_tokens": usage["window"][1], "completion_tokens": usage["window"][2]},
                "est_usd_today": llm_prof.estimate_usage_usd(usage["today"][1], usage["today"][2]),
                "est_usd_window": llm_prof.estimate_usage_usd(usage["window"][1], usage["window"][2]),
                "by_model": [{"model": m, "requests": r, "tokens": pin + pout} for m, r, pin, pout in usage["by_model"]],
                "by_feature": [{"feature": f, "requests": r, "tokens": pin + pout} for f, r, pin, pout in usage["by_feature"]],
            },
            "fsub": {
                "enabled": pc.fsub_enabled(),
                "scope": pc.fsub_scope(),
                "channels": pc.get_fsub_channels(),
            },
            "llm": {
                "chat_model": agnes.get_active_config()["chat_model"],
                "decision_model": llm_prof.resolve_decision_client(fallback=agnes).get_active_config()["chat_model"],
                "vision_model": agnes_vision.get_active_config()["chat_model"],
                "fallback": agnes.get_fallback_config(),
                "active_ids": active_ids,
                "profiles": profiles,
            },
            "features": features,
            "codes": codes,
            "audit": audit,
        }

    @app.post("/api/admin/llm/switch")
    async def admin_llm_switch(request: Request, authorization: Optional[str] = Header(default=None)):
        owner = _require_owner_user(authorization)
        if not owner:
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        try:
            body = await request.json()
        except Exception:
            body = {}
        from services import llm_profiles as llm_prof
        from services import panel_settings as ps

        target = str(body.get("target") or "chat")
        pid = str(body.get("profile_id") or "").strip() or None
        try:
            p = llm_prof.switch_profile(target, pid)
        except ValueError as e:
            return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
        ps.audit(owner["user_id"], f"web_llm_switch_{target}", pid or "default", p["model"] if p else "default")
        return {"ok": True}

    @app.post("/api/admin/llm/fallback")
    async def admin_llm_fallback(request: Request, authorization: Optional[str] = Header(default=None)):
        owner = _require_owner_user(authorization)
        if not owner:
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        try:
            body = await request.json()
        except Exception:
            body = {}
        from services import llm_profiles as llm_prof
        from services import panel_settings as ps

        pid = str(body.get("profile_id") or "").strip() or None
        try:
            p = llm_prof.set_fallback_profile(pid)
        except ValueError as e:
            return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
        ps.audit(owner["user_id"], "web_llm_fallback", pid or "none", p["model"] if p else "cleared")
        return {"ok": True}

    @app.post("/api/admin/shop/code")
    async def admin_shop_code(request: Request, authorization: Optional[str] = Header(default=None)):
        owner = _require_owner_user(authorization)
        if not owner:
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        try:
            body = await request.json()
        except Exception:
            body = {}
        from services import growth as growth_svc
        from services import panel_settings as ps

        try:
            days = int(body.get("days", 7))
            max_uses = int(body.get("max_uses", 1))
            custom = str(body.get("code") or "").strip()
            code = growth_svc.generate_redeem_code(
                vip_days=days, max_uses=max_uses, created_by=owner["user_id"], custom_code=custom,
            )
        except (ValueError, TypeError) as e:
            return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
        ps.audit(owner["user_id"], "web_shop_code_create", code, f"days={days} max={max_uses}")
        return {"ok": True, "code": code}

    @app.post("/api/admin/maintenance")
    async def admin_toggle_maintenance(request: Request, authorization: Optional[str] = Header(default=None)):
        owner = _require_owner_user(authorization)
        if not owner:
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        from services import panel_settings as ps

        nxt = not ps.maintenance_active()
        ps.set_setting("maintenance.enabled", "1" if nxt else "0")
        ps.audit(owner["user_id"], "web_maintenance", "", "on" if nxt else "off")
        return {"ok": True, "maintenance": nxt}

    @app.post("/api/admin/feature")
    async def admin_toggle_feature(request: Request, authorization: Optional[str] = Header(default=None)):
        owner = _require_owner_user(authorization)
        if not owner:
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        try:
            body = await request.json()
        except Exception:
            body = {}
        from services import panel_settings as ps

        feat = str(body.get("feature") or "").strip()
        if feat not in ps.FEATURES:
            return JSONResponse({"ok": False, "error": "bad_feature"}, status_code=400)
        nxt = not ps.feature_enabled(feat)
        ps.set_feature(feat, nxt)
        ps.audit(owner["user_id"], "web_feature_toggle", feat, "on" if nxt else "off")
        return {"ok": True, "feature": feat, "enabled": nxt}

    @app.post("/api/admin/fsub/toggle")
    async def admin_fsub_toggle(request: Request, authorization: Optional[str] = Header(default=None)):
        owner = _require_owner_user(authorization)
        if not owner:
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        from services import panel_controls as pc
        from services import panel_settings as ps

        nxt = not pc.fsub_enabled()
        if nxt and not pc.get_fsub_channels():
            return JSONResponse(
                {"ok": False, "error": "ابتدا حداقل یک کانال اضافه کنید."},
                status_code=400,
            )
        pc.set_fsub_enabled(nxt)
        ps.audit(owner["user_id"], "web_fsub_toggle", "", "on" if nxt else "off")
        return {"ok": True, "enabled": nxt}

    @app.post("/api/admin/fsub/scope")
    async def admin_fsub_scope(request: Request, authorization: Optional[str] = Header(default=None)):
        owner = _require_owner_user(authorization)
        if not owner:
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        from services import panel_controls as pc
        from services import panel_settings as ps

        nxt = "all" if pc.fsub_scope() == "private" else "private"
        pc.set_fsub_scope(nxt)
        ps.audit(owner["user_id"], "web_fsub_scope", "", nxt)
        return {"ok": True, "scope": nxt}

    @app.post("/api/admin/fsub/add")
    async def admin_fsub_add(request: Request, authorization: Optional[str] = Header(default=None)):
        owner = _require_owner_user(authorization)
        if not owner:
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        try:
            body = await request.json()
        except Exception:
            body = {}
        raw = str(body.get("channel") or "").strip()
        if not raw:
            return JSONResponse({"ok": False, "error": "یوزرنیم یا آیدی کانال را وارد کنید."}, status_code=400)
        from bots import bot as tg_bot
        from services import panel_controls as pc
        from services import panel_settings as ps

        try:
            info = pc.verify_channel_for_fsub(tg_bot, raw)
            pc.add_fsub_channel(info["chat_id"], info["title"], info["url"])
        except ValueError as e:
            return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
        ps.audit(owner["user_id"], "web_fsub_add", info["chat_id"], info["title"])
        return {"ok": True, "channel": info}

    @app.post("/api/admin/fsub/remove")
    async def admin_fsub_remove(request: Request, authorization: Optional[str] = Header(default=None)):
        owner = _require_owner_user(authorization)
        if not owner:
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        try:
            body = await request.json()
        except Exception:
            body = {}
        from services import panel_controls as pc
        from services import panel_settings as ps

        try:
            idx = int(body.get("index", -1))
        except (TypeError, ValueError):
            return JSONResponse({"ok": False, "error": "index نامعتبر"}, status_code=400)
        removed = pc.remove_fsub_channel(idx)
        if not removed:
            return JSONResponse({"ok": False, "error": "کانال پیدا نشد."}, status_code=404)
        if not pc.get_fsub_channels() and pc.fsub_enabled():
            pc.set_fsub_enabled(False)
        ps.audit(owner["user_id"], "web_fsub_del", removed["chat_id"], removed["title"])
        return {"ok": True, "removed": removed}

    @app.post("/api/admin/broadcast")
    async def admin_broadcast(request: Request, authorization: Optional[str] = Header(default=None)):
        owner = _require_owner_user(authorization)
        if not owner:
            return JSONResponse({"ok": False, "error": "forbidden"}, status_code=403)
        try:
            body = await request.json()
        except Exception:
            body = {}
        target = str(body.get("target") or "users").strip().lower()
        text = str(body.get("text") or "").strip()
        if target not in ("users", "groups", "both"):
            return JSONResponse({"ok": False, "error": "مقصد نامعتبر است."}, status_code=400)
        if not text or len(text) > 3500:
            return JSONResponse(
                {"ok": False, "error": "متن پیام باید بین ۱ تا ۳۵۰۰ کاراکتر باشد."},
                status_code=400,
            )

        import threading
        import time as _time
        from bots import bot as tg_bot
        from db import fetch_all_group_ids, fetch_all_user_ids
        from handlers.shared import get_cached_ban_ids
        from services import panel_settings as ps

        banned = get_cached_ban_ids()
        targets = []
        seen = set()
        if target in ("users", "both"):
            for uid in fetch_all_user_ids():
                if uid not in banned and uid not in seen:
                    seen.add(uid)
                    targets.append(uid)
        if target in ("groups", "both"):
            for gid in fetch_all_group_ids():
                if gid not in seen:
                    seen.add(gid)
                    targets.append(gid)

        ps.audit(owner["user_id"], "web_broadcast", target, f"queued={len(targets)}")

        def _send_all(chat_ids, msg_text):
            sent = 0
            failed = 0
            for cid in chat_ids:
                try:
                    tg_bot.send_message(cid, msg_text)
                    sent += 1
                except Exception:
                    failed += 1
                _time.sleep(0.07)
            log.info("Web broadcast finished: target=%s sent=%d failed=%d", target, sent, failed)

        if targets:
            threading.Thread(
                target=_send_all, args=(targets, text), daemon=True, name="web-broadcast",
            ).start()
        return {"ok": True, "total": len(targets)}

    # ------------------------------------------------------------------
    # Multiplexed WebSocket (/ws)
    # ------------------------------------------------------------------
    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket, token: str = Query(default="")):
        # Accept first so custom close codes (4401/4403/4409) reach browser clients cleanly
        # AND support first-frame `{"type":"auth","token":"..."}` so bearer tokens stay out of URL logs.
        await ws.accept()
        raw_tok = token
        if not raw_tok:
            try:
                first = await asyncio.wait_for(ws.receive_json(), timeout=5.0)
                if isinstance(first, dict) and first.get("type") == "auth":
                    raw_tok = str(first.get("token") or "")
            except Exception:
                await ws.close(code=4401)
                return

        user = verify_token(token_fn(), raw_tok)
        if not user:
            await ws.close(code=4401)
            return
        if _access_block_reason(user["user_id"]):
            await ws.close(code=4403)
            return

        async def _send(payload: Dict[str, Any]) -> None:
            await ws.send_json(payload)

        async def _close(code: int = 1000) -> None:
            await ws.close(code=code)

        client = Client(
            user_id=user["user_id"],
            name=user["name"],
            scope=user["scope"],
            send=_send,
            close=_close,
        )
        await active_hub.connect(client)
        exp_ts = int(user.get("exp") or 0)
        try:
            while True:
                msg = await ws.receive_json()
                if exp_ts and time.time() > exp_ts:
                    await ws.close(code=4401)
                    break
                if _access_block_reason(user["user_id"]):
                    await ws.close(code=4403)
                    break
                await active_hub.handle(client, msg)
        except WebSocketDisconnect:
            pass
        except Exception:
            log.debug("WS closed for user %s", user["user_id"], exc_info=True)
        finally:
            await active_hub.disconnect(client)

    # ------------------------------------------------------------------
    # Legacy score endpoints (kept for backward compatibility)
    # ------------------------------------------------------------------
    @app.post("/api/submit")
    async def submit_legacy(request: Request):
        try:
            data = await request.json()
        except Exception:
            return JSONResponse({"ok": False, "error": "bad json"}, status_code=400)
        if not isinstance(data, dict):
            return JSONResponse({"ok": False, "error": "bad json"}, status_code=400)
        user = validate_telegram_init_data(token_fn(), data.get("initData"))
        if not user:
            return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        blocked = _access_block_reason(user["user_id"])
        if blocked:
            code, err, msg_fa = blocked
            return JSONResponse({"ok": False, "error": err, "message": msg_fa}, status_code=code)
        game = str(data.get("game") or "")
        if not _GAME_RE.fullmatch(game):
            return JSONResponse({"ok": False, "error": "bad game"}, status_code=400)
        score = data.get("score")
        if not isinstance(score, int) or isinstance(score, bool) or not 0 <= score <= _MAX_SCORE:
            return JSONResponse({"ok": False, "error": "bad score"}, status_code=400)
        scope = user["scope"]
        best, is_new = db_repo.upsert_miniapp_score(scope, user["user_id"], game, score, user["name"])
        rank, _ = db_repo.miniapp_user_rank(scope, user["user_id"], game)
        return {
            "ok": True,
            "game": game,
            "scope": scope,
            "title": db_repo.miniapp_scope_title(scope),
            "best": best,
            "new_best": is_new,
            "rank": rank,
        }

    @app.post("/api/leaderboard")
    async def legacy_leaderboard(request: Request):
        try:
            data = await request.json()
        except Exception:
            return JSONResponse({"ok": False, "error": "bad json"}, status_code=400)
        if not isinstance(data, dict):
            return JSONResponse({"ok": False, "error": "bad json"}, status_code=400)
        user = validate_telegram_init_data(token_fn(), data.get("initData"))
        if not user:
            return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
        blocked = _access_block_reason(user["user_id"])
        if blocked:
            code, err, msg_fa = blocked
            return JSONResponse({"ok": False, "error": err, "message": msg_fa}, status_code=code)
        game = str(data.get("game") or "")
        if not _GAME_RE.fullmatch(game):
            return JSONResponse({"ok": False, "error": "bad game"}, status_code=400)
        scope = user["scope"]
        rows = db_repo.miniapp_leaderboard(scope, game, 20)
        rank, best = db_repo.miniapp_user_rank(scope, user["user_id"], game)
        return {
            "ok": True,
            "game": game,
            "scope": scope,
            "title": db_repo.miniapp_scope_title(scope)
            or ("رتبه‌بندی سراسری" if scope == "global" else "جدول این گروه"),
            "rows": [{"uid": r[0], "name": r[1], "best": r[2], "plays": r[3]} for r in rows],
            "you": {"rank": rank, "best": best},
        }

    # ------------------------------------------------------------------
    # Built unified SPA (miniapp/static)
    # ------------------------------------------------------------------
    @app.get("/{path:path}")
    async def serve_spa(path: str = ""):
        clean = path.lstrip("/")
        if clean.startswith("api/") or clean.startswith("ws"):
            return JSONResponse({"ok": False, "error": "not found"}, status_code=404)

        if clean:
            candidate = os.path.normpath(os.path.join(sdir, clean))
            if candidate.startswith(sdir + os.sep) and os.path.isfile(candidate):
                ext = os.path.splitext(candidate)[1].lower()
                headers = {}
                if clean.startswith("assets/"):
                    headers["Cache-Control"] = "public, max-age=31536000, immutable"
                else:
                    headers["Cache-Control"] = "no-cache"
                return FileResponse(
                    candidate,
                    media_type=_CONTENT_TYPES.get(ext, "application/octet-stream"),
                    headers=headers,
                )
            # Reject direct requests for missing asset files instead of returning HTML
            if "." in os.path.basename(clean):
                return JSONResponse({"ok": False, "error": "not found"}, status_code=404)

        index_file = os.path.join(sdir, "index.html")
        if os.path.isfile(index_file):
            return FileResponse(
                index_file,
                media_type="text/html; charset=utf-8",
                headers={"Cache-Control": "no-cache"},
            )
        return JSONResponse({"ok": False, "error": "frontend_not_built"}, status_code=404)

    return app


app = create_app()

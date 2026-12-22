"""Runtime LLM endpoint & model profile manager for `/admin`.

Stores owner-managed OpenAI-compatible profiles in `panel_settings`:
- `llm.profiles`       : JSON list of `{id, name, endpoint, api_key, model, created_at}`
- `llm.active.chat`    : active profile ID for main chat (`ai.agnes`), or `""` for `.env` default
- `llm.active.vision`  : active profile ID for vision (`ai.agnes_vision`), or `""` for `.env` default

Never logs or returns raw API keys in UI/audit strings — always use `mask_api_key()`.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import logging
import re
import secrets
import time
from urllib.parse import urlparse

from ai import AgnesClient, agnes, agnes_decision, agnes_vision
from config import AGNES_BASE
from infra import HTTP, _image_headers
from services import panel_settings as ps

log = logging.getLogger("L-bot")

PROFILES_KEY = "llm.profiles"
ACTIVE_CHAT_KEY = "llm.active.chat"
ACTIVE_DECISION_KEY = "llm.active.decision"
ACTIVE_VISION_KEY = "llm.active.vision"
ACTIVE_IMAGE_KEY = "llm.active.image"
FALLBACK_CHAT_KEY = "llm.fallback.chat"
MAX_LLM_PROFILES = 25
ACCESS_LEVELS = ("admin", "vip", "free")
_USER_CLIENT_CACHE = {}  # (pid, endpoint, model, api_key) -> AgnesClient

_CLOUDFLARE_AI_RE = re.compile(
    r"^(https?://api\.cloudflare\.com/client/v4/accounts/[^/]+/ai)(?:/.*)?$",
    re.IGNORECASE,
)

CLOUDFLARE_IMAGE_MODELS = (
    "@cf/black-forest-labs/flux-1-schnell",
    "@cf/black-forest-labs/flux-2-klein-4b",
    "@cf/black-forest-labs/flux-2-klein-9b",
    "@cf/black-forest-labs/flux-2-dev",
    "@cf/leonardo/lucid-origin",
    "@cf/leonardo/phoenix-1.0",
)

_CLOUDFLARE_DEPRECATED_IMAGE_MODELS = frozenset({
    "@cf/bytedance/stable-diffusion-xl-lightning",
    "@cf/stabilityai/stable-diffusion-xl-base-1.0",
    "@cf/lykon/dreamshaper-8-lcm",
})

_IMAGE_MODEL_TOKENS = (
    "flux", "dall-e", "dalle", "imagen", "sdxl", "stable-diffusion", "dreamshaper",
    "lucid-origin", "phoenix", "midjourney", "ideogram", "recraft", "seedream",
    "gpt-image", "qwen-image", "cogview", "image-", "-image", "text-to-image",
)


def extract_cloudflare_ai_base(endpoint: str) -> str | None:
    """Extract `https://api.cloudflare.com/client/v4/accounts/<id>/ai` if `endpoint`
    is a Cloudflare Workers AI URL (whether `/ai/v1`, `/ai/run`, or `/ai`)."""
    m = _CLOUDFLARE_AI_RE.match(str(endpoint or "").strip())
    return m.group(1) if m else None


def is_cloudflare_endpoint(endpoint: str) -> bool:
    return extract_cloudflare_ai_base(endpoint) is not None

_NON_CHAT_MODEL_TOKENS = (
    "embedding", "embed-", "-embed", "whisper", "tts-", "-tts", "dall-e",
    "moderation", "rerank", "imagen", "veo-", "lyria", "speech", "transcribe",
    "realtime", "babbage", "davinci", "text-similarity", "text-search",
    "code-search", "aqa", "audio-preview",
)


def normalize_endpoint(raw: str) -> str:
    """Validate and normalize an OpenAI-compatible base URL."""
    url = str(raw or "").strip()
    if not url or len(url) > 300 or any(ch.isspace() for ch in url):
        raise ValueError("آدرس Endpoint نامعتبر است (نباید خالی یا شامل فاصله باشد).")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("آدرس Endpoint باید با http:// یا https:// شروع شود و دامنه معتبر داشته باشد.")
    url = url.rstrip("/")
    for suffix in ("/chat/completions", "/images/generations"):
        if url.lower().endswith(suffix):
            url = url[:-len(suffix)].rstrip("/")
    return url


def endpoint_host(url: str) -> str:
    try:
        return urlparse(str(url or "")).netloc or str(url)[:30]
    except Exception:
        return str(url or "")[:30]


def mask_api_key(key: str) -> str:
    k = str(key or "").strip()
    if not k:
        return "بدون کلید"
    if len(k) <= 8:
        return "••••"
    return f"{k[:4]}•••{k[-4:]}"


def _parse_profiles(raw) -> list[dict]:
    if not raw:
        return []
    try:
        items = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return []
    if not isinstance(items, list):
        return []
    out = []
    for it in items[:MAX_LLM_PROFILES]:
        if not isinstance(it, dict):
            continue
        pid = str(it.get("id") or "").strip()
        ep = str(it.get("endpoint") or "").strip()
        model = str(it.get("model") or "").strip()
        if not (pid and ep and model):
            continue
        access = str(it.get("access") or "admin").strip().lower()
        if access not in ACCESS_LEVELS:
            access = "admin"
        kind = str(it.get("kind") or "chat").strip().lower()
        if kind not in ("chat", "image"):
            kind = "chat"
        out.append({
            "id": pid,
            "name": str(it.get("name") or "").strip()[:60] or model[:60],
            "endpoint": ep,
            "api_key": str(it.get("api_key") or ""),
            "model": model[:120],
            "access": access,
            "kind": kind,
            "created_at": int(it.get("created_at") or 0),
        })
    return out


def list_profiles() -> list[dict]:
    return _parse_profiles(ps.get_setting(PROFILES_KEY, None))


def list_saved_endpoints() -> list[dict]:
    """Return unique saved `(endpoint, api_key)` combos across existing profiles so the
    admin can reuse an already-configured endpoint (e.g. Cloudflare) without re-typing keys."""
    seen = set()
    out = []
    for p in list_profiles():
        key = (p["endpoint"], p["api_key"])
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "sample_pid": p["id"],
            "endpoint": p["endpoint"],
            "api_key": p["api_key"],
            "host": endpoint_host(p["endpoint"]),
            "masked_key": mask_api_key(p["api_key"]),
            "is_cloudflare": is_cloudflare_endpoint(p["endpoint"]),
        })
    return out


def _save_profiles(items: list[dict]) -> None:
    ps.set_setting(PROFILES_KEY, json.dumps(items[:MAX_LLM_PROFILES], ensure_ascii=False))


def get_profile(pid: str) -> dict | None:
    pid = str(pid or "").strip()
    for p in list_profiles():
        if p["id"] == pid:
            return p
    return None


def add_profile(endpoint: str, api_key: str, model: str, name: str = "", kind: str = "chat") -> dict:
    """Validate and save a new endpoint + API key + model profile (`kind`: 'chat' or 'image')."""
    items = list_profiles()
    if len(items) >= MAX_LLM_PROFILES:
        raise ValueError(f"حداکثر {MAX_LLM_PROFILES} پروفایل مدل قابل ذخیره است.")
    norm_ep = normalize_endpoint(endpoint)
    raw_model = str(model or "").strip()
    if "|" in raw_model and not name:
        n_part, m_part = raw_model.split("|", 1)
        name = n_part.strip()
        raw_model = m_part.strip()
    if not raw_model or len(raw_model) > 120 or "\n" in raw_model or "\r" in raw_model:
        raise ValueError("نام مدل نامعتبر است (۱ تا ۱۲۰ کاراکتر).")
    clean_key = str(api_key or "").strip()
    if clean_key.lower() in ("-", "none", "null", "ندارد"):
        clean_key = ""
    if len(clean_key) > 512 or "\n" in clean_key or "\r" in clean_key:
        raise ValueError("کلید API نامعتبر است.")
    clean_kind = str(kind or "chat").strip().lower()
    if clean_kind not in ("chat", "image"):
        clean_kind = "chat"
    clean_name = (str(name or "").strip()[:60]) or f"{raw_model} ({endpoint_host(norm_ep)})"[:60]

    pid = f"p_{secrets.token_hex(4)}"
    entry = {
        "id": pid,
        "name": clean_name,
        "endpoint": norm_ep,
        "api_key": clean_key,
        "model": raw_model,
        "access": "admin",
        "kind": clean_kind,
        "created_at": int(time.time()),
    }
    items.append(entry)
    _save_profiles(items)
    return entry


def set_profile_access(pid: str, access: str) -> dict:
    """Set profile visibility tier: 'admin' (owner default only), 'vip', or 'free'."""
    acc = str(access or "").strip().lower()
    if acc not in ACCESS_LEVELS:
        raise ValueError(f"Invalid access level: {access}")
    items = list_profiles()
    target = None
    for p in items:
        if p["id"] == pid:
            p["access"] = acc
            target = p
            break
    if target is None:
        raise ValueError("پروفایل پیدا نشد.")
    _save_profiles(items)
    return target


def list_selectable_profiles(include_admin: bool = False) -> list[dict]:
    """Chat profiles exposed in the user-facing `/model` picker (excludes pure image models)."""
    out = []
    for p in list_profiles():
        if p.get("kind") == "image":
            continue
        acc = p.get("access", "admin")
        if include_admin or acc in ("vip", "free"):
            out.append(p)
    return out


def get_user_model_profile_id(user_id: int) -> str:
    try:
        return str(ps.get_setting(f"llm.user_model.{int(user_id)}", "") or "").strip()
    except Exception:
        return ""


def set_user_model_profile_id(user_id: int, pid: str | None) -> None:
    uid = int(user_id)
    pid_s = str(pid or "").strip()
    if not pid_s:
        ps.delete_setting(f"llm.user_model.{uid}")
    else:
        ps.set_setting(f"llm.user_model.{uid}", pid_s)


def user_can_use_profile(user_id: int, prof: dict) -> bool:
    if not prof:
        return False
    from handlers.shared import is_admin
    from services import panel_controls as pc

    if is_admin(user_id):
        return True
    acc = prof.get("access", "admin")
    if acc == "free":
        return True
    if acc == "vip":
        return pc.is_vip(user_id)
    return False


def resolve_chat_client_for_user(user_id: int):
    """Return `(client_or_None, model_name_or_None)` for `user_id`.
    Returns `(None, None)` when the user is on the global default `agnes` client
    (or if their VIP expired / profile was deleted)."""
    pid = get_user_model_profile_id(user_id)
    if not pid:
        return None, None
    prof = get_profile(pid)
    if not prof or not user_can_use_profile(user_id, prof):
        return None, None
    cache_key = (prof["id"], prof["endpoint"], prof["model"], prof["api_key"])
    client = _USER_CLIENT_CACHE.get(cache_key)
    if client is None:
        def _hdrs(k=prof["api_key"]):
            if k:
                return {"Authorization": f"Bearer {k}", "Content-Type": "application/json"}
            return {"Content-Type": "application/json"}

        client = AgnesClient(
            HTTP, prof["endpoint"], AGNES_BASE, _hdrs, _image_headers,
            chat_model=prof["model"],
        )
        client.configure(chat_base=prof["endpoint"], chat_model=prof["model"], api_key=prof["api_key"])
        fb_pid = get_active_ids().get("fallback")
        if fb_pid and fb_pid != prof["id"]:
            fb_p = get_profile(fb_pid)
            if fb_p:
                client.set_fallback(fb_p["endpoint"], fb_p["model"], fb_p["api_key"])
        if len(_USER_CLIENT_CACHE) > 64:
            _USER_CLIENT_CACHE.clear()
        _USER_CLIENT_CACHE[cache_key] = client
    return client, prof["model"]


def delete_profile(pid: str) -> dict | None:
    pid = str(pid or "").strip()
    items = list_profiles()
    removed = None
    kept = []
    for p in items:
        if p["id"] == pid and removed is None:
            removed = p
        else:
            kept.append(p)
    if removed is None:
        return None
    _save_profiles(kept)
    active = get_active_ids()
    if active["chat"] == pid:
        switch_profile("chat", None)
    if active.get("decision") == pid:
        switch_profile("decision", None)
    if active["vision"] == pid:
        switch_profile("vision", None)
    if active.get("image") == pid:
        switch_profile("image", None)
    if active.get("fallback") == pid:
        set_fallback_profile(None)
    return removed


def get_active_ids() -> dict:
    return {
        "chat": str(ps.get_setting(ACTIVE_CHAT_KEY, "") or "").strip(),
        "decision": str(ps.get_setting(ACTIVE_DECISION_KEY, "") or "").strip(),
        "vision": str(ps.get_setting(ACTIVE_VISION_KEY, "") or "").strip(),
        "image": str(ps.get_setting(ACTIVE_IMAGE_KEY, "") or "").strip(),
        "fallback": str(ps.get_setting(FALLBACK_CHAT_KEY, "") or "").strip(),
    }


def resolve_decision_client(fallback=None):
    """Return `agnes_decision` when an owner-configured decision/action profile
    is active; otherwise return `fallback` (default `agnes`) so decision steps
    follow the main chat model seamlessly."""
    try:
        dec_pid = get_active_ids().get("decision")
        if dec_pid and get_profile(dec_pid):
            return agnes_decision
    except Exception:
        pass
    return fallback if fallback is not None else agnes


def set_fallback_profile(pid: str | None) -> dict | None:
    """Configure or clear the automatic failover backup profile for main chat."""
    pid_s = str(pid or "").strip()
    if not pid_s:
        ps.set_setting(FALLBACK_CHAT_KEY, "")
        agnes.clear_fallback()
        _USER_CLIENT_CACHE.clear()
        return None
    prof = get_profile(pid_s)
    if not prof:
        raise ValueError("پروفایل مورد نظر پیدا نشد.")
    ps.set_setting(FALLBACK_CHAT_KEY, pid_s)
    agnes.set_fallback(prof["endpoint"], prof["model"], prof["api_key"])
    _USER_CLIENT_CACHE.clear()
    log.info("LLM chat fallback set to %s: model=%s host=%s",
             pid_s, prof["model"], endpoint_host(prof["endpoint"]))
    return prof


def _client_for(target: str):
    if target == "chat":
        return agnes, ACTIVE_CHAT_KEY
    if target == "decision":
        return agnes_decision, ACTIVE_DECISION_KEY
    if target == "vision":
        return agnes_vision, ACTIVE_VISION_KEY
    raise ValueError(f"Unknown target: {target}")


def switch_profile(target: str, pid: str | None) -> dict | None:
    """Switch `chat`, `decision`, `vision`, or `image` client to `pid`, or reset when `pid` is None/empty."""
    pid_s = str(pid or "").strip()
    if target == "image":
        if not pid_s:
            ps.set_setting(ACTIVE_IMAGE_KEY, "")
            agnes.reset_image_to_default()
            log.info("LLM image client reset to default (.env): model=%s base=%s",
                     agnes.image_model, endpoint_host(agnes.image_base))
            return None
        prof = get_profile(pid_s)
        if not prof:
            raise ValueError("پروفایل مورد نظر پیدا نشد.")
        ps.set_setting(ACTIVE_IMAGE_KEY, pid_s)
        agnes.configure_image(
            image_base=prof["endpoint"],
            image_model=prof["model"],
            api_key=prof["api_key"],
        )
        log.info("LLM image client switched to profile %s: model=%s host=%s",
                 pid_s, prof["model"], endpoint_host(prof["endpoint"]))
        return prof

    client, key = _client_for(target)
    if not pid_s:
        ps.set_setting(key, "")
        client.reset_to_default()
        log.info("LLM %s client reset to default (.env): model=%s base=%s",
                 target, client.chat_model, endpoint_host(client.chat_base))
        return None
    prof = get_profile(pid_s)
    if not prof:
        raise ValueError("پروفایل مورد نظر پیدا نشد.")
    ps.set_setting(key, pid_s)
    client.configure(
        chat_base=prof["endpoint"],
        chat_model=prof["model"],
        api_key=prof["api_key"],
    )
    log.info("LLM %s client switched to profile %s: model=%s host=%s",
             target, pid_s, prof["model"], endpoint_host(prof["endpoint"]))
    return prof


def apply_active_profiles() -> None:
    """Apply persisted active chat/decision/vision/image/fallback profiles on startup. Never raises."""
    try:
        active = get_active_ids()
        for target in ("chat", "decision", "vision"):
            pid = active.get(target)
            client, _key = _client_for(target)
            if not pid:
                client.reset_to_default()
                continue
            prof = get_profile(pid)
            if prof:
                client.configure(
                    chat_base=prof["endpoint"],
                    chat_model=prof["model"],
                    api_key=prof["api_key"],
                )
                log.info("Startup LLM %s profile applied: %s (%s @ %s)",
                         target, pid, prof["model"], endpoint_host(prof["endpoint"]))
            else:
                client.reset_to_default()
        img_pid = active.get("image")
        if img_pid:
            img_prof = get_profile(img_pid)
            if img_prof:
                agnes.configure_image(
                    image_base=img_prof["endpoint"],
                    image_model=img_prof["model"],
                    api_key=img_prof["api_key"],
                )
                log.info("Startup LLM image profile applied: %s (%s @ %s)",
                         img_pid, img_prof["model"], endpoint_host(img_prof["endpoint"]))
            else:
                agnes.reset_image_to_default()
        else:
            agnes.reset_image_to_default()
        fb_pid = active.get("fallback")
        if fb_pid:
            fb_prof = get_profile(fb_pid)
            if fb_prof:
                agnes.set_fallback(fb_prof["endpoint"], fb_prof["model"], fb_prof["api_key"])
            else:
                agnes.clear_fallback()
        else:
            agnes.clear_fallback()
    except Exception:
        log.warning("apply_active_profiles failed", exc_info=True)


def test_profile(pid: str, timeout: int = 20) -> dict:
    """Probe endpoint + key + model (uses image-generation probe for image profiles,
    `/chat/completions` probe for chat/vision profiles)."""
    prof = get_profile(pid)
    if not prof:
        return {"ok": False, "latency_ms": 0, "status": None, "reply": "", "error": "پروفایل پیدا نشد."}

    is_img = (prof.get("kind") == "image") or (get_active_ids().get("image") == pid)
    if is_img:
        t0 = time.monotonic()
        try:
            probe_client = AgnesClient(HTTP, prof["endpoint"], prof["endpoint"], lambda: {}, lambda: {})
            probe_client.configure_image(
                image_base=prof["endpoint"],
                image_model=prof["model"],
                api_key=prof["api_key"],
            )
            r = probe_client.generate_image("minimal blue circle on white background", probe=True)
            ms = int((time.monotonic() - t0) * 1000)
            if r.status_code == 200:
                img_b = probe_client.extract_image_bytes(r, http_client=HTTP)
                if img_b and len(img_b) > 200:
                    return {"ok": True, "latency_ms": ms, "status": 200, "reply": f"Image OK ({len(img_b) // 1024} KB)", "error": ""}
                return {"ok": False, "latency_ms": ms, "status": 200, "reply": "", "error": "پاسخ ۲۰۰ آمد ولی داده تصویر معتبر نبود."}
            friendly_err, _is_bug = AgnesClient.format_image_api_error(r)
            raw_snippet = (r.text or "")[:140]
            err_detail = f"{friendly_err}\n(HTTP {r.status_code}: {raw_snippet})" if r.status_code in (401, 403, 410, 429) else f"HTTP {r.status_code}: {raw_snippet}"
            return {
                "ok": False, "latency_ms": ms, "status": r.status_code,
                "reply": "", "error": err_detail,
            }
        except Exception as e:
            ms = int((time.monotonic() - t0) * 1000)
            return {"ok": False, "latency_ms": ms, "status": None, "reply": "", "error": str(e)[:160]}

    headers = {"Content-Type": "application/json"}
    if prof["api_key"]:
        headers["Authorization"] = f"Bearer {prof['api_key']}"
    payload = {
        "model": prof["model"],
        "messages": [{"role": "user", "content": "Reply with OK"}],
        "max_tokens": 12,
        "stream": False,
    }
    t0 = time.monotonic()
    try:
        r = HTTP.post(
            f"{prof['endpoint']}/chat/completions",
            json=payload,
            headers=headers,
            timeout=timeout,
        )
        ms = int((time.monotonic() - t0) * 1000)
        if r.status_code == 200:
            r.encoding = "utf-8"
            try:
                content = (r.json()["choices"][0]["message"].get("content") or "").strip()[:80]
            except Exception:
                content = "OK"
            return {"ok": True, "latency_ms": ms, "status": 200, "reply": content, "error": ""}
        return {
            "ok": False,
            "latency_ms": ms,
            "status": r.status_code,
            "reply": "",
            "error": f"HTTP {r.status_code}: {(r.text or '')[:160]}",
        }
    except Exception as e:
        ms = int((time.monotonic() - t0) * 1000)
        return {"ok": False, "latency_ms": ms, "status": None, "reply": "", "error": str(e)[:160]}


def _is_entry_accessible(item) -> bool:
    """Inspect optional provider metadata flags to exclude models marked
    unavailable/inaccessible for the current key."""
    if not isinstance(item, dict):
        return True
    for flag in ("available", "enabled", "accessible", "has_access", "active"):
        if flag in item and item[flag] is False:
            return False
    if item.get("deprecated") is True or item.get("disabled") is True:
        return False
    perms = item.get("permission") or item.get("permissions")
    if isinstance(perms, list) and perms:
        dict_perms = [p for p in perms if isinstance(p, dict)]
        if dict_perms:
            any_allowed = any(
                (p.get("allow_sampling", True) is not False)
                and (p.get("allow_view", True) is not False)
                and (p.get("is_blocking", False) is not True)
                for p in dict_perms
            )
            if not any_allowed:
                return False
    return True


def _is_chat_capable_model(model_id: str, item=None) -> bool:
    """True when `model_id` looks like a chat/text LLM (filters out pure
    embedding/TTS/Whisper/DALL-E/moderation utility endpoints by default)."""
    low = str(model_id or "").lower()
    if any(tok in low for tok in _NON_CHAT_MODEL_TOKENS):
        return False
    if isinstance(item, dict):
        mtype = str(item.get("type") or item.get("mode") or "").lower()
        if mtype in ("embedding", "embeddings", "audio", "image", "moderation", "rerank", "tts", "stt"):
            return False
        methods = item.get("supported_generation_methods")
        if isinstance(methods, list) and methods:
            joined = " ".join(str(m).lower() for m in methods)
            if "generatecontent" not in joined and "chat" not in joined and "completion" not in joined:
                return False
    return True


def _is_image_capable_model(model_id: str, item=None) -> bool:
    low = str(model_id or "").lower()
    if any(tok in low for tok in _IMAGE_MODEL_TOKENS):
        return True
    if isinstance(item, dict):
        task_name = str(((item.get("task") or {}).get("name") if isinstance(item.get("task"), dict) else item.get("task")) or "").lower()
        mtype = str(item.get("type") or item.get("mode") or "").lower()
        if "image" in task_name or mtype == "image":
            return True
    return False


def discover_image_models(endpoint: str, api_key: str = "", timeout: int = 12) -> dict:
    """Discover available Text-to-Image models for `endpoint` + `api_key`.
    - For Cloudflare Workers AI: queries `/ai/models/search?task=Text-to-Image` and merges
      with the curated `CLOUDFLARE_IMAGE_MODELS` catalog (so it always works even when the
      Cloudflare token only has Workers AI Run permission).
    - For OpenAI-compatible endpoints: queries `GET /models` and highlights image models."""
    try:
        norm_ep = normalize_endpoint(endpoint)
    except ValueError as e:
        return {
            "ok": False, "auth_error": False, "status": None,
            "models": [], "all_models": [], "total_raw": 0, "error": str(e),
        }

    clean_key = str(api_key or "").strip()
    if clean_key.lower() in ("-", "none", "null", "ندارد"):
        clean_key = ""
    headers = {"Accept": "application/json"}
    if clean_key:
        headers["Authorization"] = f"Bearer {clean_key}"

    cf_base = extract_cloudflare_ai_base(norm_ep)
    if cf_base:
        live_models: list[str] = []
        seen: set[str] = set()
        try:
            r = HTTP.get(
                f"{cf_base}/models/search",
                params={"task": "Text-to-Image", "per_page": 50},
                headers=headers,
                timeout=timeout,
            )
            if r.status_code in (401, 403):
                # Token may still have Workers AI Run permission without Models Read; keep curated catalog
                log.debug("Cloudflare models/search returned %d; using curated catalog", r.status_code)
            elif r.status_code == 200:
                payload = r.json() or {}
                for it in (payload.get("result") or []):
                    if not isinstance(it, dict):
                        continue
                    if it.get("deprecated") is True:
                        continue
                    props = it.get("properties")
                    if isinstance(props, list) and any(
                        isinstance(p, dict)
                        and str(p.get("property_id") or "").lower() == "deprecated"
                        and str(p.get("value") or "").lower() in ("true", "1", "yes")
                        for p in props
                    ):
                        continue
                    mid = str(it.get("name") or it.get("id") or "").strip()
                    if mid and mid.lower() not in _CLOUDFLARE_DEPRECATED_IMAGE_MODELS and mid not in seen:
                        seen.add(mid)
                        live_models.append(mid)
        except Exception:
            log.debug("Cloudflare image models search failed; falling back to curated catalog", exc_info=True)

        merged = list(CLOUDFLARE_IMAGE_MODELS)
        for m in live_models:
            if m not in merged:
                merged.append(m)
        return {
            "ok": True,
            "auth_error": False,
            "status": 200,
            "models": merged,
            "all_models": merged,
            "total_raw": len(merged),
            "error": "",
        }

    # Generic OpenAI-compatible provider
    disc = discover_accessible_models(norm_ep, clean_key, timeout=timeout)
    if not disc.get("ok"):
        return disc
    all_m = list(disc.get("all_models") or [])
    img_m = [m for m in all_m if _is_image_capable_model(m)]
    return {
        "ok": True,
        "auth_error": False,
        "status": 200,
        "models": img_m or all_m,
        "all_models": all_m,
        "total_raw": disc.get("total_raw", len(all_m)),
        "error": "",
    }


def discover_accessible_models(endpoint: str, api_key: str = "", timeout: int = 12) -> dict:
    """Query `GET {endpoint}/models` authenticated with `api_key` and return the
    models accessible to this key.

    Returns `{ok, auth_error, status, models, all_models, total_raw, error}`.
    Never raises and never includes raw API keys in errors/logs.
    """
    try:
        norm_ep = normalize_endpoint(endpoint)
    except ValueError as e:
        return {
            "ok": False, "auth_error": False, "status": None,
            "models": [], "all_models": [], "total_raw": 0, "error": str(e),
        }

    clean_key = str(api_key or "").strip()
    if clean_key.lower() in ("-", "none", "null", "ندارد"):
        clean_key = ""

    headers = {"Accept": "application/json"}
    if clean_key:
        headers["Authorization"] = f"Bearer {clean_key}"

    try:
        r = HTTP.get(f"{norm_ep}/models", headers=headers, timeout=timeout)
    except Exception as e:
        return {
            "ok": False, "auth_error": False, "status": None,
            "models": [], "all_models": [], "total_raw": 0,
            "error": f"خطا در اتصال به اندپوینت: {type(e).__name__}",
        }

    status = getattr(r, "status_code", 0) or 0
    if status in (401, 403):
        return {
            "ok": False, "auth_error": True, "status": status,
            "models": [], "all_models": [], "total_raw": 0,
            "error": f"کلید API نامعتبر است یا دسترسی به این اندپوینت رد شد (HTTP {status}).",
        }
    if status != 200:
        return {
            "ok": False, "auth_error": False, "status": status,
            "models": [], "all_models": [], "total_raw": 0,
            "error": f"سرور لیست مدل‌ها را برنگرداند (HTTP {status}).",
        }

    try:
        r.encoding = "utf-8"
        payload = r.json()
    except Exception:
        return {
            "ok": False, "auth_error": False, "status": status,
            "models": [], "all_models": [], "total_raw": 0,
            "error": "پاسخ `/models` فرمت JSON معتبر نداشت.",
        }

    raw_items = []
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            raw_items = payload["data"]
        elif isinstance(payload.get("models"), list):
            raw_items = payload["models"]
    elif isinstance(payload, list):
        raw_items = payload

    seen = set()
    all_accessible: list[str] = []
    chat_models: list[str] = []

    for item in raw_items:
        if isinstance(item, str):
            mid = item.strip()
        elif isinstance(item, dict):
            if not _is_entry_accessible(item):
                continue
            mid = str(item.get("id") or item.get("name") or item.get("model") or "").strip()
        else:
            continue
        if not mid or len(mid) > 120 or "\n" in mid or "\r" in mid:
            continue
        if mid in seen:
            continue
        seen.add(mid)
        all_accessible.append(mid)
        if _is_chat_capable_model(mid, item):
            chat_models.append(mid)

    all_accessible.sort(key=lambda s: s.lower())
    chat_models.sort(key=lambda s: s.lower())
    if not chat_models and all_accessible:
        chat_models = list(all_accessible)

    return {
        "ok": True,
        "auth_error": False,
        "status": 200,
        "models": chat_models,
        "all_models": all_accessible,
        "total_raw": len(raw_items),
        "error": "",
    }


def _probe_single_model(norm_ep: str, headers: dict, model_id: str, timeout: int = 10) -> tuple[str, str]:
    """Send a 1-token chat completion probe to verify real execution access.
    Returns `(model_id, status)` where status is `'ok' | 'denied' | 'transient'`."""
    payload = {
        "model": model_id,
        "messages": [{"role": "user", "content": "hi"}],
        "max_tokens": 1,
        "stream": False,
    }
    try:
        r = HTTP.post(f"{norm_ep}/chat/completions", json=payload, headers=headers, timeout=timeout)
        code = getattr(r, "status_code", 0) or 0
        if code == 200:
            return model_id, "ok"
        if code in (401, 402, 403, 404):
            return model_id, "denied"
        if code == 400:
            body_low = (getattr(r, "text", "") or "").lower()
            if any(k in body_low for k in (
                "not found", "does not exist", "not allowed", "no access", "unauthorized",
                "permission", "not supported", "invalid model", "model_not_found", "deprecated",
                "insufficient", "tier", "quota", "credit",
            )):
                return model_id, "denied"
            # Some reasoning models reject max_tokens=1 -> treat as accessible
            return model_id, "ok"
        return model_id, "transient"
    except Exception:
        return model_id, "transient"


def probe_models_access(
    endpoint: str,
    api_key: str,
    model_ids: list[str],
    timeout: int = 10,
    max_workers: int = 4,
) -> dict[str, str]:
    """Concurrently verify real access to `model_ids` via `/chat/completions`.
    Returns `{model_id: 'ok' | 'denied' | 'transient'}`."""
    if not model_ids:
        return {}
    norm_ep = normalize_endpoint(endpoint)
    clean_key = str(api_key or "").strip()
    if clean_key.lower() in ("-", "none", "null", "ندارد"):
        clean_key = ""
    headers = {"Content-Type": "application/json"}
    if clean_key:
        headers["Authorization"] = f"Bearer {clean_key}"

    results: dict[str, str] = {}
    batch = list(dict.fromkeys(model_ids))[:24]
    workers = max(1, min(max_workers, len(batch)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(_probe_single_model, norm_ep, headers, mid, timeout): mid for mid in batch}
        for fut in as_completed(futs):
            mid = futs[fut]
            try:
                _m, st = fut.result()
                results[mid] = st
            except Exception:
                results[mid] = "transient"
    return results


def estimate_usage_usd(prompt_tokens: int, completion_tokens: int) -> float:
    """Estimate USD cost using configurable per-1M-token rates (panel_settings)."""
    try:
        in_rate = float(ps.get_setting("llm.cost_in_per_m", "0.15") or 0.15)
    except (TypeError, ValueError):
        in_rate = 0.15
    try:
        out_rate = float(ps.get_setting("llm.cost_out_per_m", "0.60") or 0.60)
    except (TypeError, ValueError):
        out_rate = 0.60
    cost = (max(0, int(prompt_tokens)) / 1_000_000.0) * in_rate + (
        max(0, int(completion_tokens)) / 1_000_000.0
    ) * out_rate
    return round(cost, 4)

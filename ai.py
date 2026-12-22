import base64
from contextlib import contextmanager
import json
import logging
import re
import threading
import time

import requests
import urllib3

from config import (
    AGNES_BASE,
    CHAT_API_BASE,
    CHAT_MAX_TOKENS,
    CHAT_MODEL,
    CHAT_RETRY_ATTEMPTS,
    IMAGE_MODEL,
    VISION_API_BASE,
    VISION_MODEL,
)
from infra import HTTP, _chat_headers, _image_headers, _vision_headers
from metrics import METRICS

log = logging.getLogger("L-bot")

_USAGE_TLS = threading.local()


@contextmanager
def llm_usage_context(user_id=0, feature="chat"):
    """Tag downstream `ai.py` calls on the current thread with `(user_id, feature)`
    for token-usage observability in `llm_usage`."""
    prev_uid = getattr(_USAGE_TLS, "user_id", 0)
    prev_feat = getattr(_USAGE_TLS, "feature", "chat")
    _USAGE_TLS.user_id = int(user_id or 0)
    _USAGE_TLS.feature = str(feature or "chat")
    try:
        yield
    finally:
        _USAGE_TLS.user_id = prev_uid
        _USAGE_TLS.feature = prev_feat


def _estimate_tokens(text):
    s = str(text or "")
    return max(1, (len(s) + 2) // 3) if s else 0


def _estimate_messages_tokens(messages):
    total = 0
    for m in messages or []:
        c = m.get("content", "")
        if isinstance(c, str):
            total += _estimate_tokens(c)
        elif isinstance(c, list):
            for part in c:
                if isinstance(part, dict) and part.get("type") == "text":
                    total += _estimate_tokens(part.get("text", ""))
                elif isinstance(part, dict):
                    total += 250  # coarse token estimate for image/audio part
    return total


def _record_llm_usage(model, prompt_tokens, completion_tokens, feature_override=None):
    try:
        from db import repo
        from timeutil import iran_now

        uid = getattr(_USAGE_TLS, "user_id", 0)
        feat = feature_override or getattr(_USAGE_TLS, "feature", "chat")
        today = iran_now().strftime("%Y-%m-%d")
        repo.record_llm_usage(today, uid, model, feat, prompt_tokens, completion_tokens)
    except Exception:
        log.debug("record_llm_usage skipped", exc_info=True)


# =========================
# Agnes AI Client (chat-stream + summary + image)
# =========================
class AgnesClient:
    def __init__(
        self, session, chat_base, image_base, chat_headers_fn, image_headers_fn,
        chat_model=None,
    ):
        self.session = session
        self.chat_base = chat_base
        self.image_base = image_base
        self.chat_headers_fn = chat_headers_fn
        self.image_headers_fn = image_headers_fn
        # Per-instance model: the vision client points at a different endpoint
        # AND a different model than the plain chat client (see config VISION_*).
        self.chat_model = chat_model or CHAT_MODEL
        self.image_model = IMAGE_MODEL
        self._default_chat_base = self.chat_base
        self._default_chat_model = self.chat_model
        self._default_image_base = self.image_base
        self._default_image_model = self.image_model
        self._cfg_lock = threading.RLock()
        self._custom_api_key = None  # None = use chat_headers_fn(); "" = no Authorization header
        self._custom_image_api_key = None  # None = use image_headers_fn(); "" = no Authorization header
        self._fallback_cfg = None    # Optional (chat_base, chat_model, api_key) for auto-failover

    def configure(self, chat_base=None, chat_model=None, api_key=None):
        """Hot-swap endpoint, model, and/or API key atomically at runtime."""
        with self._cfg_lock:
            if chat_base is not None:
                self.chat_base = str(chat_base).rstrip("/")
            if chat_model is not None:
                self.chat_model = str(chat_model).strip()
            self._custom_api_key = api_key

    def configure_image(self, image_base=None, image_model=None, api_key=None):
        """Hot-swap image generation endpoint, model, and/or API key at runtime
        (supports both OpenAI-compatible `/images/generations` and Cloudflare Workers AI)."""
        with self._cfg_lock:
            if image_base is not None:
                self.image_base = str(image_base).rstrip("/")
            if image_model is not None:
                self.image_model = str(image_model).strip()
            self._custom_image_api_key = api_key

    def reset_image_to_default(self):
        """Restore the startup (.env) image generation endpoint, model, and API key."""
        with self._cfg_lock:
            self.image_base = self._default_image_base
            self.image_model = self._default_image_model
            self._custom_image_api_key = None

    def get_active_image_config(self):
        with self._cfg_lock:
            return {
                "image_base": self.image_base,
                "image_model": self.image_model,
                "using_custom_key": self._custom_image_api_key is not None,
            }

    def set_fallback(self, chat_base, chat_model, api_key=""):
        """Configure a backup OpenAI-compatible endpoint/model for automatic failover."""
        with self._cfg_lock:
            self._fallback_cfg = (
                str(chat_base).rstrip("/"),
                str(chat_model).strip(),
                str(api_key or ""),
            )

    def clear_fallback(self):
        with self._cfg_lock:
            self._fallback_cfg = None

    def get_fallback_config(self):
        with self._cfg_lock:
            if not self._fallback_cfg:
                return None
            return {
                "chat_base": self._fallback_cfg[0],
                "chat_model": self._fallback_cfg[1],
            }

    def reset_to_default(self):
        """Restore the startup (.env) endpoint, model, and API key."""
        with self._cfg_lock:
            self.chat_base = self._default_chat_base
            self.chat_model = self._default_chat_model
            self._custom_api_key = None

    def get_active_config(self):
        with self._cfg_lock:
            return {
                "chat_base": self.chat_base,
                "chat_model": self.chat_model,
                "using_custom_key": self._custom_api_key is not None,
            }

    def _resolve_chat_config(self):
        with self._cfg_lock:
            base = self.chat_base
            model = self.chat_model
            custom_key = self._custom_api_key
        if custom_key is None:
            headers = self.chat_headers_fn()
        elif custom_key:
            headers = {
                "Authorization": f"Bearer {custom_key}",
                "Content-Type": "application/json",
            }
        else:
            headers = {"Content-Type": "application/json"}
        return base, model, headers

    def _resolve_fallback_config(self):
        with self._cfg_lock:
            fb = self._fallback_cfg
        if not fb:
            return None
        base, model, key = fb
        headers = (
            {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
            if key else {"Content-Type": "application/json"}
        )
        return base, model, headers

    def _chat_completion_with_retry(self, payload, timeout, feature_override=None):
        """Shared retry helper for non-streaming /chat/completions calls
        (used by summarize() and generate()). Automatically fails over to the
        configured fallback profile if all primary attempts fail."""
        base, model, headers = self._resolve_chat_config()
        attempts = CHAT_RETRY_ATTEMPTS + 1
        est_prompt = _estimate_messages_tokens(payload.get("messages"))
        for attempt in range(1, attempts + 1):
            try:
                r = self.session.post(
                    f"{base}/chat/completions",
                    json=payload,
                    headers=headers,
                    timeout=timeout,
                )
                if r.status_code == 200:
                    r.encoding = "utf-8"
                    data = r.json()
                    content = data["choices"][0]["message"]["content"] or ""
                    usage = data.get("usage") or {}
                    p_tok = int(usage.get("prompt_tokens") or est_prompt)
                    c_tok = int(usage.get("completion_tokens") or _estimate_tokens(content))
                    _record_llm_usage(payload.get("model") or model, p_tok, c_tok, feature_override=feature_override)
                    return content
                log.warning(
                    "chat/completions non-200 (attempt %d/%d): %d — %s",
                    attempt, attempts, r.status_code, r.text[:500],
                )
            except Exception:
                log.warning("chat/completions request error (attempt %d/%d)", attempt, attempts, exc_info=True)
            if attempt < attempts:
                time.sleep(0.6 * attempt)

        # Auto-Failover to backup endpoint/model if configured
        fb = self._resolve_fallback_config()
        if fb and (fb[0], fb[1]) != (base, payload.get("model") or model):
            fb_base, fb_model, fb_headers = fb
            fb_payload = dict(payload, model=fb_model)
            log.warning("chat/completions primary exhausted — failing over to %s", fb_model)
            try:
                r = self.session.post(
                    f"{fb_base}/chat/completions",
                    json=fb_payload,
                    headers=fb_headers,
                    timeout=timeout,
                )
                if r.status_code == 200:
                    r.encoding = "utf-8"
                    data = r.json()
                    content = data["choices"][0]["message"]["content"] or ""
                    METRICS["llm_failovers"] = METRICS.get("llm_failovers", 0) + 1
                    usage = data.get("usage") or {}
                    p_tok = int(usage.get("prompt_tokens") or est_prompt)
                    c_tok = int(usage.get("completion_tokens") or _estimate_tokens(content))
                    _record_llm_usage(fb_model, p_tok, c_tok, feature_override=feature_override)
                    return content
                log.warning("chat/completions fallback non-200: %d — %s", r.status_code, r.text[:300])
            except Exception:
                log.warning("chat/completions fallback request error", exc_info=True)
        return ""

    def summarize(self, text_block):
        """One-shot non-streaming summary call. Returns text or '' on failure."""
        prompt = (
            "Summarize the following conversation excerpt into a concise, "
            "third-person 'case file' note that preserves key facts, names, "
            "decisions and unresolved threads. Keep it under 200 words.\n\n"
            + text_block
        )
        _base, model, _headers = self._resolve_chat_config()
        return self._chat_completion_with_retry(
            {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "stream": False,
                "max_tokens": min(1024, CHAT_MAX_TOKENS),
            },
            timeout=120,
            feature_override="summary",
        )

    def _stream_once(self, base, model, headers, messages, attempts):
        """Stream from one `(base, model, headers)` target.
        Yields `('delta', piece)` or terminates with `('__fail__', kind, value)`
        if it failed BEFORE yielding any content, or `('error', reason)` if
        it dropped mid-stream after yielding content."""
        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "max_tokens": CHAT_MAX_TOKENS,
        }
        est_prompt = _estimate_messages_tokens(messages)
        for attempt in range(1, attempts + 1):
            try:
                with self.session.post(
                    f"{base}/chat/completions",
                    json=payload,
                    headers=headers,
                    stream=True,
                    timeout=200,
                ) as r:
                    if r.status_code != 200:
                        try:
                            body = r.text[:500]
                        except Exception:
                            body = "<unreadable>"
                        log.warning(
                            "stream_chat non-200 (attempt %d/%d): %d — %s",
                            attempt, attempts, r.status_code, body,
                        )
                        if attempt < attempts:
                            time.sleep(0.6 * attempt)
                            continue
                        yield ("__fail__", "status", r.status_code)
                        return

                    yielded_any = False
                    out_chars = 0
                    reported_usage = None
                    try:
                        for raw in r.iter_lines(decode_unicode=False):
                            if not raw:
                                continue
                            if isinstance(raw, bytes):
                                line = raw.decode("utf-8", errors="replace").strip()
                            else:
                                line = str(raw).strip()
                            if not line.startswith("data:"):
                                continue
                            data = line[len("data:") :].strip()
                            if data == "[DONE]":
                                break
                            try:
                                chunk = json.loads(data)
                                if isinstance(chunk.get("usage"), dict):
                                    reported_usage = chunk["usage"]
                                choices = chunk.get("choices") or []
                                if not choices:
                                    continue
                                delta = choices[0].get("delta", {})
                                piece = delta.get("content")
                                if piece:
                                    yielded_any = True
                                    out_chars += len(piece)
                                    yield ("delta", piece)
                            except Exception:
                                continue
                    except (
                        requests.exceptions.ChunkedEncodingError,
                        requests.exceptions.ConnectionError,
                        requests.exceptions.ReadTimeout,
                        urllib3.exceptions.ProtocolError,
                        ConnectionError,
                    ) as stream_err:
                        if not yielded_any and attempt < attempts:
                            log.warning(
                                "stream_chat: connection dropped before any content (attempt %d/%d): %s — retrying",
                                attempt, attempts, stream_err,
                            )
                            time.sleep(0.6 * attempt)
                            continue
                        if not yielded_any:
                            yield ("__fail__", "error", "stream_dropped")
                            return
                        log.warning("stream_chat: connection dropped mid-stream: %s", stream_err)
                        yield ("error", "stream_dropped")
                        return

                    if yielded_any:
                        p_tok = int((reported_usage or {}).get("prompt_tokens") or est_prompt)
                        c_tok = int((reported_usage or {}).get("completion_tokens") or max(1, (out_chars + 2) // 3))
                        _record_llm_usage(model, p_tok, c_tok)
                    return
            except requests.exceptions.RequestException as req_err:
                log.warning(
                    "stream_chat: request failed before streaming (attempt %d/%d): %s",
                    attempt, attempts, req_err,
                )
                if attempt < attempts:
                    time.sleep(0.6 * attempt)
                    continue
                yield ("__fail__", "error", "connect_failed")
                return

    def stream_chat(self, messages):
        """Yield incremental content chunks (str) from the streaming endpoint,
        with automatic failover to the backup model if primary fails BEFORE any
        content is yielded."""
        base, model, headers = self._resolve_chat_config()
        attempts = CHAT_RETRY_ATTEMPTS + 1
        failed_before_content = None
        for ev in self._stream_once(base, model, headers, messages, attempts):
            if ev[0] == "__fail__":
                failed_before_content = (ev[1], ev[2])
                break
            yield ev

        if failed_before_content is None:
            return

        fb = self._resolve_fallback_config()
        if fb and (fb[0], fb[1]) != (base, model):
            fb_base, fb_model, fb_headers = fb
            log.warning("stream_chat primary failed (%s) — failing over to %s", failed_before_content, fb_model)
            fb_yielded = False
            for ev in self._stream_once(fb_base, fb_model, fb_headers, messages, attempts=1):
                if ev[0] == "__fail__":
                    yield (ev[1], ev[2])
                    return
                if ev[0] == "delta" and not fb_yielded:
                    fb_yielded = True
                    METRICS["llm_failovers"] = METRICS.get("llm_failovers", 0) + 1
                yield ev
            return

        yield failed_before_content

    def generate(self, messages, max_tokens=None):
        """One-shot non-streaming chat call. Returns text or '' on failure."""
        _base, model, _headers = self._resolve_chat_config()
        return self._chat_completion_with_retry(
            {"model": model, "messages": messages, "stream": False, "max_tokens": max_tokens or CHAT_MAX_TOKENS},
            timeout=180,
        )

    def _resolve_image_config(self):
        with self._cfg_lock:
            base = self.image_base
            model = self.image_model
            custom_key = self._custom_image_api_key
        if custom_key is None:
            headers = self.image_headers_fn()
        elif custom_key:
            headers = {
                "Authorization": f"Bearer {custom_key}",
                "Content-Type": "application/json",
            }
        else:
            headers = {"Content-Type": "application/json"}
        return base, model, headers

    def generate_image(self, prompt, probe=False):
        base, model, headers = self._resolve_image_config()
        cf_m = re.match(
            r"^(https?://api\.cloudflare\.com/client/v4/accounts/[^/]+/ai)(?:/.*)?$",
            str(base or "").strip(),
            re.IGNORECASE,
        )
        if cf_m:
            cf_ai_base = cf_m.group(1)
            run_url = f"{cf_ai_base}/run/{model.lstrip('/')}"
            low_m = model.lower()
            # Cloudflare FLUX.2 models require multipart/form-data; FLUX.1 & Leonardo accept JSON
            if "flux-2" in low_m:
                mp_headers = {k: v for k, v in headers.items() if k.lower() != "content-type"}
                mp_files = {"prompt": (None, prompt), "steps": (None, "1" if probe else "4")}
                if probe:
                    mp_files["width"] = (None, "256")
                    mp_files["height"] = (None, "256")
                return self.session.post(
                    run_url,
                    files=mp_files,
                    headers=mp_headers,
                    timeout=120,
                )
            payload = {"prompt": prompt}
            if "flux-1-schnell" in low_m:
                payload["steps"] = 1 if probe else 4
            elif probe:
                payload["steps"] = 1
                payload["num_steps"] = 1
                payload["width"] = 256
                payload["height"] = 256
            return self.session.post(
                run_url,
                json=payload,
                headers=headers,
                timeout=120,
            )

        # OpenAI-compatible `/images/generations`
        url = base if base.lower().endswith("/images/generations") else f"{base}/images/generations"
        payload = {
            "model": model,
            "prompt": prompt,
            "size": "512x512" if probe else "1024x1024",
        }
        if "agnes-ai.com" in base.lower():
            payload["extra_body"] = {"response_format": "url"}
        return self.session.post(
            url,
            json=payload,
            headers=headers,
            timeout=120,
        )

    @staticmethod
    def format_image_api_error(response) -> tuple[str, bool]:
        """Classify a non-200 image API response into `(user_persian_msg, is_system_bug)`.
        Operational provider limits (429 quota/neurons, 410 deprecated model, 401/403 auth)
        return `is_system_bug=False` so they show a clear message without spamming tracebacks."""
        code = int(getattr(response, "status_code", 0) or 0)
        body = str(getattr(response, "text", "") or "")
        low = body.lower()
        if code == 429:
            if "neuron" in low or "daily free allocation" in low:
                return (
                    "⚠️ سهمیه رایگان روزانه Cloudflare Workers AI (۱۰,۰۰۰ Neuron) تمام شده است.\n"
                    "این سهمیه هر شب ساعت ۰۳:۳۰ بامداد (۰۰:۰۰ UTC) ریست می‌شود.\n"
                    "💡 برای مصرف خیلی کمتر، از `/admin` مدل `@cf/black-forest-labs/flux-1-schnell` یا یک سرویس دیگر را فعال کنید.",
                    False,
                )
            return (
                "⚠️ سهمیه یا محدودیت درخواست سرویس ساخت تصویر پر شده است (HTTP 429). کمی بعد دوباره امتحان کنید یا مدل/اندپوینت دیگری در `/admin` انتخاب کنید.",
                False,
            )
        if code == 410 or "has been deprecated" in low or "model has been deprecated" in low:
            return (
                "⚠️ مدل تصویرساز فعلی توسط سرویس‌دهنده بازنشسته (Deprecated) شده است (HTTP 410).\n"
                "لطفاً از `/admin` ← «🧠 مدیریت مدل‌ها» ← «🎨 مدل‌های تصویرساز» یک مدل جدیدتر مثل `@cf/black-forest-labs/flux-1-schnell` یا `@cf/black-forest-labs/flux-2-klein-9b` انتخاب کنید.",
                False,
            )
        if code in (401, 403):
            return (
                f"❌ کلید API سرویس ساخت تصویر نامعتبر است یا مجوز اجرا ندارد (HTTP {code}). لطفاً از `/admin` بررسی کنید.",
                False,
            )
        return (f"❌ خطا در سرور ساخت تصویر (HTTP {code}). امکان تولید تصویر وجود ندارد.", True)

    def extract_image_bytes(self, response, http_client=None) -> bytes | None:
        """Extract raw image bytes from any supported provider response:
        1. Raw binary image (`image/png`, `image/jpeg`, `image/webp` — Cloudflare SDXL/Lightning)
        2. Cloudflare JSON envelope (`{"result": {"image": "<base64>"}}` — Cloudflare FLUX/Leonardo)
        3. OpenAI `b64_json` (`{"data": [{"b64_json": "<base64>"}]}`)
        4. OpenAI `url` (`{"data": [{"url": "https://..."}]}`)
        """
        if response is None or getattr(response, "status_code", 0) != 200:
            return None
        ctype = str((getattr(response, "headers", None) or {}).get("Content-Type") or "").lower()
        if ctype.startswith("image/") and getattr(response, "content", None):
            return response.content
        try:
            response.encoding = "utf-8"
            data = response.json()
        except Exception:
            # Some providers return raw PNG/JPEG bytes without an `image/*` Content-Type header
            raw = getattr(response, "content", None) or b""
            if raw[:4] in (b"\x89PNG", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1", b"RIFF"):
                return raw
            return None

        if not isinstance(data, dict):
            return None

        # Cloudflare Workers AI JSON response: {"result": {"image": "<b64>"}, "success": true}
        res_obj = data.get("result")
        if isinstance(res_obj, dict) and res_obj.get("image"):
            b64_s = str(res_obj["image"]).strip()
            if "," in b64_s and b64_s.startswith("data:"):
                b64_s = b64_s.split(",", 1)[1]
            return base64.b64decode(b64_s)

        # OpenAI-compatible response: {"data": [{"url": ...} | {"b64_json": ...}]}
        items = data.get("data")
        if isinstance(items, list) and items and isinstance(items[0], dict):
            first = items[0]
            if first.get("b64_json"):
                return base64.b64decode(str(first["b64_json"]).strip())
            if first.get("url"):
                sess = http_client or self.session
                img_r = sess.get(str(first["url"]), timeout=35)
                if img_r.status_code == 200 and img_r.content:
                    return img_r.content
        return None


agnes = AgnesClient(HTTP, CHAT_API_BASE, AGNES_BASE, _chat_headers, _image_headers)

# Vision client: same class, dedicated endpoint/model/key (see config VISION_*).
# Photo turns (chat photos, /tr photos) stream through THIS client because the
# chat router above does not deliver images to its model (verified live).
agnes_vision = AgnesClient(HTTP, VISION_API_BASE, AGNES_BASE, _vision_headers, _image_headers,
                           chat_model=VISION_MODEL)

# Decision / Action client: optional dedicated fast/cheap model for routing,
# web-search decision, GitHub file selection, query translation, and background
# summarization/fact extraction. Only used when `llm.active.decision` is configured
# in `/admin`; otherwise callers automatically follow `agnes`.
agnes_decision = AgnesClient(HTTP, CHAT_API_BASE, AGNES_BASE, _chat_headers, _image_headers)

"""Google Gemini Decisions API client (`POST /v1beta/decisions`, e.g. `gemini-decision-2`).

Evaluates multiple closed-set typed questions (`noul`, `choice`, `score`) over a
shared text or multimodal input in ONE single forward pass (~120-170ms, zero output
tokens). Powers:
  1. Single-pass turn routing (`chat` / `web_search` / `image_gen` / `image_search` / `pdf` / `code`)
  2. Explicit vs. live web-search detection + `query_needs_rewrite` gating
  3. Tavily `topic` (`general`/`news`/`finance`) and `time_range` (`day`/`week`/`month`/`year`)
  4. Web image-search requested count (`1..10`)
  5. Multimodal photo-turn search detection (sees the photo directly!)
  6. Long-term memory `worth_remembering` gating for `fact_extractor`

Configuration priority:
  - API key : `panel_settings['gemini_decision.api_key']` -> `.env GEMINI_DECISION_API_KEY` (or `GEMINI_API_KEY`)
  - Model   : `panel_settings['gemini_decision.model']`   -> `.env GEMINI_DECISION_MODEL` (`gemini-decision-2`)
  - Enabled : `panel_settings['gemini_decision.enabled']` -> `.env GEMINI_DECISION_ENABLED` (`1`)

Never logs raw API keys. Fails gracefully (returns `None`) so callers fall back
cleanly to the existing regex + `agnes_decision` pipeline.
"""
from __future__ import annotations

import logging
import re
import threading
import time

import config
from infra import HTTP
from services import panel_settings as ps
from timeutil import format_current_datetime_context

log = logging.getLogger("L-bot")

SETTING_KEY_API_KEY = "gemini_decision.api_key"
SETTING_KEY_MODEL = "gemini_decision.model"
SETTING_KEY_ENABLED = "gemini_decision.enabled"

DEFAULT_MODEL = "gemini-decision-2"
DEFAULT_API_URL = "https://generativelanguage.googleapis.com/v1beta/decisions"

# Runtime telemetry for /admin status card
_STATS_LOCK = threading.Lock()
_STATS = {
    "calls": 0,
    "ok": 0,
    "errors": 0,
    "last_ms": 0,
    "last_error": "",
    "last_ok_ts": 0,
}

# Well-calibrated routing thresholds
ROUTE_ACTION_MIN_CONF = 0.58
EXPLICIT_SEARCH_THRESHOLD = 0.58
LIVE_SEARCH_THRESHOLD = 0.65
ROUTE_SEARCH_MIN_CONF = 0.55
REWRITE_QUERY_THRESHOLD = 0.58
WORTH_REMEMBERING_THRESHOLD = 0.55
NEEDS_TEXT_REPLY_THRESHOLD = 0.42
REACTION_ONLY_MAX_CHARS = 220
REACTION_MIN_CONF = 0.25

_VALID_ROUTES = frozenset({"chat", "web_search", "image_gen", "image_search", "pdf", "code"})
_VALID_TOPICS = frozenset({"general", "news", "finance"})
_VALID_TIME_RANGES = frozenset({"day", "week", "month", "year"})

_TURN_QUESTIONS = {
    "route": {
        "type": "choice",
        "instructions": (
            "Classify the PRIMARY intent of the user's latest message (in Persian or English). "
            "Pick 'image_gen' ONLY when the user clearly wants to CREATE/DRAW/DESIGN/PAINT a new AI image. "
            "Pick 'image_search' ONLY when the user wants to FIND/FETCH/SEND existing real photos from the web. "
            "Pick 'pdf' ONLY when the user explicitly wants a downloadable PDF file created. "
            "Pick 'code' ONLY when the user explicitly wants downloadable code file(s) or a ZIP project created. "
            "Pick 'web_search' when the user asks to search the web or asks for live/current/recent external info. "
            "Otherwise pick 'chat'."
        ),
        "criteria": {
            "chat": "Ordinary conversation, explanation, Q&A, translation, coding help inline, opinion, or creative writing.",
            "web_search": "User asks to search/Google online OR needs current/live/recent external facts (news, prices, scores, releases, events).",
            "image_gen": "Explicitly generate, draw, paint, design, or create a new original/artistic image with AI.",
            "image_search": "Find, search, fetch, show, or send existing real photos/pictures/wallpapers from Google or the web.",
            "pdf": "Explicitly create and send a downloadable PDF document.",
            "code": "Explicitly create and send downloadable source code file(s) or a zipped project.",
        },
    },
    "explicit_search": {
        "type": "noul",
        "instructions": (
            "Did the user EXPLICITLY tell or ask the assistant to search the web, Google, "
            "look something up online, or verify a fact on the internet (e.g. 'سرچ کن', 'جستجو کن', "
            "'تو گوگل بگرد', 'سرچ بزن', 'search', 'google it', 'look up online')?"
        ),
    },
    "needs_live_search": {
        "type": "noul",
        "instructions": (
            "Does answering the user's latest message require live, current, or post-cutoff web information "
            "(such as breaking news, current prices, sports scores, recent releases, current officeholders, "
            "live availability, or product/landmark identification from a photo)? "
            "IMPORTANT: The assistant ALREADY has the exact real-time clock (Persian Jalali date, Gregorian date, "
            "weekday, Iran time). Pure date/time/day-of-week/calendar-conversion questions MUST answer NO. "
            "Greetings, timeless facts, opinions, coding help, and creative writing MUST answer NO."
        ),
    },
    "query_needs_rewrite": {
        "type": "noul",
        "instructions": (
            "If we ran a web search right now using the user's raw message text directly, would it be "
            "TOO vague, ambiguous, pronoun-heavy, conversational, or dependent on a replied-to message "
            "(e.g. 'این درسته؟', 'قیمتش چنده؟', 'راجع به این سرچ کن', 'search that') such that an LLM "
            "should rewrite it into a clean search query first? Answer NO if the user's message already "
            "clearly names what to search for."
        ),
    },
    "search_topic": {
        "type": "choice",
        "instructions": "If a web search were run for this message, which Tavily search topic fits best?",
        "criteria": {
            "general": "General web info, tech, products, people, tutorials, facts, or mixed topics.",
            "news": "Breaking news, headlines, politics, recent events, announcements, or sports results.",
            "finance": "Prices, exchange rates, gold/coins, stocks, crypto, markets, or economic data.",
        },
    },
    "search_time_range": {
        "type": "choice",
        "instructions": "If a web search were run for this message, what recency window fits best?",
        "criteria": {
            "none": "No strict recency limit needed (or evergreen/historical lookup).",
            "day": "Strictly today, right now, or the last 24 hours.",
            "week": "This week or the past few days.",
            "month": "This month or recent weeks.",
            "year": "This year or recent months.",
        },
    },
    "image_count": {
        "type": "choice",
        "instructions": (
            "If the user is asking for real photos from the web ('image_search'), how many photos did they ask for? "
            "Use '4' for 'چند تا' / 'a few' / 'some'. Use '1' if unspecified or not an image search."
        ),
        "criteria": {
            "1": "1 photo or unspecified",
            "2": "2 photos",
            "3": "3 photos",
            "4": "4 photos or 'a few' / 'some' / 'چند تا'",
            "5": "5 photos",
            "6": "6 photos",
            "7": "7 photos",
            "8": "8 photos",
            "9": "9 photos",
            "10": "10 or more photos",
        },
    },
    "worth_remembering": {
        "type": "noul",
        "instructions": (
            "Does the user's message reveal a durable personal fact, preference, hobby, occupation, location, "
            "ongoing project, or long-term goal about the user that is worth saving to long-term memory? "
            "Greetings, one-off questions, search commands, media requests, and generic facts answer NO."
        ),
    },
    "needs_text_reply": {
        "type": "noul",
        "instructions": (
            "Does the user's latest message genuinely need a written text reply from the assistant? "
            "Answer YES for ANY question, task, request, command, greeting or farewell "
            "(e.g. 'سلام', 'چطوری', 'شبت بخیر', 'صبح بخیر', 'بای'), conversation starter, "
            "emotional sharing, opinion/discussion topic, OR profanity/insult COMBINED with a question or request. "
            "Answer NO ONLY when NO text reply is needed and a quick emoji reaction alone is the ideal response — "
            "such as: pure thanks/gratitude ('ممنون', 'مرسی', 'دمت گرم', 'دستت درد نکنه', 'تشکر', 'thanks', 'ty'), "
            "pure short acknowledgment/praise ('اوکی', 'باشه', 'حله', 'عالی', 'ایول', 'آفرین', 'باریکلا', 'ok', 'nice', 'cool'), "
            "pure laughter or emoji-only reaction ('😂😂', 'هههه', '❤️', '👍'), "
            "or pure standalone profanity/swearing/insult with NO question, NO request, and NO topic to answer."
        ),
    },
}


def mask_api_key(key: str) -> str:
    k = str(key or "").strip()
    if not k:
        return "تنظیم نشده"
    if len(k) <= 8:
        return "••••"
    return f"{k[:4]}•••{k[-4:]}"


def get_config() -> dict:
    """Return effective runtime config combining DB overrides and `.env` defaults."""
    db_key = (ps.get_setting(SETTING_KEY_API_KEY, "") or "").strip()
    env_key = (getattr(config, "GEMINI_DECISION_API_KEY", "") or "").strip()
    if db_key:
        api_key = db_key
        key_source = "panel"
    elif env_key:
        api_key = env_key
        key_source = "env"
    else:
        api_key = ""
        key_source = "none"

    db_model = (ps.get_setting(SETTING_KEY_MODEL, "") or "").strip()
    env_model = (getattr(config, "GEMINI_DECISION_MODEL", DEFAULT_MODEL) or DEFAULT_MODEL).strip()
    model = db_model or env_model or DEFAULT_MODEL
    model_source = "panel" if db_model else "env"

    db_enabled = ps.get_setting(SETTING_KEY_ENABLED, None)
    if db_enabled is None or str(db_enabled).strip() == "":
        enabled = bool(getattr(config, "GEMINI_DECISION_ENABLED", True))
        enabled_source = "env"
    else:
        enabled = str(db_enabled).strip().lower() not in ("0", "false", "no", "off")
        enabled_source = "panel"

    url = (getattr(config, "GEMINI_DECISION_API_URL", DEFAULT_API_URL) or DEFAULT_API_URL).strip()
    return {
        "api_key": api_key,
        "key_source": key_source,
        "masked_key": mask_api_key(api_key),
        "model": model,
        "model_source": model_source,
        "enabled": enabled,
        "enabled_source": enabled_source,
        "url": url,
        "active": bool(enabled and api_key),
    }


def is_active() -> bool:
    """True when Decisions API is enabled and has an API key configured."""
    try:
        return bool(get_config()["active"])
    except Exception:
        return False


def get_stats() -> dict:
    with _STATS_LOCK:
        return dict(_STATS)


def set_api_key(api_key: str) -> None:
    clean = str(api_key or "").strip()
    if clean.lower() in ("-", "none", "null", "clear", "حذف"):
        clean = ""
    if len(clean) > 512 or "\n" in clean or "\r" in clean:
        raise ValueError("کلید API نامعتبر است.")
    ps.set_setting(SETTING_KEY_API_KEY, clean)


def set_model(model: str) -> str:
    clean = str(model or "").strip()
    if clean.lower() in ("-", "default", "reset", "پیش‌فرض"):
        ps.set_setting(SETTING_KEY_MODEL, "")
        return (getattr(config, "GEMINI_DECISION_MODEL", DEFAULT_MODEL) or DEFAULT_MODEL).strip()
    if not clean or len(clean) > 100 or any(ch.isspace() for ch in clean):
        raise ValueError("نام مدل نامعتبر است (مثال: gemini-decision-2).")
    ps.set_setting(SETTING_KEY_MODEL, clean)
    return clean


def set_enabled(enabled: bool) -> None:
    ps.set_setting(SETTING_KEY_ENABLED, "1" if enabled else "0")


def clear_panel_overrides() -> None:
    ps.set_setting(SETTING_KEY_API_KEY, "")
    ps.set_setting(SETTING_KEY_MODEL, "")
    ps.set_setting(SETTING_KEY_ENABLED, "")


def _record_stat(*, ok: bool, latency_ms: int, error: str = "") -> None:
    with _STATS_LOCK:
        _STATS["calls"] += 1
        _STATS["last_ms"] = int(latency_ms)
        if ok:
            _STATS["ok"] += 1
            _STATS["last_ok_ts"] = int(time.time())
            _STATS["last_error"] = ""
        else:
            _STATS["errors"] += 1
            _STATS["last_error"] = str(error or "")[:180]


def _extract_noul(answers: dict, key: str, default: float = 0.0) -> float:
    item = answers.get(key)
    if not isinstance(item, dict):
        return default
    val = item.get("noul")
    if val is None:
        val = item.get("probability")
    try:
        return max(0.0, min(1.0, float(val)))
    except (TypeError, ValueError):
        return default


def _extract_choice(answers: dict, key: str, default: str = "") -> tuple[str, float]:
    item = answers.get(key)
    if not isinstance(item, dict):
        return default, 0.0
    choice = str(item.get("choice") or default).strip()
    conf = item.get("confidence")
    if conf is None:
        probs = item.get("probabilities")
        if isinstance(probs, dict) and choice in probs:
            conf = probs[choice]
    try:
        conf_f = max(0.0, min(1.0, float(conf))) if conf is not None else 0.0
    except (TypeError, ValueError):
        conf_f = 0.0
    return choice, conf_f


def call_decisions(input_payload, questions: dict, timeout: int = 8) -> tuple[dict | None, int, int | None, str]:
    """Low-level REST call to Google `POST /v1beta/decisions`.
    Returns `(answers_dict_or_None, latency_ms, http_status, error_str)`."""
    cfg = get_config()
    if not cfg["api_key"]:
        return None, 0, None, "کلید API تنظیم نشده است."

    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": cfg["api_key"],
    }
    body = {
        "model": cfg["model"],
        "input": input_payload,
        "questions": questions,
    }
    t0 = time.monotonic()
    try:
        r = HTTP.post(cfg["url"], json=body, headers=headers, timeout=timeout)
        ms = int((time.monotonic() - t0) * 1000)
        status = getattr(r, "status_code", 0) or 0
        if status != 200:
            snippet = (getattr(r, "text", "") or "").strip()[:160]
            # Defensive: never accidentally echo the key if upstream mirrors it
            if cfg["api_key"] and cfg["api_key"] in snippet:
                snippet = snippet.replace(cfg["api_key"], "***")
            err = f"HTTP {status}: {snippet}"
            _record_stat(ok=False, latency_ms=ms, error=err)
            log.warning("Gemini Decisions API non-200: %s (%dms)", err, ms)
            return None, ms, status, err

        r.encoding = "utf-8"
        data = r.json()
        answers = data.get("answers")
        if not isinstance(answers, dict):
            err = "پاسخ فاقد فیلد answers بود."
            _record_stat(ok=False, latency_ms=ms, error=err)
            return None, ms, status, err
        _record_stat(ok=True, latency_ms=ms)
        return answers, ms, status, ""
    except Exception as e:
        ms = int((time.monotonic() - t0) * 1000)
        err = f"{type(e).__name__}: {str(e)[:120]}"
        if cfg["api_key"] and cfg["api_key"] in err:
            err = err.replace(cfg["api_key"], "***")
        _record_stat(ok=False, latency_ms=ms, error=err)
        log.warning("Gemini Decisions API error: %s (%dms)", err, ms)
        return None, ms, None, err


def probe_connection(timeout: int = 10) -> dict:
    """Live health check against Google Decisions API for `/admin`."""
    cfg = get_config()
    if not cfg["api_key"]:
        return {
            "ok": False, "latency_ms": 0, "status": None,
            "model": cfg["model"], "prob": 0.0, "error": "کلید API تنظیم نشده است.",
        }
    answers, ms, status, err = call_decisions(
        "The user says: سلام امروز هوا چطوره؟",
        {
            "ping": {
                "type": "noul",
                "instructions": "Is the user asking about today's weather?",
            },
        },
        timeout=timeout,
    )
    if answers is None:
        return {
            "ok": False, "latency_ms": ms, "status": status,
            "model": cfg["model"], "prob": 0.0, "error": err,
        }
    prob = _extract_noul(answers, "ping", 0.0)
    return {
        "ok": True, "latency_ms": ms, "status": status,
        "model": cfg["model"], "prob": prob, "error": "",
    }


def _strip_data_url(image_url: str) -> tuple[str, str]:
    """Return `(mime_type, raw_base64)` from a `data:...;base64,...` string."""
    s = str(image_url or "").strip()
    m = re.match(r"^data:([^;]+);base64,(.+)$", s, flags=re.DOTALL)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return "image/jpeg", s


def _build_turn_input(
    user_text: str,
    *,
    replied_text: str = "",
    image_part: dict | None = None,
):
    parts_txt = [format_current_datetime_context()]
    if replied_text:
        parts_txt.append(f"[Replied-to message]: {replied_text[:500]}")
    parts_txt.append(f"[User's latest message]: {(user_text or '').strip()[:1500]}")
    combined_text = "\n\n".join(parts_txt)

    if isinstance(image_part, dict):
        img_url = ((image_part.get("image_url") or {}).get("url") or "").strip()
        if img_url:
            mime, b64 = _strip_data_url(img_url)
            if b64:
                return [
                    {"type": "image", "mime_type": mime, "data": b64},
                    {"type": "text", "text": combined_text},
                ]
    return combined_text


def decide_turn(
    user_text: str,
    *,
    replied_text: str = "",
    image_part: dict | None = None,
    has_url: bool = False,
    is_doc: bool = False,
    allow_actions: bool = True,
) -> dict | None:
    """Single-pass turn decision via Gemini Decision 2.

    Returns a structured routing dict on success, or `None` if Decisions API is
    disabled, unconfigured, or errors out (so callers fall back cleanly).
    """
    text = (user_text or "").strip()
    if not text and not image_part:
        return None
    if not is_active():
        return None

    payload = _build_turn_input(text, replied_text=replied_text, image_part=image_part)
    answers, ms, _status, _err = call_decisions(payload, _TURN_QUESTIONS, timeout=8)
    if answers is None:
        return None

    raw_route, route_conf = _extract_choice(answers, "route", "chat")
    if raw_route not in _VALID_ROUTES:
        raw_route = "chat"

    explicit_p = _extract_noul(answers, "explicit_search", 0.0)
    live_p = _extract_noul(answers, "needs_live_search", 0.0)
    rewrite_p = _extract_noul(answers, "query_needs_rewrite", 0.0)
    worth_p = _extract_noul(answers, "worth_remembering", 1.0)
    needs_reply_p = _extract_noul(answers, "needs_text_reply", 1.0)

    topic, _t_conf = _extract_choice(answers, "search_topic", "general")
    if topic not in _VALID_TOPICS:
        topic = "general"

    tr_raw, _tr_conf = _extract_choice(answers, "search_time_range", "none")
    time_range = tr_raw if tr_raw in _VALID_TIME_RANGES else None

    cnt_raw, _c_conf = _extract_choice(answers, "image_count", "1")
    try:
        image_count = max(1, min(10, int(cnt_raw)))
    except (TypeError, ValueError):
        image_count = 1

    # Enforce safety guards for action routes
    effective_route = raw_route
    if raw_route in ("image_gen", "image_search", "pdf", "code"):
        if (not allow_actions) or has_url or is_doc or image_part is not None or route_conf < ROUTE_ACTION_MIN_CONF:
            effective_route = "chat"

    should_search = bool(
        (explicit_p >= EXPLICIT_SEARCH_THRESHOLD)
        or (live_p >= LIVE_SEARCH_THRESHOLD)
        or (raw_route == "web_search" and route_conf >= ROUTE_SEARCH_MIN_CONF)
    )
    if effective_route in ("image_gen", "image_search", "pdf", "code"):
        should_search = False

    if should_search and effective_route == "chat":
        effective_route = "web_search"

    # If replying to a message with short text, always prefer query rewrite unless obvious
    needs_rewrite = bool(rewrite_p >= REWRITE_QUERY_THRESHOLD)
    if replied_text and len(text) < 90:
        needs_rewrite = True

    needs_text_reply = bool(needs_reply_p >= NEEDS_TEXT_REPLY_THRESHOLD)
    reaction_only = bool(
        (not needs_text_reply)
        and effective_route == "chat"
        and (not should_search)
        and image_part is None
        and (not has_url)
        and (not is_doc)
        and bool(text)
        and len(text) <= REACTION_ONLY_MAX_CHARS
    )

    decision = {
        "source": "gemini_decision",
        "route": effective_route,
        "raw_route": raw_route,
        "route_conf": round(route_conf, 3),
        "explicit_search": round(explicit_p, 3),
        "needs_live_search": round(live_p, 3),
        "should_search": should_search,
        "query_needs_rewrite": needs_rewrite,
        "query_rewrite_prob": round(rewrite_p, 3),
        "search_topic": topic,
        "search_time_range": time_range,
        "image_count": image_count,
        "worth_remembering": bool(worth_p >= WORTH_REMEMBERING_THRESHOLD),
        "worth_remembering_prob": round(worth_p, 3),
        "needs_text_reply": needs_text_reply,
        "needs_text_reply_prob": round(needs_reply_p, 3),
        "reaction_only": reaction_only,
        "latency_ms": ms,
    }
    log.debug(
        "GeminiDecision: route=%s(%.2f) reply=%s(%.2f) react_only=%s search=%s(exp=%.2f,live=%.2f,rw=%s,topic=%s,tr=%s) img_n=%d mem=%.2f (%dms)",
        decision["route"], route_conf, needs_text_reply, needs_reply_p, reaction_only,
        should_search, explicit_p, live_p, needs_rewrite, topic, time_range, image_count, worth_p, ms,
    )
    return decision


def choose_reaction(
    user_text: str,
    allowed_emojis: list[str],
    *,
    replied_text: str = "",
    allow_none: bool = True,
    descriptions: dict[str, str] | None = None,
) -> tuple[str | None, float]:
    """Use Gemini Decision 2 to select the single most fitting Telegram reaction
    emoji from `allowed_emojis` (or `None` when `allow_none=True` and no
    reaction fits).

    Both `replied_text` (when present) and `user_text` are passed to the model
    so replies to bot messages (menus, reminders, media, chat) get contextually
    accurate reactions. Returns `(emoji_or_None, confidence)`.
    """
    text = (user_text or "").strip()
    if not text or not allowed_emojis or not is_active():
        return None, 0.0

    desc_map = descriptions or {}
    criteria: dict[str, str] = {}
    for emo in allowed_emojis:
        if not emo or emo == "none":
            continue
        criteria[emo] = desc_map.get(emo, f"React with {emo} when it fits the tone of the message.")
    if not criteria:
        return None, 0.0
    if allow_none:
        criteria["none"] = (
            "No reaction fits well, or the message is neutral/off-topic/unrelated chatter "
            "that is better left without a reaction."
        )

    parts = []
    if replied_text:
        parts.append(f"[Replied-to message]: {replied_text.strip()[:700]}")
    parts.append(f"[User's message to react to]: {text[:1000]}")
    payload = "\n\n".join(parts)

    instructions = (
        "Choose the SINGLE best Telegram emoji reaction for the user's message (Persian or English), "
        "considering the replied-to message context if provided. "
        "Examples: thanks/gratitude ('ممنون', 'مرسی', 'دمت گرم') -> heart/love or thumbs-up; "
        "praise/excitement/cool -> fire, thumbs-up, clap, or heart-eyes; "
        "funny/laughter -> laughing; "
        "pure profanity/insult/hostility -> annoyed/skeptical/thumbs-down/clown/angry/moai (pick the best fitting available one); "
        "sadness/bad news -> sad/crying/broken-heart; "
        "agreement/acknowledgment ('اوکی', 'باشه', 'حله') -> thumbs-up, ok-hand, or salute."
    )
    if allow_none:
        instructions += " Pick 'none' if reacting would feel awkward, random, or uncalled for."

    questions = {
        "reaction": {
            "type": "choice",
            "instructions": instructions,
            "criteria": criteria,
        }
    }
    answers, ms, _status, _err = call_decisions(payload, questions, timeout=6)
    if answers is None:
        return None, 0.0

    choice, conf = _extract_choice(answers, "reaction", "none" if allow_none else "")
    if not choice or choice == "none" or choice not in criteria:
        log.debug("GeminiDecision reaction: none (raw=%r conf=%.2f, %dms)", choice, conf, ms)
        return None, round(conf, 3)

    if allow_none and conf < REACTION_MIN_CONF:
        log.debug("GeminiDecision reaction below threshold: %r conf=%.2f (%dms)", choice, conf, ms)
        return None, round(conf, 3)

    log.debug("GeminiDecision reaction: %s (conf=%.2f, %dms)", choice, conf, ms)
    return choice, round(conf, 3)

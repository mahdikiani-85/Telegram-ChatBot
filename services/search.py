import datetime
import json
import logging
import re
import threading
import time

from ai import agnes, llm_usage_context
from config import TAVILY_API_KEY, TAVILY_DAILY_LIMIT, TAVILY_MAX_RESULTS, TAVILY_SEARCH_URL, UTC_TZ
from infra import HTTP
from metrics import METRICS
from timeutil import format_current_datetime_context

log = logging.getLogger("L-bot")


if not TAVILY_API_KEY:
    log.warning("TAVILY_API_KEY not set — live web search is disabled; bot answers from the model alone.")
else:
    log.info("Web search enabled via Tavily (daily cap=%d, max_results=%d).", TAVILY_DAILY_LIMIT, TAVILY_MAX_RESULTS)

# =========================
# Web Search (Tavily) — decide → budget-check → search → inject as context
# =========================
class DailyBudget:
    """Thread-safe daily counter so one busy day can't burn through a whole
    month's worth of Tavily credits. Resets at UTC midnight. This is a
    coarse safety cap, not real billing/accounting."""

    def __init__(self, daily_limit):
        self._lock = threading.Lock()
        self._limit = daily_limit
        self._day = None
        self._count = 0

    def set_limit(self, daily_limit):
        """Panel override (Stage 2B): clamped 0–1000 upstream; applied from
        the DB at startup and after every panel write."""
        with self._lock:
            self._limit = max(0, int(daily_limit))

    def remaining(self):
        """Searches left today, or None when uncapped. Read-only snapshot."""
        try:
            with self._lock:
                if self._limit <= 0:
                    return None
                today = datetime.datetime.now(tz=UTC_TZ).date()
                used = self._count if self._day == today else 0
                return max(0, int(self._limit) - int(used))
        except Exception:
            return 0

    def try_consume(self):
        if self._limit <= 0:
            return True  # 0 or negative in env = no cap configured
        today = datetime.datetime.now(tz=UTC_TZ).date()
        with self._lock:
            if self._day != today:
                self._day = today
                self._count = 0
            if self._count >= self._limit:
                return False
            self._count += 1
            return True

tavily_budget = DailyBudget(TAVILY_DAILY_LIMIT)


def _tavily_max_results():
    """Panel-overrideable max results (Stage 2B)."""
    try:
        from services.panel_settings import setting_value

        return setting_value("tavily.max_results")
    except Exception:
        return TAVILY_MAX_RESULTS

SEARCH_DECISION_PROMPT = (
    "You decide whether answering the user's latest message requires a live "
    "web search for current / up-to-date information — news, prices, "
    "scores, weather, recent events, who currently holds some position, or any fact "
    "that could have changed recently or that you might not know "
    "confidently.\n"
    "IMPORTANT: The assistant ALREADY has the exact real-time system clock "
    "(Persian Jalali/Shamsi date, Gregorian date, weekday, and Iran local time). "
    "Therefore NEVER search for today's date, day of week, current time, "
    "yesterday/tomorrow's date, or Jalali↔Gregorian calendar conversions "
    "(e.g. 'امروز چندمه', 'تاریخ امروز', 'امروز چه روزیه', 'ساعت چنده', 'what date is today'). "
    "Timeless facts, greetings, opinions, coding help, creative writing, and "
    "ordinary conversation also do NOT need a search.\n"
    "When a search IS needed for live news/prices/events, use the current date "
    "provided below to craft an accurate, up-to-date query.\n\n"
    "Respond with ONLY a single JSON object, nothing else, no code fences, "
    "in this exact shape: "
    '{"search": true or false, "query": "a short effective web search query '
    'in the same language as the user\'s message, or an empty string if '
    'search is false"}'
)

_LIVE_TOPIC_HINTS_RE = re.compile(
    r"(خبر|اخبار|قیمت|نرخ|دلار|طلا|سکه|بورس|بیت|ارز|هوا|آب[\s\u200c]*و[\s\u200c]*هوا|"
    r"بازی|فوتبال|نتیجه|مسابقه|تعطیل|مناسبت|رویداد|اتفاق|پخش|کنسرت|فیلم|"
    r"news|price|weather|score|match|holiday|event|rate|stock|crypto|bitcoin)",
    re.IGNORECASE,
)

_PURE_DATETIME_RE = re.compile(
    r"(امروز\s*(چندمه|چندم|چه\s*روزی|چه\s*تاریخی|تاریخش)|"
    r"تاریخ\s*(امروز|الان|فعلی|روز)|"
    r"الان\s*(چندمه|ساعت\s*چند|چه\s*روزی)|"
    r"ساعت\s*چنده?|چند\s*(فروردین|اردیبهشت|خرداد|تیر|مرداد|شهریور|مهر|آبان|آذر|دی|بهمن|اسفند)|"
    r"what\s+(date|day|time)\s+is\s+(it|today)|today'?s\s+date|current\s+(date|time))",
    re.IGNORECASE,
)

# Explicit user commands demanding a web search (guaranteed never to be dropped silently)
_EXPLICIT_SEARCH_RE = re.compile(
    r"(?:سرچ(?:\s*کن|\s*بکن|\s*بزن|\s*بده)?|"
    r"جست[\s\u200c]*و?[\s\u200c]*جو(?:\s*کن|\s*بکن)?|"
    r"تو(?:ی)?\s*گوگل\s*(?:بگرد|ببین|سرچ|پیدا)|"
    r"گوگل(?:\s*کن|\s*بکن)?|"
    r"توی?\s*نت\s*(?:بگرد|سرچ|چک|پیدا)|"
    r"آنلاین\s*(?:چک|سرچ|جستجو|بگرد)|"
    r"از\s*اینترنت\s*(?:پیدا|سرچ|بگرد|چک)|"
    r"\b(?:google\s+it|search\s+(?:online|the\s+web|google|for)|look\s+(?:it\s+)?up\s+online|web\s+search)\b)",
    re.IGNORECASE,
)

# Conversational/command fillers stripped when falling back to direct Tavily search
_SEARCH_FILLER_RE = re.compile(
    r"(?:لطفا[ً]?|بی[\s\u200c]*زحمت|میشه|می[\s\u200c]*تونی|یه|برام|برای\s*من|واسم|"
    r"توی?\s*(?:گوگل|نت|اینترنت|وب)|از\s*(?:گوگل|نت|اینترنت|وب)|"
    r"سرچ\s*(?:کن|بکن|بزن|بده)|سرچ|جست[\s\u200c]*و?[\s\u200c]*جو\s*(?:کن|بکن)|"
    r"گوگل\s*(?:کن|بکن)|بگرد\s*(?:ببین)?|پیدا\s*کن|چک\s*کن|"
    r"\b(?:please|can\s+you|could\s+you|search\s+the\s+web\s+for|search\s+online\s+for|"
    r"search\s+google\s+for|search\s+for|google\s+search|google|look\s+up\s+online|look\s+up|search)\b)",
    re.IGNORECASE,
)


def is_explicit_search_request(user_text: str) -> bool:
    """True when the user explicitly commands a web search."""
    s = (user_text or "").strip()
    if not s:
        return False
    return bool(_EXPLICIT_SEARCH_RE.search(s))


def clean_direct_search_query(user_text: str, replied_text: str = "") -> str:
    """Build a clean Tavily semantic search query directly from the user's message
    without an extra LLM call (used both on the fast path and as a non-failing
    fallback when query rewriting fails)."""
    s = re.sub(r"\s+", " ", (user_text or "").strip())
    s = _SEARCH_FILLER_RE.sub(" ", s)
    s = re.sub(r"^[\s:،,.!?؟؛\-–—]+|[\s:،,.!?؟؛\-–—]+$", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    if replied_text and len(s) < 18:
        rep_clean = re.sub(r"\s+", " ", replied_text.strip())[:180]
        s = f"{rep_clean} {s}".strip() if s else rep_clean
    if not s:
        s = re.sub(r"\s+", " ", (user_text or "").strip())
    return s[:300]


def _rewrite_search_query_with_llm(user_text: str) -> str:
    """Lightweight LLM call to rewrite a vague/reply-dependent message into a
    clean search query. Returns '' on failure so callers fall back to
    `clean_direct_search_query()` instead of dropping the search."""
    try:
        from services import llm_profiles as llm_prof

        dec_client = llm_prof.resolve_decision_client(fallback=agnes)
        sys_prompt = (
            "Rewrite the user's message into a SINGLE short, effective web search query "
            "(same language as the user's main question; include the current year/date only if "
            "the question asks about today/latest/recent info). "
            "Respond with ONLY the query string — no quotes, no JSON, no explanation.\n\n"
            f"{format_current_datetime_context()}"
        )
        with llm_usage_context(user_id=0, feature="decision_search_rewrite"):
            raw = dec_client.generate([
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": (user_text or "")[:1000]},
            ])
        q = re.sub(r"^[\s\"'`«»]+|[\s\"'`«»]+$", "", (raw or "").strip())
        q = q.splitlines()[0].strip() if q else ""
        if q and len(q) >= 2:
            return q[:300]
    except Exception:
        log.info("query rewrite failed; falling back to cleaned user text")
    return ""


def is_pure_datetime_question(user_text: str) -> bool:
    """True when the user is solely asking for the current date/weekday/time
    (answered directly by the authoritative system clock without web search)."""
    s = (user_text or "").strip()
    if not s or len(s) > 120:
        return False
    if _LIVE_TOPIC_HINTS_RE.search(s) or _EXPLICIT_SEARCH_RE.search(s):
        return False
    return bool(_PURE_DATETIME_RE.search(s))


def decide_web_search(user_text):
    """One-shot AI call: does this need a web search, and with what query?
    Returns `(should_search: bool, query: str)`.

    Bug-fix: when the user explicitly requests a web search (`سرچ کن` / `search`),
    NEVER silently fail closed to `(False, "")` even if the LLM decision call
    errors or returns malformed JSON — fall back to `clean_direct_search_query()`."""
    if not TAVILY_API_KEY or not user_text or not user_text.strip():
        return False, ""
    if is_pure_datetime_question(user_text):
        return False, ""

    explicit = is_explicit_search_request(user_text)
    try:
        from services import llm_profiles as llm_prof

        dec_client = llm_prof.resolve_decision_client(fallback=agnes)
        sys_prompt = f"{SEARCH_DECISION_PROMPT}\n\n{format_current_datetime_context()}"
        with llm_usage_context(user_id=0, feature="decision_search"):
            raw = dec_client.generate([
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_text[:1000]},
            ])
        raw = (raw or "").strip()
        raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
        data = json.loads(raw)
        should = bool(data.get("search")) or explicit
        query = str(data.get("query") or "").strip()
        if not should:
            return False, ""
        if not query:
            query = clean_direct_search_query(user_text)
        return (bool(query), query[:300])
    except Exception:
        if explicit:
            fallback_q = clean_direct_search_query(user_text)
            if fallback_q:
                log.info("decide_web_search: parse failed on explicit search; using cleaned fallback '%s'", fallback_q[:80])
                return True, fallback_q
        log.info("decide_web_search: could not parse decision response, skipping search")
        return False, ""


def _resolve_search_plan(user_text: str, decision_hint: dict | None = None, replied_text: str = "") -> tuple[bool, str, str | None, str | None]:
    """Resolve `(should_search, query, topic, time_range)`.

    When `decision_hint` comes from Gemini Decision 2:
      - Zero extra LLM calls for non-search turns (and for direct clean queries!).
      - Single lightweight rewrite call ONLY when `query_needs_rewrite` is True.
      - NEVER fails closed on explicit search requests or rewrite errors.
    When `decision_hint` is None, falls back to `decide_web_search(user_text)`."""
    if not user_text or not user_text.strip():
        return False, "", None, None
    if is_pure_datetime_question(user_text):
        return False, "", None, None

    explicit = is_explicit_search_request(user_text)
    if decision_hint and decision_hint.get("source") == "gemini_decision":
        if not TAVILY_API_KEY:
            return False, "", None, None
        should = bool(decision_hint.get("should_search")) or explicit
        if not should:
            return False, "", None, None
        topic = decision_hint.get("search_topic")
        if topic not in ("general", "news", "finance"):
            topic = None
        time_range = decision_hint.get("search_time_range")
        if time_range not in ("day", "week", "month", "year"):
            time_range = None

        query = ""
        if decision_hint.get("query_needs_rewrite"):
            rw_in = f"{replied_text[:350]}\n{user_text}" if replied_text else user_text
            query = _rewrite_search_query_with_llm(rw_in)
        if not query:
            query = clean_direct_search_query(user_text, replied_text=replied_text)
        return (bool(query), query[:300], topic, time_range)

    # Fallback path (also keeps existing monkeypatches of `decide_web_search` working)
    dec_in = f"{replied_text[:350]}\n{user_text}" if (replied_text and len(user_text) < 120) else user_text
    should, query = decide_web_search(dec_in)
    if not should and explicit and TAVILY_API_KEY:
        return True, clean_direct_search_query(user_text, replied_text=replied_text), None, None
    return should, query, None, None

def _parse_published_date_iso(raw_date) -> str | None:
    """Extract a canonical `YYYY-MM-DD` date from a Tavily `published_date` string
    (supports ISO-8601 and RFC-2822 formats), or return None if unparseable."""
    if not raw_date:
        return None
    s = str(raw_date).strip()
    if not s:
        return None
    m = re.match(r"^(\d{4}-\d{2}-\d{2})", s)
    if m:
        return m.group(1)
    try:
        from email.utils import parsedate_to_datetime

        dt = parsedate_to_datetime(s)
        if dt is not None:
            return dt.strftime("%Y-%m-%d")
    except Exception:
        pass
    return None


def tavily_web_search_with_count(
    query,
    *,
    topic: str | None = None,
    time_range: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    include_published_date: bool = False,
):
    """Call Tavily's search API and return `(results_block, source_count)`.
    Supports optional `topic` (`general`/`news`/`finance`), relative `time_range`
    (`day`/`week`/`month`/`year`), or strict `start_date`/`end_date` (`YYYY-MM-DD`).
    When `start_date`/`end_date` are set, stale articles whose `published_date` falls
    outside `[start_date, end_date]` are also filtered out client-side."""
    if not TAVILY_API_KEY:
        return "", 0
    payload = {
        "api_key": TAVILY_API_KEY,
        "query": query,
        "max_results": _tavily_max_results(),
        "search_depth": "basic",
        "include_answer": False,
    }
    if topic in ("general", "news", "finance"):
        payload["topic"] = topic
    if start_date or end_date:
        if start_date:
            payload["start_date"] = str(start_date)
        if end_date:
            payload["end_date"] = str(end_date)
    elif time_range in ("day", "d", "week", "w", "month", "m", "year", "y"):
        payload["time_range"] = time_range

    try:
        r = HTTP.post(
            TAVILY_SEARCH_URL,
            json=payload,
            timeout=15,
        )
        if r.status_code != 200:
            log.warning("Tavily search non-200: %d — %s", r.status_code, r.text[:300])
            return "", 0
        r.encoding = "utf-8"
        data = r.json()
        results = data.get("results") or []
        if not results:
            return "", 0
        lines = []
        for item in results[:_tavily_max_results()]:
            pub_iso = _parse_published_date_iso(item.get("published_date"))
            if pub_iso:
                if start_date and pub_iso < str(start_date):
                    continue
                if end_date and pub_iso > str(end_date):
                    continue
            title = (item.get("title") or "").strip()
            content = (item.get("content") or "").strip()
            if len(content) > 400:
                content = content[:400].rstrip() + "..."
            if title or content:
                date_tag = f"[{pub_iso}] " if (pub_iso and (include_published_date or start_date or end_date or topic == "news")) else ""
                lines.append(f"- {date_tag}{title}: {content}")
        return "\n".join(lines), len(lines)
    except Exception:
        log.warning("Tavily search request failed", exc_info=True)
        return "", 0


def tavily_web_search(
    query,
    *,
    topic: str | None = None,
    time_range: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    include_published_date: bool = False,
):
    """Call Tavily's search API and return a compact plain-text block of
    results, or '' on any failure. Uses the shared HTTP session (pooling +
    retries already configured on it)."""
    results, _count = tavily_web_search_with_count(
        query,
        topic=topic,
        time_range=time_range,
        start_date=start_date,
        end_date=end_date,
        include_published_date=include_published_date,
    )
    return results

def maybe_web_search(user_text, *, decision_hint=None, replied_text=""):
    """Full pipeline: decide -> budget check -> search. Returns a ready-to-
    inject context string, or '' if search wasn't needed/available/over
    budget. Never raises — any failure here just means no search context
    for this turn, the bot still answers normally."""
    should, query, topic, time_range = _resolve_search_plan(
        user_text, decision_hint=decision_hint, replied_text=replied_text,
    )
    if not should or not query:
        return ""
    if not tavily_budget.try_consume():
        log.info("Tavily daily search budget exhausted; skipping search for '%s'", query[:80])
        return ""
    tavily_kw = {}
    if topic is not None:
        tavily_kw["topic"] = topic
    if time_range is not None:
        tavily_kw["time_range"] = time_range
    results = tavily_web_search(query, **tavily_kw)
    if not results:
        return ""
    METRICS["web_searches"] += 1
    return results

def maybe_web_search_with_status(
    bot_instance,
    chat_id,
    placeholder_id,
    user_text,
    progress=None,
    *,
    decision_hint=None,
    replied_text="",
):
    """Same pipeline as maybe_web_search, but streams sleek Persian progress
    steps through `progress` (draft or editable status message with Stop) when
    supplied, or edits `placeholder_id` for legacy callers."""
    if progress is not None and progress.is_cancelled():
        return ""
    should, query, topic, time_range = _resolve_search_plan(
        user_text, decision_hint=decision_hint, replied_text=replied_text,
    )
    if not should or not query:
        return ""
    if progress is not None and progress.is_cancelled():
        return ""
    if not tavily_budget.try_consume():
        log.info("Tavily daily search budget exhausted; skipping search for '%s'", query[:80])
        return ""

    step_idx = None
    if progress is not None:
        step_idx = progress.add_step("در حال جستجو در وب", detail=query[:52])
    elif placeholder_id is not None:
        try:
            bot_instance.edit_message_text(
                "🔎 در حال جستجو در وب", chat_id=chat_id, message_id=placeholder_id,
            )
        except Exception:
            pass  # placeholder may already be gone; the search itself still runs

    tavily_kw = {}
    if topic is not None:
        tavily_kw["topic"] = topic
    if time_range is not None:
        tavily_kw["time_range"] = time_range
    results, count = tavily_web_search_with_count(query, **tavily_kw)
    if progress is not None and step_idx is not None:
        from services.streaming import to_fa_digits

        if results and count > 0:
            progress.finish_step(
                step_idx,
                text="جستجوی وب انجام شد",
                detail=f"{to_fa_digits(count)} منبع پیدا شد",
                status="done",
            )
        else:
            progress.finish_step(
                step_idx,
                text="نتیجه‌ای از جستجوی وب یافت نشد",
                detail="",
                status="warn",
            )
    if not results:
        return ""
    METRICS["web_searches"] += 1
    return results

SEARCH_CONTEXT_PREFIX = (
    "[نتایج جستجوی وب — فقط پشت‌صحنه برای کمک به پاسخ‌دهی؛ لازم نیست به "
    "کاربر بگی سرچ کردی مگر خودش بپرسه، و لینک/URL توی پاسخ ننویس]:\n"
)

def inject_search_context(text, search_context):
    """Prefix `text` with the search results block, for the outgoing API
    call only — callers must keep saving the original `text` (without this
    block) to the chat history/repo, so the DB and rolling summary never
    get bloated with search dumps."""
    if not search_context:
        return text
    return f"{SEARCH_CONTEXT_PREFIX}{search_context}\n\n{text}"

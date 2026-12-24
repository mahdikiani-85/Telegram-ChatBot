import logging
import re
import secrets
import threading
import time

from telebot import apihelper, types

from ai import agnes
from bots import bot
from config import STREAM_DRAFT_INTERVAL, STREAM_EDIT_INTERVAL
from limits import rate_limiter
from metrics import METRICS

log = logging.getLogger("L-bot")

STOP_LABEL = "⏹ متوقف شد."
_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def to_fa_digits(value) -> str:
    """Convert ASCII digits in `value` to Persian digits for clean RTL UI."""
    return str(value).translate(_FA_DIGITS)


# =========================
# Helper Functions
# =========================
def split_text(text, max_length=4000):
    if not text:
        return []
    return [text[i : i + max_length] for i in range(0, len(text), max_length)]


def escape_markdown(text):
    """Escape Telegram legacy-Markdown special chars in user-supplied text.
    Without this, a reminder/todo containing _ * ` or [ makes sendMessage
    return 400 'Can't parse entities', which — inside the scheduler's
    send-then-mark retry loop — eventually drops the reminder entirely."""
    if not text:
        return ""
    return re.sub(r"([_*`\[\]])", r"\\\1", str(text))


def _safe_reply_to(bot_instance, message, text, *, mark_non_chat=True, non_chat_kind="ui", **kwargs):
    """Like bot_instance.reply_to(message, text, **kwargs), but doesn't crash
    the whole handler if the message being replied to was deleted in the
    meantime (race condition: user/another bot deletes their message between
    Telegram delivering the update and us calling reply_to — Telegram then
    returns 400 'message to be replied not found'). On that specific error we
    retry as a plain send_message (no reply link) instead of raising. Any
    other Telegram API error is re-raised unchanged so existing except
    blocks/logging still catch real problems.

    When `mark_non_chat=True` (default — used by menus, commands, wizards,
    and notices), the sent message is recorded in `bot_media_messages` so
    plain replies to it (without `L`/`ال`) do not trigger AI chat replies."""
    try:
        sent = bot_instance.reply_to(message, text, **kwargs)
    except apihelper.ApiTelegramException as e:
        if "message to be replied not found" in str(e).lower():
            log.info("reply_to target missing (chat %s) — falling back to send_message", message.chat.id)
            sent = bot_instance.send_message(message.chat.id, text, **kwargs)
        else:
            raise
    if mark_non_chat and sent is not None:
        try:
            from services.reactions import mark_non_chat_message

            mark_non_chat_message(sent, kind=non_chat_kind)
        except Exception:
            pass
    return sent


def _next_draft_id() -> int:
    """Return a non-zero positive 32-bit integer draft_id for sendMessageDraft."""
    return secrets.randbelow(2_000_000_000) + 1


def _can_use_draft(bot_instance, message) -> bool:
    """Telegram's sendMessageDraft only works in private chats."""
    chat = getattr(message, "chat", None)
    if getattr(chat, "type", None) != "private":
        return False
    return callable(getattr(bot_instance, "send_message_draft", None))


def _send_draft_safe(bot_instance, chat_id, draft_id, text, thread_id=None, can_stop=True):
    """Call `send_message_draft` with Bot API 10.2+ `can_stop=True` and
    graceful fallback when running against older servers or test stubs.
    Returns True on success, False if draft streaming is unsupported/failed."""
    fn = getattr(bot_instance, "send_message_draft", None)
    if not callable(fn):
        return False
    payload_text = (text or "")[:4096]
    base_kwargs = {}
    if thread_id is not None:
        base_kwargs["message_thread_id"] = thread_id

    if can_stop:
        try:
            fn(
                chat_id,
                draft_id,
                payload_text,
                can_stop=True,
                keep_on_stop=False,
                **base_kwargs,
            )
            return True
        except TypeError:
            # Older pyTelegramBotAPI or simple test stub without can_stop/keep_on_stop
            pass
        except apihelper.ApiTelegramException as e:
            err_l = str(e).lower()
            if "can_stop" not in err_l and "keep_on_stop" not in err_l:
                log.debug("send_message_draft failed (chat %s): %s", chat_id, e)
                return False
        except Exception as e:
            log.debug("send_message_draft unexpected error (chat %s): %s", chat_id, e)
            return False

    try:
        fn(chat_id, draft_id, payload_text, **base_kwargs)
        return True
    except Exception as e:
        log.debug("send_message_draft fallback failed (chat %s): %s", chat_id, e)
        return False


def build_stop_keyboard(token: str):
    """Build a compact inline Stop button for non-draft streaming (groups & fallback)."""
    if not token:
        return None
    kb = types.InlineKeyboardMarkup()
    kb.row(types.InlineKeyboardButton("⏹ توقف", callback_data=f"stopstream_{token}"))
    return kb


# =========================
# Streaming helper wrappers (L bot)
# =========================
def stream_to_telegram(message, messages, placeholder_id=None, request_entry=None, client=None, progress=None):
    """Wrapper for the L bot. Returns (final_full_text, status_error, msg_ids).
    `client` overrides the LLM client (photo turns pass the vision client)."""
    return stream_to_telegram_generic(
        bot,
        message,
        messages,
        placeholder_id,
        request_entry=request_entry,
        client=client,
        progress=progress,
    )


def finalize_message(
    message,
    placeholder_id,
    full_text,
    msg_ids=None,
    *,
    rich_buttons=None,
    button_align: str = "center",
    button_divider: bool = True,
):
    """Wrapper for the L bot."""
    finalize_message_generic(
        bot,
        message,
        placeholder_id,
        full_text,
        msg_ids,
        rich_buttons=rich_buttons,
        button_align=button_align,
        button_divider=button_divider,
    )


def finalize_stopped_message(message, placeholder_id, full_text, msg_ids=None):
    """Wrapper for the L bot."""
    finalize_stopped_message_generic(bot, message, placeholder_id, full_text, msg_ids)


# =========================
# Generic Streaming/Finalize & Cancellation Registry
# =========================
_active_requests = {}           # (chat_id, user_id) -> latest in-flight entry
_active_by_token = {}           # stop_token -> live entry
_active_by_draft = {}           # (chat_id, draft_id) -> live entry
_all_inflight_ids = set()       # ids of every live entry
_active_requests_lock = threading.Lock()


def _register_active_request(chat_id, user_id, placeholder_id=None, draft_id=None, use_draft=False):
    """Register an in-flight request and return its UNIQUE entry dict.

    Supports all three stop paths simultaneously:
      1. Private native Stop button (`stopped_message_generation` via `(chat_id, draft_id)`)
      2. Group/fallback inline `⏹ توقف` button (`stopstream_<token>`)
      3. Classic `/stop` command (private latest or group reply-to-placeholder)
    """
    cid = int(chat_id)
    uid = int(user_id)
    pid = int(placeholder_id) if placeholder_id is not None else None
    did = int(draft_id) if draft_id is not None else None
    token = secrets.token_hex(4)
    key = (cid, uid)
    entry = {
        "cancel": False,
        "placeholder_id": pid,
        "draft_id": did,
        "use_draft": bool(use_draft and did is not None),
        "token": token,
        "chat_id": cid,
        "user_id": uid,
        "_key": key,
        "born": time.time(),  # turn start: post-reset resurrection guard
    }
    with _active_requests_lock:
        _active_requests[key] = entry
        _active_by_token[token] = entry
        if did is not None:
            _active_by_draft[(cid, did)] = entry
        _all_inflight_ids.add(id(entry))
    return entry


def _update_entry_placeholder(entry, placeholder_id):
    if entry is None or placeholder_id is None:
        return
    with _active_requests_lock:
        entry["placeholder_id"] = int(placeholder_id)


def _cancel_active_request(chat_id, user_id):
    """Set the cancel flag on the user's most recent in-flight request, if any.
    Returns True/placeholder_id if cancelled, or None if idle."""
    with _active_requests_lock:
        entry = _active_requests.get((int(chat_id), int(user_id)))
    if entry:
        entry["cancel"] = True
        pid = entry.get("placeholder_id")
        return pid if pid is not None else True
    return None


def _cancel_active_request_by_draft(chat_id, draft_id=None):
    """Cancel an in-flight private draft stream triggered by Telegram's
    `stopped_message_generation` update. Returns True if matched."""
    try:
        cid = int(chat_id)
    except (TypeError, ValueError):
        return False
    entry = None
    with _active_requests_lock:
        if draft_id is not None:
            try:
                entry = _active_by_draft.get((cid, int(draft_id)))
            except (TypeError, ValueError):
                entry = None
        if entry is None:
            # Fallback: private chat_id == user_id
            entry = _active_requests.get((cid, cid))
        if entry is None:
            for e in _active_by_draft.values():
                if e.get("chat_id") == cid:
                    entry = e
                    break
    if entry:
        entry["cancel"] = True
        return True
    return False


def _find_entry_by_token(token):
    if not token:
        return None
    with _active_requests_lock:
        return _active_by_token.get(str(token))


def drop_user_requests(user_id):
    """Cancel + remove every in-flight /stop entry of this user (Stage 2C
    reset). Streams observe the cancel flag at the next chunk; the registry
    is clean immediately. Never raises."""
    try:
        uid = int(user_id)
    except (TypeError, ValueError):
        return
    try:
        with _active_requests_lock:
            for key in [k for k in _active_requests if k[1] == uid]:
                entry = _active_requests.pop(key)
                entry["cancel"] = True
                _active_by_token.pop(entry.get("token"), None)
                if entry.get("draft_id") is not None:
                    _active_by_draft.pop((entry.get("chat_id"), entry.get("draft_id")), None)
                _all_inflight_ids.discard(id(entry))
    except Exception:
        log.warning("drop_user_requests failed", exc_info=True)


def _consume_active_request(entry):
    """Consume a specific request entry (the one returned by
    _register_active_request). Removes it from the registry only if it is
    still the current entry for its key. Returns whether cancellation was
    requested."""
    if entry is None:
        return False
    with _active_requests_lock:
        key = entry.get("_key")
        if key and _active_requests.get(key) is entry:
            _active_requests.pop(key, None)
        tok = entry.get("token")
        if tok and _active_by_token.get(tok) is entry:
            _active_by_token.pop(tok, None)
        did = entry.get("draft_id")
        cid = entry.get("chat_id")
        if did is not None and cid is not None and _active_by_draft.get((cid, did)) is entry:
            _active_by_draft.pop((cid, did), None)
        _all_inflight_ids.discard(id(entry))
    return bool(entry["cancel"])


def _is_group_admin(bot_instance, chat_id, user_id):
    """True if user_id is an administrator/creator of the group chat."""
    try:
        status = bot_instance.get_chat_member(chat_id, user_id).status
        return status in ("administrator", "creator")
    except Exception:
        return False


def _handle_stopped_generation_generic(bot_instance, stopped_event):
    """Handle Bot API 10.2+ `stopped_message_generation` update (native Stop button
    on `sendMessageDraft`)."""
    try:
        chat = getattr(stopped_event, "chat", None)
        chat_id = getattr(chat, "id", None)
        draft_id = getattr(stopped_event, "draft_id", None)
        if chat_id is None:
            return
        matched = _cancel_active_request_by_draft(chat_id, draft_id)
        log.info(
            "stopped_message_generation: chat=%s draft_id=%s matched=%s",
            chat_id, draft_id, matched,
        )
    except Exception:
        log.warning("stopped_message_generation handler error", exc_info=True)


def _handle_stop_callback_generic(bot_instance, call):
    """Handle inline `⏹ توقف` button (`stopstream_<token>`) for group & fallback streams."""
    try:
        data = getattr(call, "data", "") or ""
        if not data.startswith("stopstream_"):
            return
        token = data[len("stopstream_"):].strip()
        entry = _find_entry_by_token(token)
        if not entry:
            try:
                bot_instance.answer_callback_query(call.id, "این پردازش قبلاً تمام شده یا متوقف شده است.")
            except Exception:
                pass
            return

        call_msg = getattr(call, "message", None)
        call_chat = getattr(call_msg, "chat", None)
        call_chat_id = getattr(call_chat, "id", None)
        uid = getattr(getattr(call, "from_user", None), "id", None)

        if call_chat_id is None or int(call_chat_id) != entry["chat_id"]:
            try:
                bot_instance.answer_callback_query(call.id, "⛔ نامعتبر.", show_alert=True)
            except Exception:
                pass
            return

        from handlers.shared import is_admin

        authorized = (
            uid == entry["user_id"]
            or is_admin(uid)
            or (getattr(call_chat, "type", "private") != "private" and _is_group_admin(bot_instance, call_chat_id, uid))
        )
        if not authorized:
            try:
                bot_instance.answer_callback_query(
                    call.id,
                    "⛔ فقط فرستنده درخواست یا مدیر گروه می‌تواند پردازش را متوقف کند.",
                    show_alert=True,
                )
            except Exception:
                pass
            return

        entry["cancel"] = True
        try:
            bot_instance.answer_callback_query(call.id, "⏹ در حال توقف")
        except Exception:
            pass
        if call_msg is not None and getattr(call_msg, "message_id", None):
            try:
                bot_instance.edit_message_reply_markup(
                    chat_id=call_chat_id, message_id=call_msg.message_id, reply_markup=None,
                )
            except Exception:
                pass
    except Exception:
        log.error("STOP CALLBACK ERROR", exc_info=True)
        try:
            bot_instance.answer_callback_query(call.id, "❌ خطا در توقف پردازش.")
        except Exception:
            pass


def _handle_stop_generic(bot_instance, message):
    """Shared /stop logic for both bots.

    Private chat: a plain /stop cancels whatever this user has in flight —
    no reply needed. Groups: the /stop MUST be a reply to the bot's
    "در حال پردازش" placeholder so it's unambiguous WHICH run gets
    stopped; only that run's owner (or a group admin) may stop it. Nothing
    in flight → friendly no-op message.
    """
    try:
        chat_id = message.chat.id
        user_id = message.from_user.id

        if message.chat.type == "private":
            if _cancel_active_request(chat_id, user_id):
                _safe_reply_to(bot_instance, message, STOP_LABEL)
            else:
                _safe_reply_to(bot_instance, message, "چیزی در حال پردازش نیست.")
            return

        reply = message.reply_to_message
        if not reply:
            _safe_reply_to(
                bot_instance, message,
                "⚠️ برای توقف پردازش، روی پیام «در حال پردازش» ربات ریپلای بزن و `/stop` رو بفرست (یا دکمه «⏹ توقف» رو بزن).",
                parse_mode="Markdown",
            )
            return

        target_key = None
        target_entry = None
        with _active_requests_lock:
            for entry in list(_active_by_token.values()):
                key = entry.get("_key")
                if key and key[0] == int(chat_id) and entry.get("placeholder_id") == int(reply.message_id):
                    target_key = key
                    target_entry = entry
                    break
            if not target_entry:
                for entry in list(_active_requests.values()):
                    key = entry.get("_key")
                    if key and key[0] == int(chat_id) and entry.get("placeholder_id") == int(reply.message_id):
                        target_key = key
                        target_entry = entry
                        break
        if not target_entry:
            _safe_reply_to(
                bot_instance, message,
                "این پیام «در حال پردازش» فعالی پیدا نشد — شاید تموم شده باشه.",
            )
            return

        from handlers.shared import is_admin

        if user_id != target_key[1] and not is_admin(user_id) and not _is_group_admin(bot_instance, chat_id, user_id):
            _safe_reply_to(
                bot_instance, message,
                "⛔ این پردازش متعلق به شما نیست؛ فقط صاحبش یا مدیر گروه می‌تونه متوقفش کنه.",
            )
            return

        target_entry["cancel"] = True
        _safe_reply_to(bot_instance, message, "⏹ پردازش متوقف شد.")
    except Exception:
        log.error("STOP COMMAND ERROR", exc_info=True)
        try:
            _safe_reply_to(bot_instance, message, "❌ خطا در توقف پردازش.")
        except Exception:
            pass


# =========================
# Live Persian Progress Feed (Draft in Private / Editable Status+Stop in Groups)
# =========================
class ProgressTracker:
    """Renders a sleek, live-updating Persian progress log during multi-step
    work (URL/GitHub inspection, web search, voice/doc parsing, translation)
    and shares its transport & stop token with `stream_to_telegram_generic`.

    In private chats, updates stream ephemerally via `sendMessageDraft` with
    Telegram's native Stop button (`can_stop=True`). In groups (or if draft
    sending is unsupported), updates edit a placeholder message carrying an
    inline `⏹ توقف` button.
    """

    def __init__(
        self,
        bot_instance,
        message,
        request_entry,
        title: str = "در حال پردازش",
        use_draft=None,
        placeholder_id=None,
        reply_fn=None,
    ):
        self.bot = bot_instance
        self.message = message
        self.chat_id = message.chat.id
        self.thread_id = getattr(message, "message_thread_id", None)
        self.entry = request_entry
        self.title = title
        self._reply_fn = reply_fn or _safe_reply_to
        self.steps = []  # [{"text": str, "status": "running"|"done"|"warn", "detail": str}]
        self.placeholder_id = placeholder_id if placeholder_id is not None else (
            request_entry.get("placeholder_id") if request_entry else None
        )
        self.draft_id = request_entry.get("draft_id") if request_entry else None
        if use_draft is None:
            self.use_draft = bool(
                self.placeholder_id is None
                and self.draft_id is not None
                and _can_use_draft(bot_instance, message)
            )
        else:
            self.use_draft = bool(use_draft and self.draft_id is not None)
        self._last_pushed = ""
        self._last_push_time = 0.0

    def is_cancelled(self) -> bool:
        return bool(self.entry and self.entry.get("cancel"))

    def set_title(self, title: str, push: bool = True):
        self.title = title
        if push:
            self.push(force=True)

    def add_step(self, text: str, detail: str = "", status: str = "running", push: bool = True) -> int:
        self.steps.append({"text": str(text), "detail": str(detail or ""), "status": status})
        idx = len(self.steps) - 1
        if push:
            self.push(force=True)
        return idx

    def finish_step(self, idx: int, text: str = None, detail: str = None, status: str = "done", push: bool = True):
        if 0 <= idx < len(self.steps):
            if text is not None:
                self.steps[idx]["text"] = str(text)
            if detail is not None:
                self.steps[idx]["detail"] = str(detail)
            self.steps[idx]["status"] = status
        if push:
            self.push(force=True)

    def render_text(self) -> str:
        lines = [f"✦ {self.title}"]
        if self.steps:
            lines.append("")
            for st in self.steps:
                icon = "✓" if st["status"] == "done" else ("⚠" if st["status"] == "warn" else "▸")
                lines.append(f"{icon} {st['text']}")
                if st["detail"]:
                    for sub in str(st["detail"]).splitlines():
                        sub = sub.strip()
                        if sub:
                            lines.append(f"  └ {sub}")
        return "\n".join(lines)

    def _stop_markup(self):
        tok = self.entry.get("token") if self.entry else None
        return build_stop_keyboard(tok)

    def ensure_placeholder(self, initial_text=None):
        """Ensure a real placeholder message exists (for group chat or draft fallback)."""
        if self.placeholder_id is not None:
            return self.placeholder_id
        txt = initial_text or self.render_text()
        extra_kw = {"mark_non_chat": False} if self._reply_fn is _safe_reply_to else {}
        try:
            msg = self._reply_fn(self.bot, self.message, txt, reply_markup=self._stop_markup(), **extra_kw)
        except Exception:
            msg = self._reply_fn(self.bot, self.message, txt, **extra_kw)
        self.placeholder_id = getattr(msg, "message_id", None)
        _update_entry_placeholder(self.entry, self.placeholder_id)
        if self.entry is not None:
            self.entry["use_draft"] = False
        self._last_pushed = txt
        self._last_push_time = time.time()
        return self.placeholder_id

    def push(self, force: bool = False):
        """Push the current progress view to Telegram (draft or placeholder edit)."""
        if self.is_cancelled():
            return
        text = self.render_text()
        now = time.time()
        if not force and text == self._last_pushed:
            return
        if not force and (now - self._last_push_time) < 0.3:
            return

        if self.use_draft:
            ok = _send_draft_safe(
                self.bot, self.chat_id, self.draft_id, text, thread_id=self.thread_id, can_stop=True,
            )
            if ok:
                self._last_pushed = text
                self._last_push_time = now
                return
            # Draft unsupported/failed -> seamlessly switch to placeholder + inline Stop button
            self.use_draft = False
            self.ensure_placeholder(initial_text=text)
            return

        if self.placeholder_id is None:
            self.ensure_placeholder(initial_text=text)
            return

        if text == self._last_pushed:
            return
        try:
            self.bot.edit_message_text(
                text,
                chat_id=self.chat_id,
                message_id=self.placeholder_id,
                reply_markup=self._stop_markup(),
            )
            self._last_pushed = text
            self._last_push_time = now
        except Exception:
            pass


def begin_stream_session(
    bot_instance,
    message,
    title: str = "در حال پردازش",
    existing_placeholder_id=None,
    reply_fn=None,
):
    """Create a registered request entry + ProgressTracker ready for streaming.
    Returns `(req_entry, progress)`."""
    use_draft = existing_placeholder_id is None and _can_use_draft(bot_instance, message)
    draft_id = _next_draft_id() if use_draft else None
    entry = _register_active_request(
        message.chat.id,
        message.from_user.id,
        placeholder_id=existing_placeholder_id,
        draft_id=draft_id,
        use_draft=use_draft,
    )
    progress = ProgressTracker(
        bot_instance,
        message,
        entry,
        title=title,
        use_draft=use_draft,
        placeholder_id=existing_placeholder_id,
        reply_fn=reply_fn,
    )
    entry["_progress"] = progress
    return entry, progress


# =========================
# Streaming Loop
# =========================
def stream_to_telegram_generic(
    bot_instance,
    message,
    messages,
    placeholder_id=None,
    request_entry=None,
    client=None,
    progress=None,
):
    """Consume the streaming LLM response and stream live to Telegram.

    - In private chats (when `progress`/`request_entry` uses `sendMessageDraft`),
      streams smoothly via `send_message_draft(..., can_stop=True)` with zero
      intermediate message edits; returns `msg_ids=[]` so `finalize_message_generic`
      persists the complete Native Rich Message.
    - In groups (or fallback when draft is unavailable), live-edits the
      placeholder message(s) with an inline `⏹ توقف` button.

    Returns `(final_full_text, status_error, message_ids)`.
    """
    full = ""
    last_edit = 0.0
    last_rendered = ""
    got_status_error = None
    interrupted = False
    stopped = False
    MAX_MSG = 3800
    reply_id = getattr(message, "message_id", None)
    thread_id = getattr(message, "message_thread_id", None)

    def _is_cancelled():
        entry = request_entry or _active_requests.get((message.chat.id, message.from_user.id), {})
        return bool(entry.get("cancel"))

    if progress is None and request_entry is not None:
        progress = request_entry.get("_progress")
    if progress is not None and placeholder_id is None:
        placeholder_id = progress.placeholder_id

    use_draft = False
    draft_id = None
    if progress is not None and progress.use_draft and progress.draft_id is not None:
        use_draft = True
        draft_id = progress.draft_id
    elif (
        placeholder_id is None
        and request_entry is not None
        and request_entry.get("use_draft")
        and request_entry.get("draft_id") is not None
        and _can_use_draft(bot_instance, message)
    ):
        use_draft = True
        draft_id = request_entry["draft_id"]

    stop_token = request_entry.get("token") if request_entry else None
    stop_kb = build_stop_keyboard(stop_token)

    msg_ids = []
    if not use_draft:
        if placeholder_id is None:
            if progress is not None:
                placeholder_id = progress.ensure_placeholder("✦ در حال پردازش")
            else:
                try:
                    sent = _safe_reply_to(
                        bot_instance, message, "✦ در حال پردازش",
                        reply_markup=stop_kb, mark_non_chat=False,
                    )
                except Exception:
                    sent = _safe_reply_to(
                        bot_instance, message, "✦ در حال پردازش",
                        mark_non_chat=False,
                    )
                placeholder_id = getattr(sent, "message_id", None)
                _update_entry_placeholder(request_entry, placeholder_id)
        if placeholder_id is not None:
            msg_ids.append((message.chat.id, placeholder_id))

    def _segment_start():
        return max(0, (len(msg_ids) - 1) * MAX_MSG)

    def _switch_to_placeholder_mode(initial_text):
        nonlocal use_draft, placeholder_id
        use_draft = False
        if progress is not None:
            progress.use_draft = False
            placeholder_id = progress.ensure_placeholder(initial_text=initial_text)
        else:
            try:
                sent = _safe_reply_to(
                    bot_instance, message, initial_text,
                    reply_markup=stop_kb, mark_non_chat=False,
                )
            except Exception:
                sent = _safe_reply_to(
                    bot_instance, message, initial_text,
                    mark_non_chat=False,
                )
            placeholder_id = getattr(sent, "message_id", None)
            _update_entry_placeholder(request_entry, placeholder_id)
        if placeholder_id is not None and not msg_ids:
            msg_ids.append((message.chat.id, placeholder_id))

    if _is_cancelled():
        return None, "stopped", msg_ids

    stream_gen = None
    try:
        stream_gen = (client or agnes).stream_chat(messages)
        for kind, value in stream_gen:
            if kind == "status":
                got_status_error = value
                break
            if kind == "error":
                interrupted = True
                break

            if _is_cancelled():
                if not full.strip():
                    return None, "stopped", msg_ids
                interrupted = True
                stopped = True
                break

            full += value
            now = time.time()

            if not full.strip():
                continue

            if use_draft:
                if now - last_edit >= STREAM_DRAFT_INTERVAL and full != last_rendered:
                    if len(full) > MAX_MSG:
                        display = "…\n" + full[-MAX_MSG:] + " ▌"
                    else:
                        display = full + " ▌"
                    ok = _send_draft_safe(
                        bot_instance, message.chat.id, draft_id, display,
                        thread_id=thread_id, can_stop=True,
                    )
                    if ok:
                        last_rendered = full
                        last_edit = now
                    else:
                        # Fallback mid-stream to classic placeholder edits
                        _switch_to_placeholder_mode(display[:4096])
                        last_rendered = full
                        last_edit = now
                continue

            # Classic edit_message_text path (groups & fallback)
            while len(full) - _segment_start() >= MAX_MSG:
                seg_start = _segment_start()
                try:
                    prev = msg_ids[-1]
                    batch_text = full[seg_start : seg_start + MAX_MSG].rstrip()
                    bot_instance.edit_message_text(
                        text=batch_text,
                        chat_id=message.chat.id,
                        message_id=prev[1],
                    )
                except Exception:
                    pass
                try:
                    try:
                        continuation = bot_instance.send_message(
                            message.chat.id,
                            "▌ ادامه",
                            reply_to_message_id=reply_id,
                            reply_markup=stop_kb,
                        )
                    except TypeError:
                        continuation = bot_instance.send_message(
                            message.chat.id,
                            "▌ ادامه",
                            reply_to_message_id=reply_id,
                        )
                    msg_ids.append((message.chat.id, continuation.message_id))
                except Exception:
                    break

            if now - last_edit >= STREAM_EDIT_INTERVAL and full != last_rendered:
                try:
                    display = full[_segment_start():] + " ▌"
                    try:
                        bot_instance.edit_message_text(
                            text=display,
                            chat_id=message.chat.id,
                            message_id=msg_ids[-1][1],
                            reply_markup=stop_kb,
                        )
                    except TypeError:
                        bot_instance.edit_message_text(
                            text=display,
                            chat_id=message.chat.id,
                            message_id=msg_ids[-1][1],
                        )
                    last_rendered = full
                    last_edit = now
                except Exception:
                    last_edit = now
    except Exception:
        log.error("stream_to_telegram_generic: unexpected error mid-stream", exc_info=True)
        interrupted = True
    finally:
        if stream_gen is not None and hasattr(stream_gen, "close"):
            try:
                stream_gen.close()
            except Exception:
                pass

    if got_status_error is not None and not full.strip():
        return None, got_status_error, msg_ids

    if interrupted:
        if stopped:
            return (full or None), "stopped", msg_ids
        if full.strip():
            full = full.rstrip() + (
                "\n\n⚠️ _اتصال قطع شد؛ ممکن است پاسخ ناقص باشد. در صورت نیاز دوباره بپرسید._"
            )
        else:
            return None, "network_error", msg_ids

    return full, None, msg_ids


def finalize_message_generic(
    bot_instance,
    message,
    placeholder_id,
    full_text,
    msg_ids=None,
    *,
    rich_buttons=None,
    button_align: str = "center",
    button_divider: bool = True,
):
    """Render the final text as a **Telegram Native Rich Message** (Bot API 10.1+/10.3+
    `InputRichMessage` with native tables, headings, LaTeX math, `<details>`,
    blockquotes, code blocks, RTL, and embedded `<tg-button-row>` / `RichMessageButton`
    actions, up to 32K chars).

    Handles both:
    - Draft-streamed turns (`placeholder_id is None` and empty `msg_ids`): sends
      the persisted message directly via `send_rich_message` (HTML -> plain fallback)
      and populates `msg_ids[:]`.
    - Placeholder-edited turns (groups & fallback): edits in-place or replaces the
      placeholder(s), automatically removing any inline Stop keyboard.
    """
    from services.rich_format import (
        build_input_rich_message,
        build_styled_inline_keyboard,
        render_telegram_html_chunks,
        split_rich_markdown,
    )

    clean_text = (full_text or "").strip() or "داده‌ای برای تحلیل یافت نشد."
    rich_parts = split_rich_markdown(clean_text)
    target_chat = msg_ids[0][0] if msg_ids else message.chat.id
    target_mid = msg_ids[0][1] if msg_ids else placeholder_id
    orig_mid = getattr(message, "message_id", None)

    def _reply_params():
        if not orig_mid or not hasattr(types, "ReplyParameters"):
            return None
        return types.ReplyParameters(message_id=orig_mid, allow_sending_without_reply=True)

    # ---- Primary path: Native Telegram Rich Message (Bot API 10.1+/10.3+) ----
    if rich_parts and hasattr(bot_instance, "send_rich_message"):
        first_has_btns = bool(rich_buttons) and len(rich_parts) == 1
        first_rich = build_input_rich_message(
            rich_parts[0],
            buttons=rich_buttons if first_has_btns else None,
            button_align=button_align,
            button_divider=button_divider,
        )
        if first_rich is not None:
            rich_ok = False
            new_first_mid = target_mid

            # 1a. If we have a placeholder message, try in-place editMessageText with rich_message
            if target_mid is not None:
                try:
                    bot_instance.edit_message_text(
                        chat_id=target_chat,
                        message_id=target_mid,
                        rich_message=first_rich,
                    )
                    rich_ok = True
                except Exception as edit_err:
                    if "message is not modified" in str(edit_err).lower():
                        rich_ok = True

            # 1b. Draft mode (no placeholder) OR in-place edit refused -> sendRichMessage
            if not rich_ok:
                try:
                    sent_msg = bot_instance.send_rich_message(
                        target_chat, first_rich, reply_parameters=_reply_params(),
                    )
                    new_first_mid = getattr(sent_msg, "message_id", target_mid)
                    rich_ok = True
                except Exception:
                    # If server is pre-10.3 and rejected <tg-button-row>, retry RichMessage
                    # without embedded buttons + styled fallback keyboard.
                    if first_has_btns:
                        plain_rich = build_input_rich_message(rich_parts[0])
                        if plain_rich is not None:
                            try:
                                fb_kb = build_styled_inline_keyboard(rich_buttons)
                                send_kw = {"reply_parameters": _reply_params()}
                                if fb_kb is not None:
                                    send_kw["reply_markup"] = fb_kb
                                sent_msg = bot_instance.send_rich_message(
                                    target_chat, plain_rich, **send_kw,
                                )
                                new_first_mid = getattr(sent_msg, "message_id", target_mid)
                                rich_ok = True
                            except Exception:
                                log.debug("Native Rich Message failed; falling back to HTML", exc_info=True)
                    else:
                        log.debug("Native Rich Message failed; falling back to HTML", exc_info=True)

                if rich_ok:
                    # Delete replaced plain streaming placeholder(s), if any
                    old_ids = list(msg_ids) if msg_ids else (
                        [(target_chat, target_mid)] if target_mid is not None else []
                    )
                    for ocid, omid in old_ids:
                        try:
                            bot_instance.delete_message(ocid, omid)
                        except Exception:
                            pass

            if rich_ok:
                # If we edited msg_ids[0] in-place and there were extra streaming chunks, remove them
                if msg_ids and new_first_mid == target_mid and len(msg_ids) > 1:
                    for ocid, omid in msg_ids[1:]:
                        try:
                            bot_instance.delete_message(ocid, omid)
                        except Exception:
                            pass
                final_ids = [(target_chat, new_first_mid)] if new_first_mid is not None else []
                total_extra = len(rich_parts) - 1
                for idx_ex, extra_md in enumerate(rich_parts[1:]):
                    is_last_extra = idx_ex == total_extra - 1
                    extra_has_btns = bool(rich_buttons) and is_last_extra
                    extra_rich = build_input_rich_message(
                        extra_md,
                        buttons=rich_buttons if extra_has_btns else None,
                        button_align=button_align,
                        button_divider=button_divider,
                    )
                    if extra_rich is not None:
                        try:
                            em = bot_instance.send_rich_message(target_chat, extra_rich)
                            final_ids.append((target_chat, getattr(em, "message_id", new_first_mid)))
                            continue
                        except Exception:
                            if extra_has_btns:
                                plain_ex = build_input_rich_message(extra_md)
                                if plain_ex is not None:
                                    try:
                                        fb_kb = build_styled_inline_keyboard(rich_buttons)
                                        em = bot_instance.send_rich_message(
                                            target_chat, plain_ex, reply_markup=fb_kb,
                                        )
                                        final_ids.append((target_chat, getattr(em, "message_id", new_first_mid)))
                                        continue
                                    except Exception:
                                        pass
                    for html_c, plain_c in render_telegram_html_chunks(extra_md):
                        try:
                            em = bot_instance.send_message(
                                target_chat, html_c, parse_mode="HTML", disable_web_page_preview=True,
                            )
                        except Exception:
                            em = bot_instance.send_message(
                                target_chat, plain_c, disable_web_page_preview=True,
                            )
                        final_ids.append((target_chat, getattr(em, "message_id", new_first_mid)))
                if msg_ids is not None:
                    msg_ids[:] = final_ids
                return

    # ---- Fallback path: Telegram HTML -> Plain Text ----
    chunks = render_telegram_html_chunks(clean_text)
    if not chunks:
        chunks = [("داده‌ای برای تحلیل یافت نشد.", "داده‌ای برای تحلیل یافت نشد.")]
    fallback_kb = build_styled_inline_keyboard(rich_buttons) if rich_buttons else None

    def _edit_rich(chat_id, msg_id, html_txt, plain_txt, markup=None):
        kw = {"disable_web_page_preview": True}
        if markup is not None:
            kw["reply_markup"] = markup
        try:
            bot_instance.edit_message_text(
                html_txt,
                chat_id=chat_id,
                message_id=msg_id,
                parse_mode="HTML",
                **kw,
            )
        except Exception as e:
            if "message is not modified" in str(e).lower():
                return
            try:
                bot_instance.edit_message_text(
                    plain_txt,
                    chat_id=chat_id,
                    message_id=msg_id,
                    **kw,
                )
            except Exception:
                pass

    def _send_rich(chat_id, html_txt, plain_txt, reply_to_mid=None, markup=None):
        kwargs = {"disable_web_page_preview": True}
        if reply_to_mid is not None:
            kwargs["reply_to_message_id"] = reply_to_mid
        if markup is not None:
            kwargs["reply_markup"] = markup
        try:
            return bot_instance.send_message(chat_id, html_txt, parse_mode="HTML", **kwargs)
        except Exception:
            try:
                return bot_instance.send_message(chat_id, plain_txt, **kwargs)
            except apihelper.ApiTelegramException as e:
                if "message to be replied not found" in str(e).lower() and "reply_to_message_id" in kwargs:
                    kwargs.pop("reply_to_message_id", None)
                    return bot_instance.send_message(chat_id, plain_txt, **kwargs)
                raise

    if target_mid is None:
        # Draft mode fallback (no placeholder to edit): send fresh message(s)
        final_ids = []
        last_idx = len(chunks) - 1
        for idx, (html_txt, plain_txt) in enumerate(chunks):
            sent = _send_rich(
                target_chat,
                html_txt,
                plain_txt,
                reply_to_mid=orig_mid if idx == 0 else None,
                markup=fallback_kb if idx == last_idx else None,
            )
            sid = getattr(sent, "message_id", None)
            if sid is not None:
                final_ids.append((target_chat, sid))
        if msg_ids is not None:
            msg_ids[:] = final_ids
        return

    if msg_ids:
        last_chunk_idx = max(len(msg_ids), len(chunks)) - 1
        for i, (chat_id, msg_id) in enumerate(msg_ids):
            html_txt, plain_txt = chunks[i] if i < len(chunks) else ("—", "—")
            _edit_rich(
                chat_id, msg_id, html_txt, plain_txt,
                markup=fallback_kb if i == last_chunk_idx else None,
            )
        for j, (html_txt, plain_txt) in enumerate(chunks[len(msg_ids):], start=len(msg_ids)):
            sent = _send_rich(
                message.chat.id, html_txt, plain_txt,
                markup=fallback_kb if j == last_chunk_idx else None,
            )
            sid = getattr(sent, "message_id", None)
            if sid is not None:
                msg_ids.append((message.chat.id, sid))
        return

    first_html, first_plain = chunks[0]
    _edit_rich(
        message.chat.id, target_mid, first_html, first_plain,
        markup=fallback_kb if len(chunks) == 1 else None,
    )
    for j, (html_txt, plain_txt) in enumerate(chunks[1:], start=1):
        _send_rich(
            message.chat.id, html_txt, plain_txt,
            markup=fallback_kb if j == len(chunks) - 1 else None,
        )


def finalize_stopped_message_generic(bot_instance, message, placeholder_id, full_text, msg_ids=None):
    """Finalize a user-stopped stream:
    - If partial text was generated, persist/keep it cleanly with a `⏹ متوقف شد.` footer.
    - If stopped before any output was produced, display `⏹ متوقف شد.` cleanly.
    """
    clean_partial = (full_text or "").strip()
    if clean_partial:
        stopped_text = f"{clean_partial}\n\n{STOP_LABEL}"
        finalize_message_generic(bot_instance, message, placeholder_id, stopped_text, msg_ids)
        return

    # Nothing generated yet — remove any extra continuation messages and show stop notice.
    for _cid, _mid in (msg_ids or [])[1:]:
        try:
            bot_instance.delete_message(_cid, _mid)
        except Exception:
            pass

    target_mid = msg_ids[0][1] if msg_ids else placeholder_id
    if target_mid is not None:
        try:
            bot_instance.edit_message_text(
                STOP_LABEL, chat_id=message.chat.id, message_id=target_mid,
            )
            return
        except Exception:
            pass
    try:
        _safe_reply_to(bot_instance, message, STOP_LABEL)
    except Exception:
        pass


def send_error_to_stream(bot_instance, message, placeholder_id, text, msg_ids=None):
    """Display an error message cleanly whether streaming ran via draft or placeholder."""
    target_mid = msg_ids[0][1] if msg_ids else placeholder_id
    if target_mid is not None:
        try:
            bot_instance.edit_message_text(text, chat_id=message.chat.id, message_id=target_mid)
            return
        except Exception:
            pass
    try:
        _safe_reply_to(bot_instance, message, text)
    except Exception:
        try:
            bot_instance.send_message(message.chat.id, text)
        except Exception:
            pass


def sanitize_backtick_span(text):
    """For user text placed inside legacy-Markdown `code spans`: an embedded
    backtick terminates the span and anything after it gets parsed as
    entities (400 on stray _ * [). Inside a code span backslashes are NOT
    escapes, so the only fix is to strip the backticks themselves."""
    return str(text or "").replace("`", "'")


def rate_limited_reply(message, category):
    """Check rate limit + daily quota; reply + return False if blocked.
    Admins and VIP users bypass all per-user rate limits & daily quotas."""
    uid = message.from_user.id
    try:
        from handlers.shared import is_admin

        if is_admin(uid):
            return True
    except Exception:
        pass
    try:
        from services import panel_controls as pc

        if not pc.is_vip(uid):
            allowed, scope = rate_limiter.allow(category, uid)
            if not allowed:
                METRICS["ratelimited"] += 1
                if scope == "global":
                    _safe_reply_to(bot, message, "سرور تحت فشار ترافیکی است. لطفاً کمی بعد تلاش کنید.")
                else:
                    _safe_reply_to(
                        bot, message, "تعداد درخواستهای شما بیش از حد مجاز است. کمی صبر کنید."
                    )
                return False
            if not pc.quota_guard_reply(bot, message, category):
                return False
        return True
    except Exception:
        allowed, scope = rate_limiter.allow(category, uid)
        if not allowed:
            METRICS["ratelimited"] += 1
            if scope == "global":
                _safe_reply_to(bot, message, "سرور تحت فشار ترافیکی است. لطفاً کمی بعد تلاش کنید.")
            else:
                _safe_reply_to(
                    bot, message, "تعداد درخواستهای شما بیش از حد مجاز است. کمی صبر کنید."
                )
            return False
        return True

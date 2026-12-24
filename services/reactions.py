"""Smart Telegram message reactions powered by Gemini Decision 2.

Handles:
  1. Discovering a chat's active emoji reactions via `bot.get_chat(chat_id)`
     with an in-memory TTL cache (and instant default palette for DMs).
  2. Mapping official Telegram `ReactionTypeEmoji` strings (exact codepoints,
     e.g. `'❤'` without U+FE0F and `'🤣'` rather than `'😂'`) to semantic
     criteria for `services.decision_api.choose_reaction`.
  3. Applying reactions silently via `bot.set_message_reaction(...)` — all
     Telegram errors (disabled reactions, Guest Mode limitations, deleted
     message, missing rights) are swallowed cleanly with zero user-facing
     errors or admin alerts.
  4. Marking non-chat bot messages (menus, reminders, wizards, utility cards,
     notices) in `bot_media_messages` so replies without an explicit name call
     (`L` / `ال`) are evaluated for reactions instead of triggering the text LLM.
"""
from __future__ import annotations

import logging
import threading
import time

from telebot import types

from db import repo
from services import decision_api as decision_svc

log = logging.getLogger("L-bot")

# Exact official Telegram Bot API ReactionTypeEmoji codepoints + semantic hints.
REACTION_DESCRIPTIONS: dict[str, str] = {
    "❤": "Heart — gratitude, thanks ('ممنون', 'مرسی', 'دمت گرم'), love, warmth, appreciation.",
    "👍": "Thumbs up — agreement, approval, acknowledgment ('اوکی', 'باشه', 'حله'), good job.",
    "👎": "Thumbs down — disapproval, rude/profane insult, rejection, bad idea.",
    "🔥": "Fire — awesome, impressive, hype, epic, great work ('عالی', 'خفن', 'ایول').",
    "🥰": "Smiling face with hearts — sweet, affectionate, heartwarming appreciation.",
    "👏": "Clapping hands — congratulations, applause, well done ('آفرین', 'باریکلا').",
    "😁": "Beaming grin — playful, cheerful, lighthearted joke or smile.",
    "🤔": "Thinking — puzzling, skeptical, interesting thought.",
    "🤯": "Exploding head — mind-blowing, shocking revelation.",
    "😱": "Screaming in fear — extreme shock or horror.",
    "🤬": "Cursing/angry face — strong response to harsh profanity, swearing, or outrageous anger.",
    "😢": "Crying face — sadness, disappointment, sympathy.",
    "🎉": "Party popper — celebration, achievement, good news.",
    "🤩": "Star-struck — amazed, impressed, excited ('چه باحال').",
    "🤮": "Vomiting — disgust, gross content.",
    "💩": "Poop — sarcastic dismissal of trash talk, nonsense, or crude profanity.",
    "🙏": "Folded hands — humble thanks, polite request, prayer, respect ('دستت درد نکنه').",
    "👌": "OK hand — understood, confirmed, solid ('حله', 'اوکی', 'دقیقاً').",
    "🕊": "Dove — peace, calm, reconciliation.",
    "🤡": "Clown — deadpan mockery of ridiculous profanity, trolling, or absurd insults.",
    "🥱": "Yawning — bored, unimpressed, dismissing petty provocation.",
    "🥴": "Woozy — confused, dizzy, awkward.",
    "😍": "Heart eyes — admiring something awesome or lovely.",
    "🐳": "Whale — playful/cute positive reaction.",
    "❤\u200d🔥": "Heart on fire — intense love, passion, or epic hype.",
    "🌚": "Dark moon — playful sarcasm, dark humor, cheeky teasing.",
    "🌭": "Hotdog — silly/food joke.",
    "💯": "100 — completely true, spot on, total agreement ('دقیقاً', 'صد درصد').",
    "🤣": "Rolling laughing — funny joke, laughter ('😂😂', 'هههه', 'جر خوردم').",
    "⚡": "Lightning — fast, energetic, sharp.",
    "🍌": "Banana — goofy humor.",
    "🏆": "Trophy — victory, winning a game, top performance.",
    "💔": "Broken heart — heartbreak, sad loss, betrayal.",
    "🤨": "Raised eyebrow — calm skepticism, deadpan reaction to insults, weird claims, or sass.",
    "😐": "Neutral face — unimpressed deadpan stare at dry/awkward/rude remarks.",
    "🍓": "Strawberry — sweet/cute (also L's favorite!).",
    "🍾": "Champagne — celebration, milestone.",
    "💋": "Kiss — affectionate/flirty warmth.",
    "🖕": "Middle finger — blunt comeback to severe unprovoked cursing (only if appropriate).",
    "😈": "Smiling devil — mischievous, cheeky, playful evil.",
    "😴": "Sleeping — sleepy, tired, boring.",
    "😭": "Loudly crying — intense sadness or dramatic laughing/crying.",
    "🤓": "Nerd — nerdy, technical, smart detail.",
    "👻": "Ghost — spooky, playful ghosting.",
    "👨\u200d💻": "Technologist — coding, tech, programming.",
    "👀": "Eyes — watching closely, intrigued, suspicious.",
    "🎃": "Pumpkin — spooky/Halloween.",
    "🙈": "See-no-evil monkey — embarrassed, shy, awkward funny moment.",
    "😇": "Halo — innocent, wholesome, kind.",
    "😨": "Fearful — worried, anxious, nervous.",
    "🤝": "Handshake — deal, agreement, mutual respect.",
    "✍": "Writing hand — noted, taking notes.",
    "🤗": "Hugging — warm comfort, hug, friendly support.",
    "🫡": "Saluting — respectful acknowledgment, 'on it' / 'got it' ('چشم', 'اطاعت').",
    "🎅": "Santa — festive holiday.",
    "🎄": "Christmas tree — festive holiday.",
    "☃": "Snowman — winter/cold.",
    "💅": "Nail polish — sassy, unbothered, confident dismissal.",
    "🤪": "Zany — goofy, wild, chaotic fun.",
    "🗿": "Moai — deadpan stoic reaction to profanity, cringe, or absurd statements.",
    "🆒": "Cool — cool/chill.",
    "💘": "Heart with arrow — sweet love/affection.",
    "🙉": "Hear-no-evil — playful refusal to hear nonsense.",
    "🦄": "Unicorn — rare/magical.",
    "😘": "Blowing a kiss — warm affection.",
    "💊": "Pill — medicine/health.",
    "🙊": "Speak-no-evil — oops, secret, cheeky silence.",
    "😎": "Sunglasses — cool, confident, smooth.",
    "👾": "Alien monster — gaming, retro games.",
    "🤷\u200d♂": "Man shrugging — dunno, indifferent, whatever.",
    "🤷": "Shrugging — indifferent, whatever, unsure.",
    "🤷\u200d♀": "Woman shrugging — dunno, indifferent, whatever.",
    "😡": "Pouting angry face — annoyed/angry at insults or frustration.",
}

# Curated high-signal subset (24 choices) used when a chat allows all standard
# reactions (DM or group with available_reactions=None) or when a group enables
# >25 reactions, keeping Gemini Decision 2's choice distribution sharp & fast.
DEFAULT_REACTIONS: tuple[str, ...] = (
    "❤",
    "👍",
    "👎",
    "🔥",
    "🤣",
    "👏",
    "🙏",
    "👌",
    "💯",
    "🎉",
    "🤩",
    "🥰",
    "🫡",
    "🤝",
    "😎",
    "👀",
    "🤔",
    "🤯",
    "😢",
    "💔",
    "🤨",
    "😐",
    "🤡",
    "🗿",
    "🤬",
)

MAX_REACTION_CHOICES = 25

# Common user/model emoji variants -> exact Telegram Bot API ReactionTypeEmoji strings
_EMOJI_ALIASES: dict[str, str] = {
    "❤️": "❤",
    "❤️‍🔥": "❤\u200d🔥",
    "😂": "🤣",
    "🕊️": "🕊",
    "✍️": "✍",
    "☃️": "☃",
    "🤷‍♂️": "🤷\u200d♂",
    "🤷‍♀️": "🤷\u200d♀",
}

_CHAT_REACTIONS_TTL = 300.0
_CHAT_REACTIONS_FALLBACK_TTL = 60.0
_CHAT_REACTIONS_MAX_ENTRIES = 512
_CACHE_LOCK = threading.Lock()
# key: (bot_token_or_id, chat_id_str) -> (expires_monotonic, list_of_emojis)
_CHAT_REACTIONS_CACHE: dict[tuple[str, str], tuple[float, list[str]]] = {}


def normalize_reaction_emoji(emoji: str) -> str:
    """Normalize common Unicode variation-selector variants to Telegram's exact string."""
    s = str(emoji or "").strip()
    if not s:
        return ""
    if s in REACTION_DESCRIPTIONS:
        return s
    if s in _EMOJI_ALIASES:
        return _EMOJI_ALIASES[s]
    stripped = s.replace("\ufe0f", "")
    if stripped in REACTION_DESCRIPTIONS:
        return stripped
    return s


def _bot_cache_id(bot_instance) -> str:
    tok = getattr(bot_instance, "token", None)
    if tok:
        return str(tok).split(":", 1)[0]
    return str(id(bot_instance))


def clear_reaction_cache(chat_id=None) -> None:
    """Clear cached chat reaction lists (all chats or one specific chat)."""
    with _CACHE_LOCK:
        if chat_id is None:
            _CHAT_REACTIONS_CACHE.clear()
            return
        cid = str(chat_id)
        for k in [key for key in _CHAT_REACTIONS_CACHE if key[1] == cid]:
            _CHAT_REACTIONS_CACHE.pop(k, None)


def _cap_reaction_choices(emojis: list[str], limit: int = MAX_REACTION_CHOICES) -> list[str]:
    """Keep at most `limit` distinct emojis, prioritizing DEFAULT_REACTIONS order."""
    seen: set[str] = set()
    ordered: list[str] = []
    avail_set = set(emojis)
    for emo in DEFAULT_REACTIONS:
        if emo in avail_set and emo not in seen:
            seen.add(emo)
            ordered.append(emo)
            if len(ordered) >= limit:
                return ordered
    for emo in emojis:
        if emo not in seen:
            seen.add(emo)
            ordered.append(emo)
            if len(ordered) >= limit:
                return ordered
    return ordered


def get_chat_available_reactions(
    bot_instance,
    chat_id,
    chat_type: str = "",
    *,
    is_guest: bool = False,
) -> list[str]:
    """Return the active standard emoji reactions allowed in `chat_id`.

    - Private chats always allow all standard Telegram reactions -> `DEFAULT_REACTIONS`.
    - Groups/supergroups query `bot.get_chat(chat_id).available_reactions` (5m TTL cache):
      * `None`  -> all standard reactions allowed -> `DEFAULT_REACTIONS`
      * `[]`    -> reactions disabled in this group -> `[]`
      * `[...]` -> only the enabled `ReactionTypeEmoji` values (capped to 25)
    - Guest Mode attempts `get_chat` and gracefully falls back to `DEFAULT_REACTIONS`
      when Telegram denies `get_chat` for non-member chats.
    """
    if chat_type == "private":
        return list(DEFAULT_REACTIONS)

    if bot_instance is None or chat_id is None:
        return list(DEFAULT_REACTIONS) if is_guest else []

    cache_key = (_bot_cache_id(bot_instance), str(chat_id))
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CHAT_REACTIONS_CACHE.get(cache_key)
        if cached and cached[0] > now:
            return list(cached[1])

    result: list[str]
    ttl = _CHAT_REACTIONS_TTL
    try:
        chat_info = bot_instance.get_chat(chat_id)
        avail = getattr(chat_info, "available_reactions", None)
        if avail is None:
            result = list(DEFAULT_REACTIONS)
        elif len(avail) == 0:
            result = []
        else:
            extracted: list[str] = []
            for item in avail:
                rtype = getattr(item, "type", None)
                emo = getattr(item, "emoji", None)
                if emo and (rtype is None or rtype == "emoji"):
                    norm = normalize_reaction_emoji(emo)
                    if norm:
                        extracted.append(norm)
            result = _cap_reaction_choices(extracted) if extracted else []
    except Exception:
        log.debug("get_chat available_reactions failed for chat %s (guest=%s)", chat_id, is_guest, exc_info=True)
        result = list(DEFAULT_REACTIONS)
        ttl = _CHAT_REACTIONS_FALLBACK_TTL

    with _CACHE_LOCK:
        if len(_CHAT_REACTIONS_CACHE) >= _CHAT_REACTIONS_MAX_ENTRIES:
            _CHAT_REACTIONS_CACHE.clear()
        _CHAT_REACTIONS_CACHE[cache_key] = (now + ttl, list(result))
    return result


def set_message_reaction_safe(bot_instance, chat_id, message_id, emoji: str) -> bool:
    """Apply a single emoji reaction to `(chat_id, message_id)`.

    Never raises and never produces user-facing or admin errors. Returns True
    only when Telegram confirms the reaction was set.
    """
    if bot_instance is None or chat_id is None or message_id is None:
        return False
    norm = normalize_reaction_emoji(emoji)
    if not norm:
        return False
    fn = getattr(bot_instance, "set_message_reaction", None)
    if not callable(fn):
        return False
    try:
        fn(chat_id, message_id, [types.ReactionTypeEmoji(norm)])
        return True
    except Exception as exc:
        if "reaction_invalid" in str(exc).lower():
            clear_reaction_cache(chat_id)
        log.debug(
            "set_message_reaction skipped for chat=%s msg=%s emoji=%r: %s",
            chat_id, message_id, norm, exc,
        )
        return False


def maybe_react_to_message(
    bot_instance,
    message,
    user_text: str,
    *,
    replied_text: str = "",
    allow_none: bool = True,
    is_guest: bool = False,
) -> str | None:
    """Evaluate `(replied_text, user_text)` with Gemini Decision 2 and apply the
    best allowed Telegram reaction emoji to `message`.

    Completely non-fatal: returns the applied emoji string on success, or None
    on any skip/failure without raising or emitting any error message.
    """
    try:
        if not decision_svc.is_active():
            return None
        clean = (user_text or "").strip()
        if not clean:
            return None
        chat = getattr(message, "chat", None)
        chat_id = getattr(chat, "id", None)
        chat_type = getattr(chat, "type", "") or ""
        msg_id = getattr(message, "message_id", None)
        if chat_id is None or msg_id is None:
            return None

        allowed = get_chat_available_reactions(
            bot_instance, chat_id, chat_type=chat_type, is_guest=is_guest,
        )
        if not allowed:
            return None

        emoji, _conf = decision_svc.choose_reaction(
            clean,
            allowed,
            replied_text=replied_text,
            allow_none=allow_none,
            descriptions=REACTION_DESCRIPTIONS,
        )
        if not emoji:
            return None

        if set_message_reaction_safe(bot_instance, chat_id, msg_id, emoji):
            return emoji
        return None
    except Exception:
        log.debug("maybe_react_to_message failed silently", exc_info=True)
        return None


def mark_non_chat_message(sent_msg, kind: str = "ui") -> None:
    """Mark one or more bot-sent non-chat messages in `bot_media_messages` so
    plain replies to them (without `L`/`ال`) do not trigger an AI text reply.

    Accepts a Telegram Message, a list/tuple of Messages, or `(chat_id, msg_id)`
    tuples. Silently ignores `None`, mocks, or DB errors.
    """
    if sent_msg is None:
        return
    items = sent_msg if isinstance(sent_msg, (list, tuple)) else (sent_msg,)
    for item in items:
        if item is None:
            continue
        try:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                cid, mid = item[0], item[1]
            else:
                chat = getattr(item, "chat", None)
                cid = getattr(chat, "id", None)
                mid = getattr(item, "message_id", None)
            if cid is not None and mid is not None:
                repo.mark_bot_media_message(str(cid), int(mid), kind=kind)
        except Exception:
            pass

"""Unified real-time Arena Hub: rooms, quick-match, bots, timers, reconnects,
spectators, emotes, and WebSocket fan-out.

All state mutation runs on a single asyncio event loop. Slow AI searches
(`engine.BOT_THREADED`) run in a worker thread on an immutable snapshot and
their result is only applied if `engine.version` has not changed.
"""
from __future__ import annotations

import asyncio
import logging
import random
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set, Tuple

from games import CATALOG, SPECS
from games.base import GameEngine, IllegalAction
from games.store import ArenaStore, arena_store

log = logging.getLogger("L-bot")

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
BOT_NAMES = ["ربات ال", "ربات لایت", "ربات نیر", "ربات میسا"]
BOT_LEVEL_NAMES = {1: "آسان", 2: "متوسط", 3: "استاد"}
ALLOWED_EMOTES = {"gg", "nice", "think", "wow", "laugh", "oops", "clap", "fire"}

DISCONNECT_GRACE_S = 45.0
WAITING_TTL_S = 900.0
FINISHED_TTL_S = 300.0
BOT_DELAY_RANGE = (0.38, 0.72)
EMOTE_COOLDOWN_S = 1.8
CHAT_COOLDOWN_S = 0.7
CHAT_MAX_LEN = 200
CHAT_HISTORY_LIMIT = 50
MAX_SPECTATORS_PER_ROOM = 50
WS_SEND_TIMEOUT_S = 2.0
WS_RATE_WINDOW_S = 2.0
WS_RATE_MAX_MSGS = 45

SendFn = Callable[[Dict[str, Any]], Awaitable[None]]
CloseFn = Callable[[int], Awaitable[None]]


def _safe_int(val: Any, default: int) -> int:
    if val is None:
        return default
    if isinstance(val, bool) or isinstance(val, float):
        raise ValueError("مقدار عددی نامعتبر")
    try:
        return int(val)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("مقدار عددی نامعتبر")


@dataclass
class Client:
    user_id: int
    name: str
    scope: str
    send: SendFn
    close: Optional[CloseFn] = None
    conn_id: str = field(default_factory=lambda: secrets.token_hex(6))
    room_id: Optional[str] = None
    last_emote_at: float = 0.0
    last_chat_at: float = 0.0


@dataclass
class Seat:
    seat: int
    name: str
    user_id: Optional[int] = None
    bot: bool = False
    level: int = 2
    connected: bool = True
    left: bool = False
    disconnected_at: Optional[float] = None
    rating: int = 1200


@dataclass
class QueueEntry:
    user_id: int
    name: str
    scope: str
    game: str
    seats: int
    options: Dict[str, Any]
    queue_key: str
    joined_at: float


@dataclass
class Room:
    id: str
    code: str
    game: str
    seats_count: int
    options: Dict[str, Any]
    scope: str
    host_id: int
    public: bool = True
    bot_level: int = 2
    status: str = "waiting"  # waiting | playing | finished
    seats: List[Optional[Seat]] = field(default_factory=list)
    spectators: Set[int] = field(default_factory=set)
    engine: Optional[GameEngine] = None
    created_at: float = field(default_factory=time.monotonic)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    updated_at: float = field(default_factory=time.monotonic)
    turn_deadline: Optional[float] = None
    turn_version: int = -1
    rematch_votes: Set[int] = field(default_factory=set)
    rating_deltas: Dict[int, Dict[str, int]] = field(default_factory=dict)
    chat: List[Dict[str, Any]] = field(default_factory=list)
    chat_seq: int = 0
    bot_task: Optional[asyncio.Task] = None
    bot_version: int = -1
    vs_bot: bool = False
    invite_msg_id: Optional[int] = None
    invite_sent: bool = False
    initial_rated: bool = False
    initial_seats: List[Dict[str, Any]] = field(default_factory=list)
    abandoned_uids: Set[int] = field(default_factory=set)

    def seat_of(self, user_id: int) -> Optional[int]:
        for s in self.seats:
            if s is not None and not s.bot and s.user_id == user_id:
                return s.seat
        return None

    def human_ids(self) -> List[int]:
        return [s.user_id for s in self.seats if s is not None and not s.bot and s.user_id is not None]

    def has_bot(self) -> bool:
        return any(s is not None and s.bot for s in self.seats)

    def all_subscribers(self) -> Set[int]:
        ids = set(self.human_ids())
        ids.update(self.spectators)
        return ids

    def is_full(self) -> bool:
        return all(s is not None for s in self.seats)


class ArenaHub:
    """Central real-time game hub."""

    def __init__(self, store: Optional[ArenaStore] = None, rng: Optional[random.Random] = None):
        self.store = store or arena_store
        self.rng = rng or random.Random()
        self.clients: Dict[int, Client] = {}
        self.rooms: Dict[str, Room] = {}
        self.by_code: Dict[str, str] = {}
        self.user_room: Dict[int, str] = {}
        self.queues: Dict[str, List[QueueEntry]] = {}
        self.user_queue: Dict[int, str] = {}
        self._ticker: Optional[asyncio.Task] = None
        self._wake = asyncio.Event()
        self._running = False
        #: Set to 0.0 in tests for instant bot moves.
        self.bot_delay_scale = 1.0
        # Per-user cooldowns & WS rate windows (independent of Client instance)
        self._user_last_emote: Dict[int, float] = {}
        self._user_last_chat: Dict[int, float] = {}
        self._user_msg_times: Dict[int, List[float]] = {}

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def start(self) -> None:
        if self._running:
            return
        self._running = True
        try:
            loop = asyncio.get_running_loop()
            self._ticker = loop.create_task(self._tick_loop(), name="arena-hub-ticker")
        except RuntimeError:
            self._running = False

    async def stop(self) -> None:
        self._running = False
        self._wake.set()
        if self._ticker:
            self._ticker.cancel()
            try:
                await self._ticker
            except asyncio.CancelledError:
                pass
            self._ticker = None
        for room in list(self.rooms.values()):
            self._cancel_bot(room)

    def _ensure_ticker(self) -> None:
        if not self._running:
            self.start()
        self._wake.set()

    # ------------------------------------------------------------------
    # Connection management
    # ------------------------------------------------------------------
    async def connect(self, client: Client) -> None:
        self._ensure_ticker()
        old = self.clients.get(client.user_id)
        # Register new client BEFORE awaiting anything so old.disconnect() sees the new conn_id
        self.clients[client.user_id] = client
        if old is not None and old.conn_id != client.conn_id:
            await self._safe_send(old, {"type": "replaced"})
            if old.close is not None:
                try:
                    await old.close(4409)
                except Exception:
                    pass
        self.store.touch_player(client.user_id, client.name, client.scope)

        # Re-attach to active room if any
        rid = self.user_room.get(client.user_id)
        room = self.rooms.get(rid) if rid else None
        if room is not None:
            client.room_id = room.id
            seat_idx = room.seat_of(client.user_id)
            if seat_idx is not None:
                seat = room.seats[seat_idx]
                if seat is not None:
                    seat.connected = True
                    seat.disconnected_at = None
            await self._broadcast_room(room)
        else:
            self.user_room.pop(client.user_id, None)

        await self._safe_send(client, {
            "type": "welcome",
            "online": len(self.clients),
            "active_room_id": room.id if room else None,
            "queue": self._queue_state_for(client.user_id),
        })

    async def disconnect(self, client: Client) -> None:
        # Ignore stale disconnect from an already-replaced connection
        cur = self.clients.get(client.user_id)
        if cur is None or cur.conn_id != client.conn_id:
            return
        self.clients.pop(client.user_id, None)
        await self.cancel_queue(client.user_id, notify=False)

        rid = self.user_room.get(client.user_id)
        room = self.rooms.get(rid) if rid else None
        if not room:
            return
        if client.user_id in room.spectators:
            room.spectators.discard(client.user_id)
            self.user_room.pop(client.user_id, None)
            await self._broadcast_room(room)
            return

        seat_idx = room.seat_of(client.user_id)
        if seat_idx is None:
            return
        seat = room.seats[seat_idx]
        if seat is None:
            return

        if room.status == "waiting":
            # Keep waiting room alive briefly unless empty
            seat.connected = False
            seat.disconnected_at = time.monotonic()
            await self._broadcast_room(room)
        elif room.status == "playing":
            seat.connected = False
            seat.disconnected_at = time.monotonic()
            await self._broadcast_room(room)
            self._wake.set()
        elif room.status == "finished":
            seat.connected = False
            await self._broadcast_room(room)

    # ------------------------------------------------------------------
    # Message dispatcher (WebSocket commands)
    # ------------------------------------------------------------------
    def _allow_ws_msg(self, user_id: int) -> bool:
        now = time.monotonic()
        buf = self._user_msg_times.setdefault(user_id, [])
        cutoff = now - WS_RATE_WINDOW_S
        while buf and buf[0] < cutoff:
            buf.pop(0)
        if len(buf) >= WS_RATE_MAX_MSGS:
            return False
        buf.append(now)
        return True

    async def handle(self, client: Client, msg: Dict[str, Any]) -> None:
        # Ignore any frames from a replaced / disconnected socket
        if self.clients.get(client.user_id) is not client:
            return
        self._ensure_ticker()
        if not isinstance(msg, dict):
            return
        t = str(msg.get("type") or "")
        if t != "ping" and not self._allow_ws_msg(client.user_id):
            await self._send_error(client, "تعداد درخواست‌ها بیش از حد مجاز است، کمی صبر کنید")
            return
        try:
            if t == "ping":
                await self._safe_send(client, {"type": "pong", "t": msg.get("t"), "online": len(self.clients)})
            elif t == "rooms_list":
                game_filter = msg.get("game")
                await self._safe_send(
                    client,
                    {"type": "rooms", "game": game_filter or None, "rooms": self.list_open_rooms(game_filter)},
                )
            elif t == "create":
                await self.create_room(
                    client,
                    game=str(msg.get("game") or ""),
                    options=msg.get("options") if isinstance(msg.get("options"), dict) else {},
                    vs_bot=bool(msg.get("vs_bot")),
                    bot_level=_safe_int(msg.get("bot_level"), 2),
                    public=bool(msg.get("public", True)),
                    side=str(msg.get("side") or "auto"),
                    announce_group=msg.get("announce_group") if "announce_group" in msg else None,
                )
            elif t == "send_group_invite":
                await self.send_group_invite(client)
            elif t == "join":
                await self.join_room(
                    client,
                    code_or_id=str(msg.get("room") or msg.get("code") or "").strip(),
                    spectate=bool(msg.get("spectate", False)),
                )
            elif t == "leave":
                await self.leave_room(client.user_id)
            elif t == "swap_seat":
                await self.swap_seat(client.user_id, _safe_int(msg.get("seat"), -1))
            elif t == "start_with_bots":
                await self.start_with_bots(client.user_id, _safe_int(msg.get("bot_level"), 2))
            elif t == "queue_join":
                await self.join_queue(
                    client,
                    game=str(msg.get("game") or ""),
                    options=msg.get("options") if isinstance(msg.get("options"), dict) else {},
                )
            elif t == "queue_cancel":
                await self.cancel_queue(client.user_id, notify=True)
            elif t == "act":
                action = msg.get("action")
                if not isinstance(action, dict):
                    raise IllegalAction("عملیات نامعتبر")
                await self.apply_action(client.user_id, action)
            elif t == "forfeit":
                await self.forfeit_room(client.user_id)
            elif t == "rematch":
                await self.vote_rematch(client.user_id)
            elif t == "emote":
                await self.send_emote(client, str(msg.get("emote") or ""))
            elif t == "chat":
                await self.send_chat(client, str(msg.get("text") or ""))
            elif t == "sync":
                rid = self.user_room.get(client.user_id)
                if rid and rid in self.rooms:
                    await self._send_room_to(self.rooms[rid], client)
                else:
                    await self._safe_send(client, {"type": "room_left"})
            else:
                await self._send_error(client, "دستور ناشناخته")
        except IllegalAction as exc:
            await self._send_error(client, str(exc))
        except ValueError as exc:
            await self._send_error(client, str(exc) or "تنظیمات نامعتبر")
        except Exception:
            log.error("ArenaHub handle error for user %s msg=%s", client.user_id, t, exc_info=True)
            await self._send_error(client, "خطای داخلی سرور")

    # ------------------------------------------------------------------
    # Room operations
    # ------------------------------------------------------------------
    def _gen_code(self) -> str:
        for _ in range(32):
            code = "".join(self.rng.choice(CODE_ALPHABET) for _ in range(6))
            if code not in self.by_code:
                return code
        return secrets.token_hex(3).upper()

    def _player_rating(self, user_id: int, game: str) -> int:
        return self.store.get_player_rating(user_id, game)

    async def create_room(
        self,
        client: Client,
        *,
        game: str,
        options: Dict[str, Any],
        vs_bot: bool = False,
        bot_level: int = 2,
        public: bool = True,
        side: str = "auto",
        announce_group: Optional[bool] = None,
    ) -> Room:
        spec = SPECS.get(game)
        if not spec:
            raise ValueError("بازی انتخاب‌شده معتبر نیست")
        seats_count, norm_opts = spec.normalize(options)
        bot_level = max(1, min(3, int(bot_level)))

        await self.cancel_queue(client.user_id, notify=False)
        await self._detach_from_previous(client.user_id)

        rid = secrets.token_urlsafe(6)
        code = self._gen_code()
        room = Room(
            id=rid,
            code=code,
            game=game,
            seats_count=seats_count,
            options=dict(norm_opts),
            scope=client.scope,
            host_id=client.user_id,
            public=public and not vs_bot,
            bot_level=bot_level,
            seats=[None] * seats_count,
            vs_bot=vs_bot,
        )

        # Place creator
        creator_seat = 0
        if vs_bot and seats_count == 2:
            if side == "black" or side == "1":
                creator_seat = 1
            elif side == "random":
                creator_seat = self.rng.randrange(2)

        room.seats[creator_seat] = Seat(
            seat=creator_seat,
            user_id=client.user_id,
            name=client.name,
            bot=False,
            connected=True,
            rating=self._player_rating(client.user_id, game),
        )

        if vs_bot:
            self._fill_empty_with_bots(room, bot_level)

        self.rooms[rid] = room
        self.by_code[code] = rid
        self.user_room[client.user_id] = rid
        client.room_id = rid

        if room.is_full():
            await self._start_room(room)
        else:
            should_announce = room.public if announce_group is None else bool(announce_group)
            if should_announce and not room.vs_bot:
                try:
                    from services.arena_announce import announce_group_room_invite
                    if announce_group_room_invite(room, force_private=bool(announce_group is True)):
                        room.invite_sent = True
                except Exception:
                    pass
            await self._broadcast_room(room)
        return room

    async def send_group_invite(self, client: Client) -> None:
        """Explicitly post the waiting room's join card into the linked Telegram group."""
        rid = self.user_room.get(client.user_id)
        room = self.rooms.get(rid) if rid else None
        if not room or room.status != "waiting":
            raise IllegalAction("ارسال دعوت فقط در اتاق انتظار ممکن است")
        if room.host_id != client.user_id:
            raise IllegalAction("فقط سازنده اتاق می‌تواند دعوت‌نامه را به گروه بفرستد")
        if room.invite_sent or room.invite_msg_id:
            await self._safe_send(client, {"type": "info", "message": "دعوت‌نامه این اتاق قبلاً به گروه ارسال شده است"})
            return
        from services.arena_announce import announce_group_room_invite, parse_group_chat_id
        if parse_group_chat_id(room.scope) is None:
            raise IllegalAction("این اتاق از داخل گروه باز نشده است")
        dispatched = announce_group_room_invite(room, force_private=True)
        if not dispatched:
            raise IllegalAction("ارسال دعوت‌نامه ممکن نشد (کمی صبر کنید و دوباره بزنید)")
        room.invite_sent = True
        await self._broadcast_room(room)
        await self._safe_send(client, {"type": "info", "message": "دعوت‌نامه بازی به گروه ارسال شد!"})

    async def join_room(self, client: Client, code_or_id: str, spectate: bool = False) -> Room:
        if not code_or_id:
            raise IllegalAction("کد اتاق را وارد کنید")
        rid = self.by_code.get(code_or_id.upper()) or (code_or_id if code_or_id in self.rooms else None)
        room = self.rooms.get(rid) if rid else None
        if not room:
            raise IllegalAction("اتاقی با این کد پیدا نشد")

        # Already seated here? Just re-sync.
        existing_seat = room.seat_of(client.user_id)
        if existing_seat is not None:
            seat = room.seats[existing_seat]
            if seat:
                seat.connected = True
                seat.left = False
                seat.disconnected_at = None
            client.room_id = room.id
            self.user_room[client.user_id] = room.id
            await self._broadcast_room(room)
            return room

        await self.cancel_queue(client.user_id, notify=False)
        await self._detach_from_previous(client.user_id)

        # Re-validate target room still exists after awaits (prevents ghost-room join race)
        if room.id not in self.rooms or self.rooms[room.id] is not room:
            raise IllegalAction("این اتاق دیگر وجود ندارد")

        if not spectate and room.status == "waiting":
            open_idx = next((i for i, s in enumerate(room.seats) if s is None), None)
            if open_idx is not None:
                room.seats[open_idx] = Seat(
                    seat=open_idx,
                    user_id=client.user_id,
                    name=client.name,
                    bot=False,
                    connected=True,
                    rating=self._player_rating(client.user_id, room.game),
                )
                room.updated_at = time.monotonic()
                self.user_room[client.user_id] = room.id
                client.room_id = room.id
                if room.is_full():
                    await self._start_room(room)
                else:
                    await self._broadcast_room(room)
                    try:
                        from services.arena_announce import update_group_room_invite
                        update_group_room_invite(room)
                    except Exception:
                        pass
                return room

        # Room is full or already playing → join as spectator (capped)
        if len(room.spectators) >= MAX_SPECTATORS_PER_ROOM:
            raise IllegalAction("ظرفیت تماشاگران این اتاق تکمیل است")
        room.spectators.add(client.user_id)
        self.user_room[client.user_id] = room.id
        client.room_id = room.id
        await self._broadcast_room(room)
        return room

    async def swap_seat(self, user_id: int, target_seat: int) -> None:
        rid = self.user_room.get(user_id)
        room = self.rooms.get(rid) if rid else None
        if not room or room.status != "waiting":
            raise IllegalAction("تغییر صندلی فقط قبل از شروع ممکن است")
        cur = room.seat_of(user_id)
        if cur is None:
            raise IllegalAction("شما بازیکن این اتاق نیستید")
        if not 0 <= target_seat < room.seats_count:
            raise IllegalAction("صندلی نامعتبر")
        if target_seat == cur:
            return
        if room.seats[target_seat] is not None:
            raise IllegalAction("این صندلی پر است")
        seat_obj = room.seats[cur]
        assert seat_obj is not None
        seat_obj.seat = target_seat
        room.seats[target_seat] = seat_obj
        room.seats[cur] = None
        room.updated_at = time.monotonic()
        await self._broadcast_room(room)

    async def start_with_bots(self, user_id: int, bot_level: int = 2) -> None:
        rid = self.user_room.get(user_id)
        room = self.rooms.get(rid) if rid else None
        if not room or room.status != "waiting":
            raise IllegalAction("اتاق آماده شروع نیست")
        if room.host_id != user_id:
            raise IllegalAction("فقط سازنده اتاق می‌تواند بازی را با ربات شروع کند")
        bot_level = max(1, min(3, int(bot_level)))
        room.bot_level = bot_level
        self._fill_empty_with_bots(room, bot_level)
        await self._start_room(room)

    async def leave_room(self, user_id: int) -> None:
        rid = self.user_room.get(user_id)
        room = self.rooms.get(rid) if rid else None
        client = self.clients.get(user_id)
        if not room:
            if client:
                client.room_id = None
                await self._safe_send(client, {"type": "room_left"})
            return

        if user_id in room.spectators:
            room.spectators.discard(user_id)
            self.user_room.pop(user_id, None)
            if client:
                client.room_id = None
                await self._safe_send(client, {"type": "room_left"})
            await self._broadcast_room(room)
            return

        seat_idx = room.seat_of(user_id)
        if seat_idx is None:
            self.user_room.pop(user_id, None)
            if client:
                client.room_id = None
                await self._safe_send(client, {"type": "room_left"})
            return

        if room.status == "waiting":
            room.seats[seat_idx] = None
            self.user_room.pop(user_id, None)
            if client:
                client.room_id = None
                await self._safe_send(client, {"type": "room_left"})
            remaining = room.human_ids()
            if not remaining:
                await self._destroy_room_and_notify(room)
            else:
                if room.host_id == user_id:
                    room.host_id = remaining[0]
                await self._broadcast_room(room)
                try:
                    from services.arena_announce import update_group_room_invite
                    update_group_room_invite(room)
                except Exception:
                    pass
            return

        if room.status == "playing" and room.engine and not room.engine.result:
            # In 3P/4P bot-replaceable games (Hokm), substitute a bot so remaining humans can finish,
            # while still recording abandonment for Elo penalty. In 2P games, leaving mid-game = resign.
            other_humans = [uid for uid in room.human_ids() if uid != user_id]
            if room.engine.BOT_REPLACEABLE and room.seats_count >= 3 and other_humans:
                room.abandoned_uids.add(user_id)
                room.seats[seat_idx] = Seat(
                    seat=seat_idx,
                    name=f"{BOT_NAMES[seat_idx % len(BOT_NAMES)]} (جایگزین)",
                    bot=True,
                    level=2,
                    connected=True,
                )
                self.user_room.pop(user_id, None)
                if client:
                    client.room_id = None
                    await self._safe_send(client, {"type": "room_left"})
                self._refresh_turn_deadline(room, time.monotonic())
                await self._broadcast_room(room)
                self._schedule_bot_if_needed(room)
                return
            # Otherwise leaving mid-game counts as resign
            room.engine.forfeit(seat_idx, time.monotonic(), reason="resign")
            await self._on_game_finished(room)

        # Finished room: mark seat left & detach cleanly so no ghost broadcasts reach this user
        seat_obj = room.seats[seat_idx]
        if seat_obj is not None:
            seat_obj.connected = False
            seat_obj.left = True
        self.user_room.pop(user_id, None)
        if client:
            client.room_id = None
            await self._safe_send(client, {"type": "room_left"})
        # If no humans left attached, clean up
        if not any(self.user_room.get(uid) == room.id for uid in room.human_ids()):
            await self._destroy_room_and_notify(room)
        else:
            room.rematch_votes.discard(user_id)
            await self._broadcast_room(room)

    async def forfeit_room(self, user_id: int) -> None:
        rid = self.user_room.get(user_id)
        room = self.rooms.get(rid) if rid else None
        if not room or room.status != "playing" or not room.engine:
            raise IllegalAction("بازی فعالی در جریان نیست")
        seat_idx = room.seat_of(user_id)
        if seat_idx is None:
            raise IllegalAction("تماشاگر نمی‌تواند انصراف دهد")
        room.engine.forfeit(seat_idx, time.monotonic(), reason="resign")
        await self._on_game_finished(room)
        await self._broadcast_room(room)

    async def vote_rematch(self, user_id: int) -> None:
        rid = self.user_room.get(user_id)
        room = self.rooms.get(rid) if rid else None
        if not room or room.status != "finished":
            raise IllegalAction("بازی هنوز تمام نشده")
        if room.seat_of(user_id) is None:
            raise IllegalAction("تماشاگر نمی‌تواند درخواست بازی مجدد بدهد")

        attached_humans = [uid for uid in room.human_ids() if self.user_room.get(uid) == room.id]
        if len(attached_humans) < len(room.human_ids()):
            raise IllegalAction("حریف اتاق را ترک کرده است")

        room.rematch_votes.add(user_id)
        if all(uid in room.rematch_votes for uid in attached_humans):
            # Swap seats in 2-player games for fairness (e.g., white/black in chess)
            if room.seats_count == 2:
                s0, s1 = room.seats[0], room.seats[1]
                if s0 and s1:
                    s0.seat, s1.seat = 1, 0
                    room.seats = [s1, s0]
            await self._start_room(room)
        else:
            await self._broadcast_room(room)

    async def send_emote(self, client: Client, emote: str) -> None:
        if emote not in ALLOWED_EMOTES:
            return
        now = time.monotonic()
        if now - self._user_last_emote.get(client.user_id, 0.0) < EMOTE_COOLDOWN_S:
            return
        rid = self.user_room.get(client.user_id)
        room = self.rooms.get(rid) if rid else None
        if not room:
            return
        seat = room.seat_of(client.user_id)
        if seat is None:
            return
        self._user_last_emote[client.user_id] = now
        client.last_emote_at = now
        payload = {
            "type": "emote",
            "room_id": room.id,
            "seat": seat,
            "name": client.name,
            "emote": emote,
        }
        await self._fanout(room, lambda _uid: payload)

    async def send_chat(self, client: Client, raw_text: str) -> None:
        # Cap input length BEFORE char-by-char sanitization to prevent event-loop DoS
        bounded = (raw_text or "")[:2000]
        cleaned = "".join(ch for ch in bounded if ch >= " " or ch == "\n").strip()
        cleaned = " ".join(cleaned.split())[:CHAT_MAX_LEN]
        if not cleaned:
            return
        now = time.monotonic()
        if now - self._user_last_chat.get(client.user_id, 0.0) < CHAT_COOLDOWN_S:
            return
        rid = self.user_room.get(client.user_id)
        room = self.rooms.get(rid) if rid else None
        if not room:
            return
        self._user_last_chat[client.user_id] = now
        client.last_chat_at = now
        room.chat_seq += 1
        entry = {
            "id": room.chat_seq,
            "room_id": room.id,
            "user_id": client.user_id,
            "seat": room.seat_of(client.user_id),
            "name": client.name,
            "text": cleaned,
            "ts": int(time.time()),
        }
        room.chat.append(entry)
        if len(room.chat) > CHAT_HISTORY_LIMIT:
            del room.chat[:-CHAT_HISTORY_LIMIT]
        payload = {"type": "chat", "message": entry}
        await self._fanout(room, lambda _uid: payload)

    # ------------------------------------------------------------------
    # Matchmaking (Quick Play)
    # ------------------------------------------------------------------
    async def join_queue(self, client: Client, game: str, options: Dict[str, Any]) -> None:
        spec = SPECS.get(game)
        if not spec:
            raise ValueError("بازی نامعتبر")
        seats_count, norm_opts = spec.normalize(options)
        qkey = spec.queue_key(seats_count, norm_opts)

        await self.cancel_queue(client.user_id, notify=False)
        await self._detach_from_previous(client.user_id)

        entry = QueueEntry(
            user_id=client.user_id,
            name=client.name,
            scope=client.scope,
            game=game,
            seats=seats_count,
            options=norm_opts,
            queue_key=qkey,
            joined_at=time.monotonic(),
        )
        q = self.queues.setdefault(qkey, [])
        if any(e.user_id == client.user_id for e in q):
            await self._notify_queue(qkey)
            return
        q.append(entry)
        self.user_queue[client.user_id] = qkey

        if len(q) >= seats_count:
            matched = q[:seats_count]
            del q[:seats_count]
            if not q:
                self.queues.pop(qkey, None)
            for m in matched:
                self.user_queue.pop(m.user_id, None)
            await self._create_matched_room(matched)
        else:
            # Notify all waiters in this queue of updated count
            await self._notify_queue(qkey)

    async def cancel_queue(self, user_id: int, notify: bool = True) -> None:
        qkey = self.user_queue.pop(user_id, None)
        if not qkey:
            return
        q = self.queues.get(qkey)
        if q:
            q[:] = [e for e in q if e.user_id != user_id]
            if not q:
                self.queues.pop(qkey, None)
            else:
                await self._notify_queue(qkey)
        if notify:
            c = self.clients.get(user_id)
            if c:
                await self._safe_send(c, {"type": "queue", "status": "idle"})

    async def _notify_queue(self, qkey: str) -> None:
        q = self.queues.get(qkey) or []
        for e in q:
            c = self.clients.get(e.user_id)
            if c:
                await self._safe_send(c, {
                    "type": "queue",
                    "status": "searching",
                    "game": e.game,
                    "options": e.options,
                    "have": len(q),
                    "need": e.seats,
                })

    def _queue_state_for(self, user_id: int) -> Optional[Dict[str, Any]]:
        qkey = self.user_queue.get(user_id)
        if not qkey:
            return None
        q = self.queues.get(qkey) or []
        e = next((x for x in q if x.user_id == user_id), None)
        if not e:
            return None
        return {"status": "searching", "game": e.game, "options": e.options, "have": len(q), "need": e.seats}

    async def _create_matched_room(self, entries: List[QueueEntry]) -> Room:
        self.rng.shuffle(entries)
        first = entries[0]
        rid = secrets.token_urlsafe(6)
        code = self._gen_code()
        # Only preserve a group scope when ALL matched players belong to that same group;
        # otherwise use global so strangers never leak into a private group's board/cards.
        scopes = {e.scope for e in entries}
        eff_scope = first.scope if len(scopes) == 1 else "global"
        room = Room(
            id=rid,
            code=code,
            game=first.game,
            seats_count=first.seats,
            options=dict(first.options),
            scope=eff_scope,
            host_id=first.user_id,
            public=False,
            seats=[],
        )
        for idx, e in enumerate(entries):
            room.seats.append(
                Seat(
                    seat=idx,
                    user_id=e.user_id,
                    name=e.name,
                    bot=False,
                    connected=e.user_id in self.clients,
                    rating=self._player_rating(e.user_id, first.game),
                )
            )
            self.user_room[e.user_id] = rid
            c = self.clients.get(e.user_id)
            if c:
                c.room_id = rid
        self.rooms[rid] = room
        self.by_code[code] = rid
        await self._start_room(room)
        return room

    # ------------------------------------------------------------------
    # Game execution
    # ------------------------------------------------------------------
    def _fill_empty_with_bots(self, room: Room, level: int) -> None:
        lvl_lbl = BOT_LEVEL_NAMES.get(level, "متوسط")
        bot_num = 0
        for i in range(room.seats_count):
            if room.seats[i] is None:
                room.seats[i] = Seat(
                    seat=i,
                    name=f"{BOT_NAMES[bot_num % len(BOT_NAMES)]} ({lvl_lbl})",
                    bot=True,
                    level=level,
                    connected=True,
                    rating=900 + level * 300,
                )
                bot_num += 1
        room.vs_bot = True

    async def _start_room(self, room: Room) -> None:
        self._cancel_bot(room)
        spec = SPECS[room.game]
        opts = dict(room.options)
        has_bot = room.has_bot()
        if has_bot:
            opts["bot"] = True
            if room.game == "chess":
                opts["undo"] = True
        engine = spec.factory(room.seats_count, opts)
        # Keep turn timers active whenever 2+ humans play (even with fill-bots),
        # and only disable per-turn pressure for solo human-vs-bot rooms.
        engine.timed = len(room.human_ids()) > 1
        now = time.monotonic()
        engine.start(now)
        room.engine = engine
        room.status = "playing"
        room.started_at = now
        room.finished_at = None
        room.updated_at = now
        room.rematch_votes.clear()
        room.rating_deltas.clear()
        room.abandoned_uids.clear()
        for s in room.seats:
            if s is not None:
                s.left = False
        room.initial_seats = [
            {
                "seat": s.seat,
                "user_id": s.user_id,
                "name": s.name,
                "bot": s.bot,
            }
            for s in room.seats
            if s is not None
        ]
        all_real_humans = all(
            (s is not None and not s.bot and s.user_id is not None and s.user_id > 0)
            for s in room.seats
        )
        room.initial_rated = bool(spec.rated and not has_bot and all_real_humans)
        self._refresh_turn_deadline(room, now)
        await self._broadcast_room(room)
        try:
            from services.arena_announce import update_group_room_invite
            update_group_room_invite(room)
        except Exception:
            pass
        self._schedule_bot_if_needed(room)
        self._wake.set()

    async def apply_action(self, user_id: int, action: Dict[str, Any]) -> None:
        rid = self.user_room.get(user_id)
        room = self.rooms.get(rid) if rid else None
        if not room or room.status != "playing" or not room.engine:
            raise IllegalAction("بازی فعالی در جریان نیست")
        seat = room.seat_of(user_id)
        if seat is None:
            raise IllegalAction("شما تماشاگر هستید")

        now = time.monotonic()
        room.engine.act(seat, action, now)
        room.updated_at = now

        # Instant bot reaction (e.g. answering a draw offer in chess)
        if not room.engine.result and hasattr(room.engine, "bot_react"):
            for s in room.seats:
                if s and s.bot:
                    reaction = room.engine.bot_react(s.seat)  # type: ignore[attr-defined]
                    if reaction is not None:
                        room.engine.act(s.seat, reaction, now)

        if room.engine.result:
            await self._on_game_finished(room)
        else:
            self._refresh_turn_deadline(room, now)
        await self._broadcast_room(room)
        if room.status == "playing":
            self._schedule_bot_if_needed(room)
            self._wake.set()

    def _refresh_turn_deadline(self, room: Room, now: float) -> None:
        eng = room.engine
        if not eng or eng.result or not eng.timed or eng.TURN_SECONDS is None:
            room.turn_deadline = None
            room.turn_version = -1
            return
        movers = eng.to_move()
        human_mover = any(
            room.seats[s] is not None and not room.seats[s].bot  # type: ignore[union-attr]
            for s in movers
        )
        if human_mover:
            if room.turn_version != eng.version:
                room.turn_deadline = now + eng.TURN_SECONDS
                room.turn_version = eng.version
        else:
            room.turn_deadline = None
            room.turn_version = eng.version

    async def _on_game_finished(self, room: Room) -> None:
        self._cancel_bot(room)
        room.status = "finished"
        now = time.monotonic()
        room.finished_at = now
        room.updated_at = now
        room.turn_deadline = None
        eng = room.engine
        if not eng or not eng.result:
            return
        res = eng.result
        spec = SPECS[room.game]
        duration = int(now - (room.started_at or now))
        seat_dicts = [
            {
                "seat": s.seat,
                "user_id": s.user_id,
                "name": s.name,
                "bot": s.bot,
            }
            for s in room.seats
            if s is not None
        ]
        # Preserve original seats & rated status so mid-game bot substitution in 3P/4P Hokm
        # cannot be abused to dodge Elo loss or invalidate opponents' rated win.
        record_seats = room.initial_seats if (room.initial_rated and room.initial_seats) else seat_dicts
        eff_rated = room.initial_rated if room.initial_seats else (spec.rated and not room.has_bot())
        had_initial_bot = any(s.get("bot") for s in record_seats)
        try:
            deltas = self.store.record_match(
                room_id=room.id,
                game=room.game,
                scope=room.scope,
                rated=eff_rated,
                seats=record_seats,
                winner_seats=res.winners,
                draw=res.draw,
                reason=res.reason,
                summary=res.summary,
                duration_s=duration,
                abandoned_uids=room.abandoned_uids,
            )
            room.rating_deltas = deltas
            # Refresh displayed ratings on seats
            for s in room.seats:
                if s and not s.bot and s.user_id in deltas:
                    s.rating = deltas[s.user_id]["after"]
            if res.reason != "aborted":
                try:
                    from services.arena_announce import announce_group_match_result

                    announce_group_match_result(
                        game=room.game,
                        summary=res.summary,
                        seats=record_seats,
                        winner_seats=res.winners,
                        draw=res.draw,
                        rating_deltas=deltas,
                        duration_s=duration,
                        scope=room.scope,
                        has_bot=had_initial_bot,
                    )
                except Exception:
                    log.debug("Group match announcement skipped for room %s", room.id, exc_info=True)
        except Exception:
            log.error("ArenaStore record_match failed for room %s", room.id, exc_info=True)

    # ------------------------------------------------------------------
    # Bots
    # ------------------------------------------------------------------
    def _cancel_bot(self, room: Room) -> None:
        task = room.bot_task
        room.bot_task = None
        room.bot_version = -1
        # Never cancel the currently running _run_bot() task itself (e.g. when a bot's
        # move finishes the game and calls _on_game_finished -> _cancel_bot before broadcast!)
        if task and not task.done():
            try:
                cur = asyncio.current_task()
            except RuntimeError:
                cur = None
            if task is not cur:
                task.cancel()

    def _schedule_bot_if_needed(self, room: Room) -> None:
        eng = room.engine
        if room.status != "playing" or not eng or eng.result:
            return
        movers = eng.to_move()
        bot_seat: Optional[Seat] = None
        for idx in movers:
            s = room.seats[idx]
            if s is not None and s.bot:
                bot_seat = s
                break
        if bot_seat is None:
            return
        if room.bot_task and not room.bot_task.done() and room.bot_version == eng.version:
            return
        self._cancel_bot(room)
        version = eng.version
        room.bot_version = version
        job = eng.bot_job(bot_seat.seat, bot_seat.level)
        threaded = eng.BOT_THREADED

        async def _run_bot():
            try:
                delay = self.rng.uniform(*BOT_DELAY_RANGE) * self.bot_delay_scale
                t0 = time.monotonic()
                if threaded:
                    action = await asyncio.to_thread(job)
                else:
                    action = job()
                elapsed = time.monotonic() - t0
                if delay > elapsed:
                    await asyncio.sleep(delay - elapsed)
                # Re-validate state before applying
                if (
                    room.id not in self.rooms
                    or room.status != "playing"
                    or room.engine is not eng
                    or eng.result is not None
                    or eng.version != version
                ):
                    return
                now = time.monotonic()
                eng.act(bot_seat.seat, action, now)
                room.updated_at = now
                if eng.result:
                    await self._on_game_finished(room)
                else:
                    self._refresh_turn_deadline(room, now)
                await self._broadcast_room(room)
                if room.status == "playing":
                    self._schedule_bot_if_needed(room)
                    self._wake.set()
            except asyncio.CancelledError:
                return
            except Exception:
                log.error("Bot move failed in room %s (%s)", room.id, room.game, exc_info=True)

        room.bot_task = asyncio.create_task(_run_bot(), name=f"arena-bot-{room.id}")

    # ------------------------------------------------------------------
    # Background ticker (timers, pauses, disconnects, GC)
    # ------------------------------------------------------------------
    async def _tick_loop(self) -> None:
        while self._running:
            try:
                self._wake.clear()
                wait = await self._step_all()
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=wait)
                except asyncio.TimeoutError:
                    pass
            except asyncio.CancelledError:
                return
            except Exception:
                log.error("ArenaHub ticker error", exc_info=True)
                await asyncio.sleep(1.0)

    async def _step_all(self) -> float:
        now = time.monotonic()
        next_at = now + 5.0

        for room in list(self.rooms.values()):
            if room.id not in self.rooms:
                continue
            changed = False

            # 1) Waiting room timeout / empty cleanup
            if room.status == "waiting":
                # Kick disconnected players in waiting room after grace
                for i, s in enumerate(room.seats):
                    if s and not s.bot and not s.connected and s.disconnected_at is not None:
                        rem = (s.disconnected_at + DISCONNECT_GRACE_S) - now
                        if rem <= 0:
                            if s.user_id is not None:
                                self.user_room.pop(s.user_id, None)
                            room.seats[i] = None
                            changed = True
                        else:
                            next_at = min(next_at, s.disconnected_at + DISCONNECT_GRACE_S)
                if not room.human_ids() or (now - room.created_at) > WAITING_TTL_S:
                    await self._destroy_room_and_notify(room)
                    continue
                if changed:
                    if room.host_id not in room.human_ids():
                        room.host_id = room.human_ids()[0]
                    await self._broadcast_room(room)
                    try:
                        from services.arena_announce import update_group_room_invite
                        update_group_room_invite(room)
                    except Exception:
                        pass
                continue

            # 2) Finished room GC
            if room.status == "finished":
                if room.finished_at and (now - room.finished_at) > FINISHED_TTL_S:
                    await self._destroy_room_and_notify(room)
                continue

            # 3) Playing room: engine time events (clocks, trick/round pauses)
            eng = room.engine
            if not eng:
                continue

            if eng.tick(now):
                changed = True
                room.updated_at = now

            # 4) Hub-managed turn timeout (Hokm / XO / Connect4)
            if not eng.result and room.turn_deadline is not None:
                if now >= room.turn_deadline:
                    movers = eng.to_move()
                    if movers:
                        try:
                            eng.on_turn_timeout(movers[0], now)
                            changed = True
                            room.updated_at = now
                        except Exception:
                            # Clear broken deadline so _tick_loop never busy-spins at 20 Hz
                            room.turn_deadline = None
                            log.error("on_turn_timeout failed room=%s", room.id, exc_info=True)
                    else:
                        room.turn_deadline = None
                else:
                    next_at = min(next_at, room.turn_deadline)

            # 5) Disconnect grace expiry during active play
            if not eng.result:
                for i, s in enumerate(room.seats):
                    if s and not s.bot and not s.connected and s.disconnected_at is not None:
                        exp = s.disconnected_at + DISCONNECT_GRACE_S
                        if now >= exp:
                            other_connected = any(
                                o and not o.bot and o.seat != i and o.connected
                                for o in room.seats
                            )
                            if eng.BOT_REPLACEABLE and room.seats_count >= 3 and other_connected:
                                if s.user_id is not None:
                                    room.abandoned_uids.add(s.user_id)
                                    self.user_room.pop(s.user_id, None)
                                room.seats[i] = Seat(
                                    seat=i,
                                    name=f"{BOT_NAMES[i % len(BOT_NAMES)]} (جایگزین)",
                                    bot=True,
                                    level=2,
                                    connected=True,
                                )
                                changed = True
                            else:
                                eng.forfeit(i, now, reason="abandon")
                                changed = True
                                break
                        else:
                            next_at = min(next_at, exp)

            if changed:
                if eng.result:
                    await self._on_game_finished(room)
                else:
                    self._refresh_turn_deadline(room, now)
                await self._broadcast_room(room)
                if room.status == "playing":
                    self._schedule_bot_if_needed(room)

            if room.id in self.rooms and room.status == "playing":
                wake = eng.next_wake()
                if wake is not None:
                    next_at = min(next_at, wake)
                if room.turn_deadline is not None:
                    next_at = min(next_at, room.turn_deadline)

        return max(0.05, min(5.0, next_at - time.monotonic()))

    # ------------------------------------------------------------------
    # Serialization & helpers
    # ------------------------------------------------------------------
    def _destroy_room(self, room: Room) -> List[Client]:
        was_waiting = room.status == "waiting"
        room.status = "closed"
        self._cancel_bot(room)
        self.rooms.pop(room.id, None)
        self.by_code.pop(room.code, None)
        evicted: List[Client] = []
        for uid in list(room.all_subscribers()):
            attached = self.user_room.get(uid) == room.id
            if attached:
                self.user_room.pop(uid, None)
            c = self.clients.get(uid)
            if c and (c.room_id == room.id or attached):
                c.room_id = None
                evicted.append(c)
        if was_waiting and room.invite_msg_id:
            try:
                from services.arena_announce import update_group_room_invite
                update_group_room_invite(room)
            except Exception:
                pass
        return evicted

    async def _destroy_room_and_notify(self, room: Room) -> None:
        evicted = self._destroy_room(room)
        if evicted:
            await asyncio.gather(
                *(self._safe_send(c, {"type": "room_left"}) for c in evicted),
                return_exceptions=True,
            )

    async def _detach_from_previous(self, user_id: int) -> None:
        rid = self.user_room.get(user_id)
        if not rid:
            return
        room = self.rooms.get(rid)
        if not room:
            self.user_room.pop(user_id, None)
            return
        if room.status == "playing" and room.seat_of(user_id) is not None:
            raise IllegalAction("ابتدا بازی فعلی خود را تمام یا ترک کنید")
        await self.leave_room(user_id)

    def room_snapshot(self, room: Room, user_id: Optional[int], now: Optional[float] = None) -> Dict[str, Any]:
        now = time.monotonic() if now is None else now
        you_seat = room.seat_of(user_id) if user_id is not None else None
        deadline_ms = None
        if room.status == "playing" and room.turn_deadline is not None:
            deadline_ms = max(0, int((room.turn_deadline - now) * 1000))
        eng = room.engine
        return {
            "id": room.id,
            "code": room.code,
            "game": room.game,
            "seats_count": room.seats_count,
            "options": room.options,
            "host_id": room.host_id,
            "public": room.public,
            "status": room.status,
            "vs_bot": room.vs_bot,
            "you_seat": you_seat,
            "spectator": user_id in room.spectators if user_id is not None else False,
            "spectators": len(room.spectators),
            "seats": [
                None
                if s is None
                else {
                    "seat": s.seat,
                    "user_id": s.user_id,
                    "name": s.name,
                    "bot": s.bot,
                    "level": s.level if s.bot else None,
                    "connected": s.connected and not s.left,
                    "left": s.left,
                    "rating": s.rating,
                }
                for s in room.seats
            ],
            "turn_ms": deadline_ms,
            "turn_total_ms": int(eng.TURN_SECONDS * 1000) if (eng and eng.TURN_SECONDS) else None,
            "version": eng.version if eng else 0,
            "state": eng.view(you_seat, now) if eng else None,
            "result": eng.result.to_dict() if (eng and eng.result) else None,
            "rematch_votes": list(room.rematch_votes),
            "rating_deltas": {str(k): v for k, v in room.rating_deltas.items()},
            "chat": list(room.chat),
            "invite_sent": bool(room.invite_sent or room.invite_msg_id),
        }

    def list_open_rooms(self, game: Optional[str] = None) -> List[Dict[str, Any]]:
        out = []
        for r in list(self.rooms.values()):
            if r.status != "waiting" or not r.public:
                continue
            if game and r.game != game:
                continue
            seated = [s for s in r.seats if s is not None]
            if not seated:
                continue
            host_seat = next((s for s in seated if s.user_id == r.host_id), seated[0])
            out.append(
                {
                    "id": r.id,
                    "code": r.code,
                    "game": r.game,
                    "options": r.options,
                    "have": len(seated),
                    "need": r.seats_count,
                    "host": host_seat.name,
                }
            )
        return out

    def live_stats(self) -> Dict[str, Any]:
        counts: Dict[str, int] = {k: 0 for k in SPECS}
        open_rooms = 0
        for r in list(self.rooms.values()):
            if r.status == "playing":
                counts[r.game] = counts.get(r.game, 0) + len(r.human_ids())
            elif r.status == "waiting" and r.public:
                open_rooms += 1
        return {
            "online": len(list(self.clients)),
            "open_rooms": open_rooms,
            "playing_by_game": counts,
            "catalog": CATALOG,
        }

    def _attached_subscribers(self, room: Room) -> List[int]:
        """Only subscribers still attached to this room (never ghost-broadcast to departed players)."""
        return [uid for uid in list(room.all_subscribers()) if self.user_room.get(uid) == room.id]

    async def _fanout(self, room: Room, payload_fn: Callable[[int], Dict[str, Any]]) -> None:
        tasks = []
        for uid in self._attached_subscribers(room):
            c = self.clients.get(uid)
            if c:
                tasks.append(self._safe_send(c, payload_fn(uid)))
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _broadcast_room(self, room: Room) -> None:
        now = time.monotonic()
        await self._fanout(room, lambda uid: {"type": "room", "room": self.room_snapshot(room, uid, now)})

    async def _send_room_to(self, room: Room, client: Client) -> None:
        await self._safe_send(client, {"type": "room", "room": self.room_snapshot(room, client.user_id)})

    async def _send_error(self, client: Client, message: str) -> None:
        await self._safe_send(client, {"type": "error", "message": message})

    @staticmethod
    async def _safe_send(client: Client, payload: Dict[str, Any]) -> None:
        try:
            await asyncio.wait_for(client.send(payload), timeout=WS_SEND_TIMEOUT_S)
        except Exception:
            pass


hub = ArenaHub()

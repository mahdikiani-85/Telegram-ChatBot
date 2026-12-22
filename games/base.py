"""Generic turn-based game engine contract used by the Hub.

Every game (chess, hokm, xo, connect4) implements `GameEngine`. Engines are
pure, synchronous and single-threaded: the Hub owns concurrency (all calls
happen on the asyncio loop, except `bot_action`, which may run in a worker
thread on a *snapshot-free* engine because the Hub re-validates `version`
before applying the returned action).

Time is always `time.monotonic()` seconds, passed in explicitly so engines
stay deterministic and testable.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional


class IllegalAction(Exception):
    """Raised by `GameEngine.act` for an invalid/out-of-turn action.

    `str(exc)` is a short Persian message safe to show the player.
    """


@dataclass
class GameResult:
    """Final outcome.

    winners: seats that won (a whole team for team games). Empty + draw=True
    means a draw. `reason` is a machine key (checkmate, timeout, resign, ...),
    `summary` a short Persian sentence for the UI.
    """

    winners: List[int]
    draw: bool = False
    reason: str = ""
    summary: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "winners": list(self.winners),
            "draw": self.draw,
            "reason": self.reason,
            "summary": self.summary,
            **({"extra": self.extra} if self.extra else {}),
        }


class GameEngine:
    """Base class. Subclasses must set `KEY` and implement the abstract API."""

    KEY = ""
    #: Per-action time limit (seconds) for timed rooms; None = untimed engine
    #: (chess manages its own clocks instead).
    TURN_SECONDS: Optional[float] = 30.0
    #: Whether a leaving human may be replaced by a bot mid-game.
    BOT_REPLACEABLE = False

    def __init__(self, seats: int, options: Dict[str, Any], rng: Optional[random.Random] = None):
        self.seats = seats
        self.options = dict(options)
        self.rng = rng or random.Random()
        self.result: Optional[GameResult] = None
        #: Bumped on every state change; the Hub uses it to discard stale
        #: bot computations and to tag snapshots for clients.
        self.version = 0
        #: When False the Hub applies no per-turn deadline (e.g. bot rooms).
        self.timed = True

    # ----- lifecycle -------------------------------------------------
    def start(self, now: float) -> None:
        raise NotImplementedError

    def to_move(self) -> List[int]:
        """Seats whose action is awaited right now (empty while paused/over)."""
        raise NotImplementedError

    def act(self, seat: int, action: Dict[str, Any], now: float) -> None:
        """Apply an action or raise IllegalAction. Must bump `version`."""
        raise NotImplementedError

    def view(self, seat: Optional[int], now: float) -> Dict[str, Any]:
        """JSON-able state as seen by `seat` (None = spectator)."""
        raise NotImplementedError

    def bot_action(self, seat: int, level: int) -> Dict[str, Any]:
        """Pick an action for `seat` at difficulty 1..3."""
        raise NotImplementedError

    #: When True the Hub runs `bot_job(...)()` in a worker thread.
    BOT_THREADED = False

    def bot_job(self, seat: int, level: int) -> Callable[[], Dict[str, Any]]:
        """Snapshot what the bot needs (on the loop thread) and return a pure
        callable computing the action. Slow engines override this so the
        search runs on an independent copy of the state."""
        return lambda: self.bot_action(seat, level)

    # ----- time ------------------------------------------------------
    def next_wake(self) -> Optional[float]:
        """Monotonic time at which `tick` must run (animations/pauses/clocks)."""
        return None

    def tick(self, now: float) -> bool:
        """Advance time-driven state. Return True if anything changed."""
        return False

    def on_turn_timeout(self, seat: int, now: float) -> None:
        """Called by the Hub when a timed seat misses its deadline.

        Default: auto-play a weak bot move for that seat.
        """
        self.act(seat, self.bot_action(seat, 1), now)

    def forfeit(self, seat: int, now: float, reason: str = "resign") -> None:
        """End the game with `seat` (and its team) losing."""
        raise NotImplementedError

    # ----- helpers ---------------------------------------------------
    def teams(self) -> List[List[int]]:
        """Seat groups that share a result. Default: everyone alone."""
        return [[s] for s in range(self.seats)]

    def team_of(self, seat: int) -> List[int]:
        for t in self.teams():
            if seat in t:
                return t
        return [seat]

    def bump(self) -> None:
        self.version += 1


@dataclass
class GameSpec:
    """Registry entry describing a game to the Hub/API/frontend."""

    key: str
    title: str
    factory: Callable[[int, Dict[str, Any]], GameEngine]
    #: allowed seat counts, e.g. [2] or [2, 3, 4]
    seat_options: List[int]
    #: normalise/validate user options -> (seats, options); raise ValueError
    normalize: Callable[[Dict[str, Any]], "tuple[int, Dict[str, Any]]"]
    #: key used to group quick-match queues for compatible options
    queue_key: Callable[[int, Dict[str, Any]], str]
    rated: bool = True

"""Shared base for short 2-player board games played as a "first to N" series
(XO, Connect Four). Handles rounds, alternate starters, the round-end pause
and forfeits; subclasses implement the board."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from games.base import GameEngine, GameResult, IllegalAction

ROUND_END_SECONDS = 2.4


def normalize_series(opts: Dict[str, Any]) -> int:
    raw = opts.get("need")
    if raw is None:
        need = 2
    elif isinstance(raw, bool) or isinstance(raw, float):
        raise ValueError("bad series length")
    else:
        try:
            need = int(raw)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("bad series length")
    if need not in (1, 2, 3, 5):
        raise ValueError("bad series length")
    return need


class SeriesEngine(GameEngine):
    TURN_SECONDS = 20.0
    MAX_ROUNDS = 15  # hard stop: draws can otherwise loop forever

    def __init__(self, seats: int, options: Dict[str, Any], rng=None):
        super().__init__(2, options, rng)
        self.need = int(self.options.get("need", 2))
        self.wins = [0, 0]
        self.draws = 0
        self.round = 0
        self.starter = 0
        self.turn: Optional[int] = None
        self.phase = "play"
        self.round_end_at: Optional[float] = None
        self.round_winner: Optional[int] = None

    # ---- to implement -------------------------------------------------
    def reset_board(self) -> None:
        raise NotImplementedError

    def board_view(self, seat: Optional[int]) -> Dict[str, Any]:
        raise NotImplementedError

    # ---- series flow ----------------------------------------------------
    def start(self, now: float) -> None:
        self.starter = self.rng.randrange(2)
        self._new_round()

    def _new_round(self) -> None:
        self.round += 1
        if self.round > 1:
            self.starter = 1 - self.starter
        self.turn = self.starter
        self.phase = "play"
        self.round_winner = None
        self.round_end_at = None
        self.reset_board()
        self.bump()

    def end_round(self, winner: Optional[int], now: float) -> None:
        self.round_winner = winner
        if winner is None:
            self.draws += 1
        else:
            self.wins[winner] += 1
        self.turn = None
        if winner is not None and self.wins[winner] >= self.need:
            self._finish_series(now)
        elif self.round >= self.MAX_ROUNDS:
            self._finish_series(now)
        else:
            self.phase = "round_end"
            self.round_end_at = now + ROUND_END_SECONDS
        self.bump()

    def _finish_series(self, now: float) -> None:
        self.phase = "over"
        a, b = self.wins
        if a == b:
            self.result = GameResult([], True, "series", f"مساوی {a} - {b}")
        else:
            w = 0 if a > b else 1
            self.result = GameResult([w], False, "series", f"برد سری {max(a, b)} - {min(a, b)}")

    def to_move(self) -> List[int]:
        if self.result or self.phase != "play" or self.turn is None:
            return []
        return [self.turn]

    def next_wake(self) -> Optional[float]:
        return self.round_end_at if self.phase == "round_end" else None

    def tick(self, now: float) -> bool:
        if self.phase == "round_end" and self.round_end_at is not None and now >= self.round_end_at:
            self._new_round()
            return True
        return False

    def require_turn(self, seat: int) -> None:
        if self.result:
            raise IllegalAction("بازی تمام شده")
        if self.phase != "play" or seat != self.turn:
            raise IllegalAction("نوبت شما نیست")

    def forfeit(self, seat: int, now: float, reason: str = "resign") -> None:
        if self.result:
            return
        self.phase = "over"
        self.turn = None
        why = {"resign": "انصراف حریف", "abandon": "ترک بازی", "timeout": "غیبت حریف"}.get(reason, reason)
        self.result = GameResult([1 - seat], False, reason, f"برد — {why}")
        self.bump()

    def view(self, seat: Optional[int], now: float) -> Dict[str, Any]:
        v = {
            "phase": self.phase,
            "turn": self.turn,
            "round": self.round,
            "wins": list(self.wins),
            "draws": self.draws,
            "need": self.need,
            "starter": self.starter,
            "round_winner": self.round_winner,
        }
        v.update(self.board_view(seat))
        return v

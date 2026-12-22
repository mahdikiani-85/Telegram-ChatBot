"""XO (tic-tac-toe) with two modes:

* classic  — standard 3x3.
* infinite — each player keeps at most 3 marks; placing a 4th removes that
  player's oldest mark, so rounds never stall in a draw.

Seat 0 plays X, seat 1 plays O. Action: {"type": "place", "cell": 0..8}.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from games.base import IllegalAction
from games.series import SeriesEngine, normalize_series

LINES = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]
INFINITE_KEEP = 3
INFINITE_MAX_PLIES = 60


def normalize_xo(opts: Dict[str, Any]):
    mode = str(opts.get("mode") or "classic")
    if mode not in ("classic", "infinite"):
        raise ValueError("bad mode")
    return 2, {"mode": mode, "need": normalize_series(opts)}


def xo_queue_key(seats: int, options: Dict[str, Any]) -> str:
    return f"xo:{options.get('mode')}:{options.get('need')}"


def winner_line(board: List[Optional[int]]) -> Optional[Tuple[int, Tuple[int, int, int]]]:
    for line in LINES:
        a, b, c = line
        if board[a] is not None and board[a] == board[b] == board[c]:
            return board[a], line
    return None


class XOEngine(SeriesEngine):
    KEY = "xo"
    TURN_SECONDS = 15.0

    def __init__(self, seats: int, options: Dict[str, Any], rng=None):
        super().__init__(2, options, rng)
        self.mode = self.options.get("mode", "classic")
        self.board: List[Optional[int]] = [None] * 9
        self.order: List[List[int]] = [[], []]
        self.line: Optional[Tuple[int, int, int]] = None
        self.plies = 0
        self.last: Optional[int] = None

    def reset_board(self) -> None:
        self.board = [None] * 9
        self.order = [[], []]
        self.line = None
        self.plies = 0
        self.last = None

    def act(self, seat: int, action: Dict[str, Any], now: float) -> None:
        self.require_turn(seat)
        if action.get("type") != "place":
            raise IllegalAction("حرکت نامعتبر")
        raw_cell = action.get("cell")
        if isinstance(raw_cell, bool) or isinstance(raw_cell, float):
            raise IllegalAction("خانه نامعتبر")
        try:
            cell = int(raw_cell)
        except (TypeError, ValueError, OverflowError):
            raise IllegalAction("خانه نامعتبر")
        if not 0 <= cell < 9 or self.board[cell] is not None:
            raise IllegalAction("این خانه پر است")
        if self.mode == "infinite" and len(self.order[seat]) >= INFINITE_KEEP:
            old = self.order[seat].pop(0)
            self.board[old] = None
        self.board[cell] = seat
        self.order[seat].append(cell)
        self.plies += 1
        self.last = cell
        self.bump()
        w = winner_line(self.board)
        if w:
            self.line = w[1]
            self.end_round(w[0], now)
        elif self.mode == "classic" and all(c is not None for c in self.board):
            self.end_round(None, now)
        elif self.mode == "infinite" and self.plies >= INFINITE_MAX_PLIES:
            self.end_round(None, now)
        else:
            self.turn = 1 - seat

    def board_view(self, seat: Optional[int]) -> Dict[str, Any]:
        fading = None
        if self.mode == "infinite" and self.turn is not None and len(self.order[self.turn]) >= INFINITE_KEEP:
            fading = self.order[self.turn][0]
        return {
            "mode": self.mode,
            "board": list(self.board),
            "order": [list(o) for o in self.order],
            "line": list(self.line) if self.line else None,
            "last": self.last,
            "fading": fading,
        }

    # ---------------------------------------------------------------- bot
    def bot_action(self, seat: int, level: int) -> Dict[str, Any]:
        empties = [i for i, c in enumerate(self.board) if c is None]
        if level <= 1:
            # take a win / block a loss sometimes, else random
            if self.rng.random() < 0.55:
                for who in (seat, 1 - seat):
                    for i in empties:
                        b, o = self._sim(self.board, self.order, who, i)
                        if winner_line(b):
                            return {"type": "place", "cell": i}
            return {"type": "place", "cell": self.rng.choice(empties)}
        if level == 2 and self.rng.random() < 0.22:
            return {"type": "place", "cell": self.rng.choice(empties)}
        depth = 9 if self.mode == "classic" else (4 if level == 2 else 6)
        best, best_score = [], -10**9
        for i in empties:
            b, o = self._sim(self.board, self.order, seat, i)
            score = -self._negamax(b, o, 1 - seat, depth - 1, -10**9, 10**9, 1)
            if score > best_score:
                best_score, best = score, [i]
            elif score == best_score:
                best.append(i)

        # prefer centre, then corners, among equally scored cells
        def pref(c: int) -> int:
            return 0 if c == 4 else (1 if c in (0, 2, 6, 8) else 2)

        top_pref = min(pref(c) for c in best)
        return {"type": "place", "cell": self.rng.choice([c for c in best if pref(c) == top_pref])}

    def _sim(self, board, order, who, cell):
        b = list(board)
        o = [list(order[0]), list(order[1])]
        if self.mode == "infinite" and len(o[who]) >= INFINITE_KEEP:
            b[o[who].pop(0)] = None
        b[cell] = who
        o[who].append(cell)
        return b, o

    def _negamax(self, board, order, who, depth, alpha, beta, ply) -> int:
        w = winner_line(board)
        if w:
            # previous mover won → bad for `who`
            return -(100 - ply)
        empties = [i for i, c in enumerate(board) if c is None]
        if not empties or depth <= 0:
            return 0
        best = -10**9
        for i in empties:
            b, o = self._sim(board, order, who, i)
            score = -self._negamax(b, o, 1 - who, depth - 1, -beta, -alpha, ply + 1)
            if score > best:
                best = score
            if best > alpha:
                alpha = best
            if alpha >= beta:
                break
        return best


def make_xo(seats: int, options: Dict[str, Any]) -> XOEngine:
    return XOEngine(2, options)

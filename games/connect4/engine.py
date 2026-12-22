"""Connect Four (7 columns x 6 rows) with a bitboard alpha-beta bot.

Seat 0 = red (starts round 1 unless random starter says otherwise),
seat 1 = yellow. Action: {"type": "drop", "col": 0..6}.

Cells in views are indexed r*7 + c with r = 0 at the BOTTOM row.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Tuple

from games.base import IllegalAction
from games.series import SeriesEngine, normalize_series

COLS, ROWS = 7, 6
H = ROWS + 1  # bitboard column height incl. sentinel
ORDER = [3, 2, 4, 1, 5, 0, 6]
BOTTOM = sum(1 << (c * H) for c in range(COLS))
FULL = BOTTOM * ((1 << ROWS) - 1)


def normalize_c4(opts: Dict[str, Any]):
    return 2, {"need": normalize_series(opts)}


def c4_queue_key(seats: int, options: Dict[str, Any]) -> str:
    return f"connect4:{options.get('need')}"


def _aligned(pos: int) -> bool:
    for shift in (1, H, H - 1, H + 1):
        m = pos & (pos >> shift)
        if m & (m >> (2 * shift)):
            return True
    return False


def _top_mask(c: int) -> int:
    return 1 << (ROWS - 1 + c * H)


def _bottom_mask(c: int) -> int:
    return 1 << (c * H)


def _col_mask(c: int) -> int:
    return ((1 << ROWS) - 1) << (c * H)


class _Search:
    """Negamax over (current, mask) bitboards, Pascal-Pons style."""

    def __init__(self, deadline: float):
        self.deadline = deadline
        self.nodes = 0
        self.tt: Dict[int, int] = {}

    def solve(self, cur: int, mask: int, moves: int, depth: int, alpha: int, beta: int) -> int:
        self.nodes += 1
        if self.nodes & 2047 == 0 and time.monotonic() > self.deadline:
            raise TimeoutError
        if moves >= COLS * ROWS:
            return 0
        # immediate win — scaled far above heuristic range [-6, +6]
        for c in range(COLS):
            if not (mask & _top_mask(c)):
                new = (mask + _bottom_mask(c)) & _col_mask(c)
                if _aligned(cur | new):
                    return 1000 + (COLS * ROWS + 1 - moves) // 2
        if depth <= 0:
            return self._heuristic(cur, mask)
        key = cur + mask
        ub = self.tt.get(key)
        if ub is not None and beta > ub:
            beta = ub
            if alpha >= beta:
                return beta
        best = -10**6
        opp = cur ^ mask
        for c in ORDER:
            if mask & _top_mask(c):
                continue
            new_mask = mask | (mask + _bottom_mask(c))
            score = -self.solve(opp, new_mask, moves + 1, depth - 1, -beta, -alpha)
            if score > best:
                best = score
            if score > alpha:
                alpha = score
            if alpha >= beta:
                break
        self.tt[key] = best if best < beta else self.tt.get(key, 10**6)
        return best

    @staticmethod
    def _heuristic(cur: int, mask: int) -> int:
        # symmetric positional score (centre column control, [-6, +6])
        opp = cur ^ mask
        centre = _col_mask(3)
        return bin(cur & centre).count("1") - bin(opp & centre).count("1")


class Connect4Engine(SeriesEngine):
    KEY = "connect4"
    TURN_SECONDS = 20.0
    BOT_THREADED = True

    def __init__(self, seats: int, options: Dict[str, Any], rng=None):
        super().__init__(2, options, rng)
        self.cells: List[Optional[int]] = [None] * (COLS * ROWS)
        self.heights = [0] * COLS
        self.last: Optional[Tuple[int, int]] = None
        self.line: Optional[List[int]] = None
        self.moves = 0

    def reset_board(self) -> None:
        self.cells = [None] * (COLS * ROWS)
        self.heights = [0] * COLS
        self.last = None
        self.line = None
        self.moves = 0

    def act(self, seat: int, action: Dict[str, Any], now: float) -> None:
        self.require_turn(seat)
        if action.get("type") != "drop":
            raise IllegalAction("حرکت نامعتبر")
        raw_col = action.get("col")
        if isinstance(raw_col, bool) or isinstance(raw_col, float):
            raise IllegalAction("ستون نامعتبر")
        try:
            col = int(raw_col)
        except (TypeError, ValueError, OverflowError):
            raise IllegalAction("ستون نامعتبر")
        if not 0 <= col < COLS or self.heights[col] >= ROWS:
            raise IllegalAction("این ستون پر است")
        row = self.heights[col]
        self.heights[col] += 1
        self.cells[row * COLS + col] = seat
        self.last = (row, col)
        self.moves += 1
        self.bump()
        line = self._find_line(row, col, seat)
        if line:
            self.line = line
            self.end_round(seat, now)
        elif self.moves >= COLS * ROWS:
            self.end_round(None, now)
        else:
            self.turn = 1 - seat

    def _find_line(self, row: int, col: int, seat: int) -> Optional[List[int]]:
        for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
            cells = [(row, col)]
            for sign in (1, -1):
                r, c = row + dr * sign, col + dc * sign
                while 0 <= r < ROWS and 0 <= c < COLS and self.cells[r * COLS + c] == seat:
                    cells.append((r, c))
                    r += dr * sign
                    c += dc * sign
            if len(cells) >= 4:
                cells.sort()
                return [r * COLS + c for r, c in cells]
        return None

    def board_view(self, seat: Optional[int]) -> Dict[str, Any]:
        return {
            "cells": list(self.cells),
            "heights": list(self.heights),
            "last": (self.last[0] * COLS + self.last[1]) if self.last else None,
            "line": self.line,
        }

    # ---------------------------------------------------------------- bot
    def _bitboards(self, seat: int) -> Tuple[int, int]:
        cur = mask = 0
        for r in range(ROWS):
            for c in range(COLS):
                v = self.cells[r * COLS + c]
                if v is None:
                    continue
                bit = 1 << (c * H + r)
                mask |= bit
                if v == seat:
                    cur |= bit
        return cur, mask

    def bot_job(self, seat: int, level: int):
        cur, mask = self._bitboards(seat)
        moves = self.moves
        heights = list(self.heights)
        rnd = self.rng.random()
        rng_choice = __import__("random").Random(rnd)

        def run() -> Dict[str, Any]:
            legal = [c for c in ORDER if heights[c] < ROWS]
            # always take an immediate win; block an immediate loss (level>=2)
            for c in legal:
                new = (mask + _bottom_mask(c)) & _col_mask(c)
                if _aligned(cur | new):
                    return {"type": "drop", "col": c}
            opp = cur ^ mask
            if level >= 2 or rng_choice.random() < 0.6:
                for c in legal:
                    new = (mask + _bottom_mask(c)) & _col_mask(c)
                    if _aligned(opp | new):
                        return {"type": "drop", "col": c}
            if level <= 1:
                weights = [4 - abs(3 - c) for c in legal]
                return {"type": "drop", "col": rng_choice.choices(legal, weights=weights)[0]}
            max_depth, seconds = (5, 0.5) if level == 2 else (12, 1.4)
            deadline = time.monotonic() + seconds
            best_col = legal[0]
            for depth in range(2, max_depth + 1):
                try:
                    search = _Search(deadline)
                    scores = []
                    for c in legal:
                        new_mask = mask | (mask + _bottom_mask(c))
                        s = -search.solve(opp, new_mask, moves + 1, depth - 1, -10**6, 10**6)
                        scores.append((s, c))
                    top = max(s for s, _ in scores)
                    cands = [c for s, c in scores if s == top]
                    best_col = cands[0] if level == 3 else rng_choice.choice(cands)
                except TimeoutError:
                    break
            return {"type": "drop", "col": best_col}

        return run

    def bot_action(self, seat: int, level: int) -> Dict[str, Any]:
        return self.bot_job(seat, level)()


def make_c4(seats: int, options: Dict[str, Any]) -> Connect4Engine:
    return Connect4Engine(2, options)

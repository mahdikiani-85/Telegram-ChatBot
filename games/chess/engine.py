"""Authoritative chess engine (python-chess rules) with server-side clocks.

Seat 0 = White, seat 1 = Black. Actions:
  {"type": "move", "uci": "e2e4"}       (promotion: "e7e8q")
  {"type": "draw"}                      offer a draw
  {"type": "draw_accept"} / {"type": "draw_decline"}
  {"type": "undo"}                      only when options["undo"] (bot rooms)
"""
from __future__ import annotations

import random
from typing import Any, Dict, List, Optional

import chess

from games.base import GameEngine, GameResult, IllegalAction
from games.chess.ai import choose_move, evaluate, quiesce_evaluate

TIME_CONTROLS = {
    "1+0": (60_000, 0),
    "3+2": (180_000, 2_000),
    "5+0": (300_000, 0),
    "10+0": (600_000, 0),
    "none": (0, 0),
}
FIRST_MOVE_SECONDS = 30.0

_REASON_FA = {
    "checkmate": "کیش و مات",
    "stalemate": "پات",
    "insufficient": "مهره کافی برای مات نیست",
    "repetition": "تکرار سه‌باره",
    "fifty": "قانون ۵۰ حرکت",
    "agreement": "توافق دو طرف",
    "timeout": "اتمام زمان",
    "resign": "انصراف",
    "abandon": "ترک بازی",
    "aborted": "بازی شروع نشد",
}


def normalize_chess(opts: Dict[str, Any]):
    tc = str(opts.get("tc") or "5+0")
    if tc not in TIME_CONTROLS:
        raise ValueError("bad time control")
    return 2, {"tc": tc}


def chess_queue_key(seats: int, options: Dict[str, Any]) -> str:
    return f"chess:{options.get('tc', '5+0')}"


class ChessEngine(GameEngine):
    KEY = "chess"
    TURN_SECONDS = None  # clocks are handled here
    BOT_THREADED = True

    def __init__(self, seats: int = 2, options: Optional[Dict[str, Any]] = None, rng=None):
        super().__init__(2, options or {}, rng)
        self.board = chess.Board()
        base, inc = TIME_CONTROLS.get(self.options.get("tc", "5+0"), (300_000, 0))
        self.base_ms = base
        self.inc_ms = inc
        self.remaining = [base, base]
        self.turn_started: Optional[float] = None
        self.started_at: Optional[float] = None
        self.san: List[str] = []
        self.draw_offer: Optional[int] = None
        self._last_draw_offer_ply: Dict[int, int] = {}
        self._clock_history: List[List[int]] = []
        self.last_move: Optional[chess.Move] = None
        self.phase = "play"

    # ------------------------------------------------------------------
    @property
    def has_clock(self) -> bool:
        return self.base_ms > 0

    def _seat_to_move(self) -> int:
        return 0 if self.board.turn == chess.WHITE else 1

    def start(self, now: float) -> None:
        self.started_at = now
        self.turn_started = now
        self.bump()

    def to_move(self) -> List[int]:
        if self.result:
            return []
        return [self._seat_to_move()]

    def _clock_running(self) -> bool:
        # Clocks start once both sides made their first move.
        return self.has_clock and len(self.board.move_stack) >= 2 and not self.result

    def _live_remaining(self, now: float) -> List[int]:
        rem = list(self.remaining)
        if self._clock_running() and self.turn_started is not None:
            s = self._seat_to_move()
            rem[s] = max(0, int(rem[s] - (now - self.turn_started) * 1000))
        return rem

    # ------------------------------------------------------------------
    def act(self, seat: int, action: Dict[str, Any], now: float) -> None:
        if self.result:
            raise IllegalAction("بازی تمام شده")
        kind = action.get("type")
        if kind == "move":
            self._move(seat, str(action.get("uci") or ""), now)
        elif kind == "draw":
            if self.draw_offer is not None:
                raise IllegalAction("پیشنهاد تساوی در جریان است")
            ply = len(self.board.move_stack)
            if ply < 2:
                raise IllegalAction("هنوز زود است")
            if self._last_draw_offer_ply.get(seat) == ply:
                raise IllegalAction("در این حرکت قبلاً پیشنهاد تساوی داده‌اید")
            self.draw_offer = seat
            self._last_draw_offer_ply[seat] = ply
            self.bump()
        elif kind == "draw_accept":
            if self.draw_offer is None or self.draw_offer == seat:
                raise IllegalAction("پیشنهادی وجود ندارد")
            if self._clock_running() and self.turn_started is not None:
                active = self._seat_to_move()
                if (now - self.turn_started) * 1000 >= self.remaining[active]:
                    self.remaining[active] = 0
                    self._flag(active)
                    return
                self.remaining = self._live_remaining(now)
            self._finish([], True, "agreement")
        elif kind == "draw_decline":
            if self.draw_offer is None or self.draw_offer == seat:
                raise IllegalAction("پیشنهادی وجود ندارد")
            self.draw_offer = None
            self.bump()
        elif kind == "undo":
            self._undo(seat, now)
        else:
            raise IllegalAction("حرکت نامعتبر")

    def _move(self, seat: int, uci: str, now: float) -> None:
        if seat != self._seat_to_move():
            raise IllegalAction("نوبت شما نیست")
        try:
            move = chess.Move.from_uci(uci)
        except ValueError:
            raise IllegalAction("حرکت نامعتبر")
        if not move:
            raise IllegalAction("حرکت نامعتبر")
        if move not in self.board.legal_moves:
            # auto-queen if the client omitted promotion
            if len(uci) == 4:
                try:
                    q = chess.Move.from_uci(uci + "q")
                except ValueError:
                    raise IllegalAction("حرکت غیرمجاز")
                if q in self.board.legal_moves:
                    move = q
                else:
                    raise IllegalAction("حرکت غیرمجاز")
            else:
                raise IllegalAction("حرکت غیرمجاز")
        pre_clock = list(self.remaining)
        if self._clock_running() and self.turn_started is not None:
            used = int((now - self.turn_started) * 1000)
            self.remaining[seat] = self.remaining[seat] - used
            if self.remaining[seat] <= 0:
                self.remaining[seat] = 0
                self._flag(seat)
                return
            self.remaining[seat] += self.inc_ms
        self._clock_history.append(pre_clock)
        self.san.append(self.board.san(move))
        self.board.push(move)
        self.last_move = move
        self.turn_started = now
        if self.draw_offer is not None and self.draw_offer != seat:
            self.draw_offer = None  # moving declines a pending offer
        self.bump()
        self._check_end()

    def _undo(self, seat: int, now: float) -> None:
        if not self.options.get("undo"):
            raise IllegalAction("برگشت حرکت فقط مقابل ربات")
        stack = self.board.move_stack
        if not stack:
            raise IllegalAction("حرکتی برای برگشت نیست")
        # pop until it is `seat`'s turn again and at least one of their moves is undone
        pops = 1 if self._seat_to_move() != seat else 2
        if len(stack) < pops:
            raise IllegalAction("حرکتی برای برگشت نیست")
        live = self._live_remaining(now) if self.has_clock else list(self.remaining)
        saved_rem = list(self.remaining)
        for _ in range(pops):
            self.board.pop()
            self.san.pop()
            if self._clock_history:
                saved_rem = self._clock_history.pop()
        if self.has_clock:
            # Roll back any increment gained while never refunding elapsed turn time
            self.remaining = [min(saved_rem[0], live[0]), min(saved_rem[1], live[1])]
        self.last_move = self.board.peek() if self.board.move_stack else None
        self.draw_offer = None
        self._last_draw_offer_ply.clear()
        self.turn_started = now
        self.bump()

    def _check_end(self) -> None:
        b = self.board
        if b.is_checkmate():
            winner = 1 if b.turn == chess.WHITE else 0
            self._finish([winner], False, "checkmate")
        elif b.is_stalemate():
            self._finish([], True, "stalemate")
        elif b.is_insufficient_material():
            self._finish([], True, "insufficient")
        elif b.is_repetition(3):
            self._finish([], True, "repetition")
        elif b.halfmove_clock >= 100:
            self._finish([], True, "fifty")

    def _flag(self, seat: int) -> None:
        winner = 1 - seat
        color = chess.WHITE if winner == 0 else chess.BLACK
        if self.board.has_insufficient_material(color):
            self._finish([], True, "timeout")
        else:
            self._finish([winner], False, "timeout")

    def _finish(self, winners: List[int], draw: bool, reason: str) -> None:
        self.phase = "over"
        names = {0: "سفید", 1: "سیاه"}
        why = _REASON_FA.get(reason, reason)
        if draw:
            summary = f"مساوی — {why}"
        else:
            summary = f"{names[winners[0]]} برد — {why}"
        self.result = GameResult(winners=winners, draw=draw, reason=reason, summary=summary)
        self.draw_offer = None
        self.bump()

    def forfeit(self, seat: int, now: float, reason: str = "resign") -> None:
        if self.result:
            return
        if self.has_clock and self._clock_running():
            self.remaining = self._live_remaining(now)
        self._finish([1 - seat], False, reason)

    # ------------------------------------------------------------------
    def next_wake(self) -> Optional[float]:
        if self.result or self.turn_started is None:
            return None
        if self._clock_running():
            s = self._seat_to_move()
            return self.turn_started + self.remaining[s] / 1000.0
        # first-move window (human-vs-human only) so an AFK opponent can't
        # hold a freshly matched game hostage
        if len(self.board.move_stack) < 2 and not self.options.get("bot"):
            return self.turn_started + FIRST_MOVE_SECONDS
        return None

    def tick(self, now: float) -> bool:
        if self.result or self.turn_started is None:
            return False
        if self._clock_running():
            s = self._seat_to_move()
            if (now - self.turn_started) * 1000 >= self.remaining[s]:
                self.remaining[s] = 0
                self._flag(s)
                return True
            return False
        wake = self.next_wake()
        if wake is not None and now >= wake and len(self.board.move_stack) < 2:
            s = self._seat_to_move()
            if len(self.board.move_stack) == 0:
                # nobody moved: abort without a loser
                self._finish([], True, "aborted")
            else:
                self._finish([1 - s], False, "abandon")
            return True
        return False

    def on_turn_timeout(self, seat: int, now: float) -> None:  # pragma: no cover
        self.tick(now)

    # ------------------------------------------------------------------
    def bot_job(self, seat: int, level: int):
        board = self.board.copy(stack=True)
        rng = random.Random(self.rng.random())
        return lambda: {"type": "move", "uci": choose_move(board, level, rng).uci()}

    def bot_action(self, seat: int, level: int) -> Dict[str, Any]:
        return self.bot_job(seat, level)()

    def bot_react(self, seat: int) -> Optional[Dict[str, Any]]:
        """Bots answer draw offers instantly: accept only when genuinely worse (quiesced)."""
        if self.draw_offer is None or self.draw_offer == seat:
            return None
        score = quiesce_evaluate(self.board)
        if self._seat_to_move() != seat:
            score = -score
        return {"type": "draw_accept" if score < -150 else "draw_decline"}

    # ------------------------------------------------------------------
    def view(self, seat: Optional[int], now: float) -> Dict[str, Any]:
        b = self.board
        turn = self._seat_to_move()
        legal: Dict[str, List[str]] = {}
        if seat == turn and not self.result:
            for m in b.legal_moves:
                f = chess.square_name(m.from_square)
                t = chess.square_name(m.to_square)
                lst = legal.setdefault(f, [])
                if t not in lst:
                    lst.append(t)
        check = None
        if b.is_check():
            ksq = b.king(b.turn)
            if ksq is not None:
                check = chess.square_name(ksq)
        clock = None
        if self.has_clock:
            clock = {
                "ms": self._live_remaining(now),
                "running": turn if self._clock_running() else None,
                "base": self.base_ms,
                "inc": self.inc_ms,
            }
        first_move_deadline = None
        if not self._clock_running() and not self.result and not self.options.get("bot"):
            wake = self.next_wake()
            if wake is not None:
                first_move_deadline = max(0, int((wake - now) * 1000))
        lm = self.last_move
        can_undo = (
            self.result is None
            and seat in (0, 1)
            and bool(self.options.get("undo"))
            and len(b.move_stack) >= (1 if turn != seat else 2)
        )
        return {
            "fen": b.fen(),
            "turn": turn,
            "color": seat if seat in (0, 1) else None,
            "last": [chess.square_name(lm.from_square), chess.square_name(lm.to_square)] if lm else None,
            "check": check,
            "legal": legal,
            "san": self.san,
            "clock": clock,
            "first_move_ms": first_move_deadline,
            "draw_offer": self.draw_offer,
            "can_undo": can_undo,
            "phase": self.phase,
        }


def make_chess(seats: int, options: Dict[str, Any]) -> ChessEngine:
    return ChessEngine(2, options)

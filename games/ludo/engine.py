"""Authoritative Death Note Ludo engine (2, 3 or 4 players, 3 distinct maps)."""
from __future__ import annotations

import random
from typing import Any, Dict, List, Optional, Tuple

from games.base import GameEngine, GameResult, IllegalAction

from .ai import choose_ludo_pawn
from .maps import DEFAULT_MAP, LUDO_MAPS, get_ludo_map

ROLL_ANIM_S = 0.65
MOVE_BASE_S = 0.35
MOVE_PER_STEP_S = 0.12
NO_MOVE_PAUSE_S = 0.95
THREE_SIXES_PAUSE_S = 1.05


class LudoEngine(GameEngine):
    KEY = "ludo"
    TURN_SECONDS = 25.0
    BOT_REPLACEABLE = True

    def __init__(self, seats: int, options: Dict[str, Any], rng: Optional[random.Random] = None):
        if seats not in (2, 3, 4):
            raise ValueError("منچ ۲ تا ۴ نفره است")
        super().__init__(seats, options, rng)
        map_id = str(self.options.get("map") or DEFAULT_MAP).strip().lower()
        self.map_cfg = get_ludo_map(map_id)
        self.map_id = self.map_cfg["id"]
        self.options["map"] = self.map_id
        self.options["mode"] = seats

        self.layout: str = self.map_cfg["layout"]
        self.track_len: int = int(self.map_cfg["track_len"])
        self.home_entry_prog: int = self.track_len - 1  # shared track is 0..track_len-2 (turns orthogonally into home lane)
        self.home_len: int = int(self.map_cfg["home_len"])
        self.finish_prog: int = self.home_entry_prog + self.home_len
        self.pawns_per_player: int = int(self.map_cfg["pawns_per_player"])
        self.safe_indices: List[int] = list(self.map_cfg["safe_indices"])
        self.safe_set = set(self.safe_indices)
        self.special_tiles: Dict[int, Dict[str, Any]] = {
            int(k): dict(v) for k, v in self.map_cfg["special_tiles"].items()
        }
        self.start_offsets: List[int] = list(self.map_cfg["start_offsets_by_seats"][seats])
        self.slot_colors: List[int] = list(self.map_cfg["slot_colors_by_seats"][seats])

        # Pawn progress per seat: -1 = in base, 0..track_len-1 = track, track_len..finish_prog-1 = home col, finish_prog = done
        self.pawns: List[List[int]] = [[-1] * self.pawns_per_player for _ in range(seats)]
        self.turn: int = 0
        self.phase: str = "roll"  # roll | choose | animating | over
        self.dice: Optional[int] = None
        self.consecutive_sixes: int = 0
        self.move_seq: int = 0
        self.last_event: Optional[Dict[str, Any]] = None
        self.pause_until: Optional[float] = None
        self._after_anim_phase: str = "roll"
        self._after_anim_turn: int = 0
        self.bot_rng = random.Random(self.rng.random())

    # ----- lifecycle -------------------------------------------------
    def start(self, now: float) -> None:
        self.pawns = [[-1] * self.pawns_per_player for _ in range(self.seats)]
        self.turn = 0
        self.phase = "roll"
        self.dice = None
        self.consecutive_sixes = 0
        self.move_seq = 0
        self.last_event = None
        self.pause_until = None
        self._after_anim_phase = "roll"
        self._after_anim_turn = 0
        self.result = None
        self.bump()

    def to_move(self) -> List[int]:
        if self.result is not None or self.phase not in ("roll", "choose"):
            return []
        return [self.turn]

    def next_wake(self) -> Optional[float]:
        if self.result is None and self.phase == "animating":
            return self.pause_until
        return None

    def tick(self, now: float) -> bool:
        if self.result is not None:
            return False
        if self.phase == "animating" and self.pause_until is not None and now >= self.pause_until:
            self.pause_until = None
            self.turn = self._after_anim_turn
            self.phase = self._after_anim_phase
            if self.phase == "roll":
                self.dice = None
            self.bump()
            return True
        return False

    # ----- rule helpers ----------------------------------------------
    def track_index(self, seat: int, prog: int) -> Optional[int]:
        if 0 <= prog < self.home_entry_prog:
            return (self.start_offsets[seat] + prog) % self.track_len
        return None

    def legal_pawns(self, seat: int) -> List[int]:
        if self.dice is None:
            return []
        d = self.dice
        out: List[int] = []
        for idx, prog in enumerate(self.pawns[seat]):
            if prog == self.finish_prog:
                continue
            if prog == -1:
                if d == 6:
                    out.append(idx)
            else:
                if prog + d <= self.finish_prog:
                    out.append(idx)
        return out

    def _finished_counts(self) -> List[int]:
        return [sum(1 for p in plist if p == self.finish_prog) for plist in self.pawns]

    # ----- actions ---------------------------------------------------
    def act(self, seat: int, action: Dict[str, Any], now: float) -> None:
        if self.result is not None:
            raise IllegalAction("بازی تمام شده است")
        if seat != self.turn:
            raise IllegalAction("نوبت شما نیست")
        act_type = str(action.get("type") or "")

        if self.phase == "roll":
            if act_type != "roll":
                raise IllegalAction("ابتدا باید تاس بیندازید")
            self._handle_roll(seat, now)
            return

        if self.phase == "choose":
            if act_type != "move":
                raise IllegalAction("یک مهره مجاز انتخاب کنید")
            raw_pawn = action.get("pawn")
            if isinstance(raw_pawn, bool) or not isinstance(raw_pawn, int):
                raise IllegalAction("شماره مهره نامعتبر است")
            self._handle_move(seat, raw_pawn, now)
            return

        raise IllegalAction("لطفاً تا پایان حرکت صبر کنید")

    def _handle_roll(self, seat: int, now: float) -> None:
        d = self.rng.randint(1, 6)
        self.dice = d
        self.move_seq += 1

        # Classic 3-consecutive-6 forfeit rule
        if d == 6:
            self.consecutive_sixes += 1
            if self.consecutive_sixes >= 3:
                self.consecutive_sixes = 0
                self.last_event = {
                    "seq": self.move_seq,
                    "type": "three_sixes",
                    "seat": seat,
                    "dice": d,
                }
                self.phase = "animating"
                self._after_anim_phase = "roll"
                self._after_anim_turn = (seat + 1) % self.seats
                self.pause_until = now + THREE_SIXES_PAUSE_S
                self.bump()
                return
        else:
            self.consecutive_sixes = 0

        legal = self.legal_pawns(seat)
        if not legal:
            self.last_event = {
                "seq": self.move_seq,
                "type": "no_move",
                "seat": seat,
                "dice": d,
            }
            self.phase = "animating"
            self._after_anim_phase = "roll"
            self._after_anim_turn = (seat + 1) % self.seats
            self.pause_until = now + NO_MOVE_PAUSE_S
            self.bump()
            return

        self.last_event = {
            "seq": self.move_seq,
            "type": "roll",
            "seat": seat,
            "dice": d,
        }
        self.phase = "choose"
        self.bump()

    def _handle_move(self, seat: int, pawn_idx: int, now: float) -> None:
        legal = self.legal_pawns(seat)
        if pawn_idx not in legal:
            raise IllegalAction("این مهره حرکت مجاز ندارد")
        d = self.dice or 1
        old_prog = self.pawns[seat][pawn_idx]

        if old_prog == -1:
            steps = [0]
            new_prog = 0
        else:
            steps = list(range(old_prog + 1, old_prog + d + 1))
            new_prog = old_prog + d

        # Special tile resolution (portal / boost / trap) on shared track
        special_ev: Optional[Dict[str, Any]] = None
        if 0 <= new_prog < self.home_entry_prog:
            t_idx = self.track_index(seat, new_prog)
            if t_idx is not None and t_idx in self.special_tiles:
                spec = self.special_tiles[t_idx]
                delta = int(spec.get("delta", 0))
                after_spec = max(0, min(self.home_entry_prog - 1, new_prog + delta))
                if after_spec != new_prog:
                    special_ev = {
                        "kind": spec["kind"],
                        "from_prog": new_prog,
                        "to_prog": after_spec,
                    }
                    new_prog = after_spec

        self.pawns[seat][pawn_idx] = new_prog

        # Capture opponent pawns on non-safe shared track square
        captured: List[Dict[str, Any]] = []
        dest_idx = self.track_index(seat, new_prog)
        if dest_idx is not None and dest_idx not in self.safe_set:
            for other in range(self.seats):
                if other == seat:
                    continue
                for op_idx, op_prog in enumerate(self.pawns[other]):
                    if self.track_index(other, op_prog) == dest_idx:
                        self.pawns[other][op_idx] = -1
                        captured.append({
                            "seat": other,
                            "pawn": op_idx,
                            "track_idx": dest_idx,
                        })

        reached_home = new_prog == self.finish_prog
        bonus_reason: Optional[str] = None
        if captured:
            bonus_reason = "capture"
        elif reached_home:
            bonus_reason = "home"
        elif d == 6:
            bonus_reason = "six"

        self.move_seq += 1
        self.last_event = {
            "seq": self.move_seq,
            "type": "move",
            "seat": seat,
            "dice": d,
            "pawn": pawn_idx,
            "from_prog": old_prog,
            "to_prog": new_prog,
            "steps": steps,
            "captured": captured,
            "special": special_ev,
            "bonus_reason": bonus_reason,
        }

        # Check win
        if all(p == self.finish_prog for p in self.pawns[seat]):
            self.phase = "over"
            self.pause_until = None
            self.result = GameResult(
                winners=[seat],
                draw=False,
                reason="all_home",
                summary="تمام مهره‌هایش را به مرکز قلعه رساند و پیروز شد!",
                extra={"map": self.map_id},
            )
            self.bump()
            return

        if bonus_reason is not None:
            next_seat = seat
        else:
            next_seat = (seat + 1) % self.seats
            self.consecutive_sixes = 0

        dur = MOVE_BASE_S + MOVE_PER_STEP_S * len(steps) + (0.35 if special_ev else 0.0) + (0.25 if captured else 0.0)
        self.phase = "animating"
        self._after_anim_phase = "roll"
        self._after_anim_turn = next_seat
        self.pause_until = now + min(2.0, dur)
        self.bump()

    def bot_action(self, seat: int, level: int) -> Dict[str, Any]:
        if self.phase == "roll":
            return {"type": "roll"}
        if self.phase == "choose":
            pawn = choose_ludo_pawn(self, seat, level, self.bot_rng)
            return {"type": "move", "pawn": pawn}
        return {"type": "roll"}

    def forfeit(self, seat: int, now: float, reason: str = "resign") -> None:
        if self.result is not None:
            return
        others = [s for s in range(self.seats) if s != seat]
        # Most progress among remaining players wins
        scores = {s: sum(max(0, p + 1) for p in self.pawns[s]) for s in others}
        best = max(scores.values(), default=0)
        winners = [s for s in others if scores[s] == best] or others
        self.phase = "over"
        self.pause_until = None
        self.result = GameResult(
            winners=winners,
            draw=False,
            reason=reason,
            summary="حریف از ادامه بازی انصراف داد",
        )
        self.bump()

    def view(self, seat: Optional[int], now: float) -> Dict[str, Any]:
        legal = self.legal_pawns(seat) if (seat is not None and self.phase == "choose" and seat == self.turn) else []
        return {
            "map": self.map_id,
            "map_title": self.map_cfg["title"],
            "layout": self.layout,
            "phase": self.phase,
            "turn": self.turn if self.phase != "over" else None,
            "dice": self.dice,
            "pawns_per_player": self.pawns_per_player,
            "track_len": self.track_len,
            "home_entry_prog": self.home_entry_prog,
            "home_len": self.home_len,
            "finish_prog": self.finish_prog,
            "pawns": [list(p) for p in self.pawns],
            "safe_indices": list(self.safe_indices),
            "special_tiles": {str(k): v for k, v in self.special_tiles.items()},
            "start_offsets": list(self.start_offsets),
            "slot_colors": list(self.slot_colors),
            "legal_pawns": legal,
            "can_roll": (seat is not None and self.phase == "roll" and seat == self.turn and self.result is None),
            "consecutive_sixes": self.consecutive_sixes,
            "move_seq": self.move_seq,
            "last_event": self.last_event,
            "finished_counts": self._finished_counts(),
        }


def normalize_ludo(opts: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    raw_mode = opts.get("mode", 4)
    try:
        seats = int(raw_mode)
    except (TypeError, ValueError):
        raise ValueError("تعداد بازیکن منچ نامعتبر است")
    if seats not in (2, 3, 4):
        raise ValueError("منچ ۲ تا ۴ نفره است")
    map_id = str(opts.get("map") or DEFAULT_MAP).strip().lower()
    if map_id not in LUDO_MAPS:
        raise ValueError("نقشه منچ نامعتبر است")
    return seats, {"mode": seats, "map": map_id}


def ludo_queue_key(seats: int, options: Dict[str, Any]) -> str:
    return f"ludo:{seats}:{options.get('map', DEFAULT_MAP)}"


def make_ludo(seats: int, options: Dict[str, Any]) -> LudoEngine:
    return LudoEngine(seats, options)

"""Authoritative Death Note Snakes & Ladders engine (2, 3 or 4 players)."""
from __future__ import annotations

import random
from typing import Any, Dict, List, Optional, Tuple

from games.base import GameEngine, GameResult, IllegalAction

from .maps import DEFAULT_MAP, SNAKES_MAPS, get_snakes_map

MAX_CONSECUTIVE_SIXES = 2  # up to 2 bonus rolls on 6; 3rd 6 moves normally & ends turn
ANIM_BASE_S = 0.72
ANIM_PER_STEP_S = 0.13
ANIM_PER_EVENT_S = 0.55
ANIM_MAX_S = 3.0


class SnakesEngine(GameEngine):
    KEY = "snakes"
    TURN_SECONDS = 25.0
    BOT_REPLACEABLE = True

    def __init__(self, seats: int, options: Dict[str, Any], rng: Optional[random.Random] = None):
        if seats not in (2, 3, 4):
            raise ValueError("مار و پله ۲ تا ۴ نفره است")
        super().__init__(seats, options, rng)
        map_id = str(self.options.get("map") or DEFAULT_MAP).strip().lower()
        self.map_cfg = get_snakes_map(map_id)
        self.map_id = self.map_cfg["id"]
        self.options["map"] = self.map_id
        self.options["mode"] = seats

        self.ladders: Dict[int, int] = dict(self.map_cfg["ladders"])
        self.snakes: Dict[int, int] = dict(self.map_cfg["snakes"])
        self.specials: Dict[int, str] = dict(self.map_cfg["specials"])

        self.positions: List[int] = [0] * seats
        self.shields: List[bool] = [False] * seats
        self.turn: int = 0
        self.phase: str = "roll"  # roll | animating | over
        self.consecutive_sixes: int = 0
        self.move_seq: int = 0
        self.last_move: Optional[Dict[str, Any]] = None
        self.pause_until: Optional[float] = None
        self._next_turn: int = 0
        self.stats_snakes_hit: List[int] = [0] * seats
        self.stats_ladders_climbed: List[int] = [0] * seats

    # ----- lifecycle -------------------------------------------------
    def start(self, now: float) -> None:
        self.positions = [0] * self.seats
        self.shields = [False] * self.seats
        self.turn = 0
        self.phase = "roll"
        self.consecutive_sixes = 0
        self.move_seq = 0
        self.last_move = None
        self.pause_until = None
        self._next_turn = 0
        self.result = None
        self.bump()

    def to_move(self) -> List[int]:
        if self.result is not None or self.phase != "roll":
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
            self.turn = self._next_turn
            self.phase = "roll"
            self.bump()
            return True
        return False

    # ----- movement helpers ------------------------------------------
    def _walk_steps(self, start: int, delta: int) -> Tuple[List[int], bool]:
        """Compute step-by-step path from `start` advancing `delta` with bounce-back at 100."""
        steps: List[int] = []
        pos = start
        direction = 1
        bounced = False
        for _ in range(delta):
            pos += direction
            if pos > 100:
                pos = 99
                direction = -1
                bounced = True
            steps.append(pos)
        return steps, bounced

    def _resolve_tile_chain(
        self,
        seat: int,
        pos: int,
        events: List[Dict[str, Any]],
    ) -> Tuple[int, bool]:
        """Resolve snakes, ladders, and Death Note special tiles (bounded chain)."""
        grant_extra = False
        visited_specials: set[int] = set()

        for _ in range(4):
            if pos == 100:
                break

            # 1. Ladder
            if pos in self.ladders:
                dest = self.ladders[pos]
                events.append({"kind": "ladder", "from": pos, "to": dest})
                self.stats_ladders_climbed[seat] += 1
                pos = dest
                continue

            # 2. Snake
            if pos in self.snakes:
                dest = self.snakes[pos]
                if self.shields[seat]:
                    self.shields[seat] = False
                    events.append({"kind": "shield_block", "at": pos, "snake_to": dest})
                    break
                events.append({"kind": "snake", "from": pos, "to": dest})
                self.stats_snakes_hit[seat] += 1
                pos = dest
                continue

            # 3. Death Note special tile
            spec = self.specials.get(pos)
            if spec and pos not in visited_specials:
                visited_specials.add(pos)
                if spec == "shield":
                    if not self.shields[seat]:
                        self.shields[seat] = True
                        events.append({"kind": "special", "tile": "shield", "at": pos})
                    else:
                        # Already shielded: tiny +2 forward boost
                        boost_steps, _ = self._walk_steps(pos, 2)
                        dest = boost_steps[-1]
                        events.append({
                            "kind": "special",
                            "tile": "shield_boost",
                            "at": pos,
                            "to": dest,
                        })
                        pos = dest
                        continue
                elif spec == "extra_roll":
                    grant_extra = True
                    events.append({"kind": "special", "tile": "extra_roll", "at": pos})
                elif spec == "apple":
                    apple_steps, _ = self._walk_steps(pos, 3)
                    dest = apple_steps[-1]
                    events.append({
                        "kind": "special",
                        "tile": "apple",
                        "at": pos,
                        "steps": apple_steps,
                        "to": dest,
                    })
                    pos = dest
                    continue
                elif spec == "curse":
                    # Find leading opponent on the board
                    rivals = [
                        s for s in range(self.seats)
                        if s != seat and self.positions[s] > 0
                    ]
                    if rivals:
                        max_pos = max(self.positions[s] for s in rivals)
                        top_rivals = [s for s in rivals if self.positions[s] == max_pos]
                        target = self.rng.choice(top_rivals)
                        old_p = self.positions[target]
                        new_p = max(1, old_p - 3)
                        self.positions[target] = new_p
                        events.append({
                            "kind": "special",
                            "tile": "curse",
                            "at": pos,
                            "target_seat": target,
                            "from": old_p,
                            "to": new_p,
                        })
                    else:
                        boost_steps, _ = self._walk_steps(pos, 2)
                        dest = boost_steps[-1]
                        events.append({
                            "kind": "special",
                            "tile": "curse_self_boost",
                            "at": pos,
                            "to": dest,
                        })
                        pos = dest
                        continue
            break

        return pos, grant_extra

    # ----- actions ---------------------------------------------------
    def act(self, seat: int, action: Dict[str, Any], now: float) -> None:
        if self.result is not None:
            raise IllegalAction("بازی تمام شده است")
        if self.phase != "roll":
            raise IllegalAction("کمی صبر کنید...")
        if seat != self.turn:
            raise IllegalAction("نوبت شما نیست")
        act_type = str(action.get("type") or "")
        if act_type != "roll":
            raise IllegalAction("حرکت نامعتبر")

        dice = self.rng.randint(1, 6)
        start_pos = self.positions[seat]
        steps, bounced = self._walk_steps(start_pos, dice)
        landed = steps[-1]
        events: List[Dict[str, Any]] = []

        final_pos, extra_tile = self._resolve_tile_chain(seat, landed, events)
        self.positions[seat] = final_pos

        bonus_reason: Optional[str] = None
        if final_pos < 100:
            if extra_tile:
                bonus_reason = "extra_roll"
                self.consecutive_sixes = 0
            elif dice == 6 and self.consecutive_sixes < MAX_CONSECUTIVE_SIXES:
                self.consecutive_sixes += 1
                bonus_reason = "six"
            else:
                self.consecutive_sixes = 0

        self.move_seq += 1
        self.last_move = {
            "seq": self.move_seq,
            "seat": seat,
            "dice": dice,
            "from": start_pos,
            "steps": steps,
            "events": events,
            "to": final_pos,
            "bounced": bounced,
            "bonus_reason": bonus_reason,
        }

        if final_pos == 100:
            self.phase = "over"
            self.pause_until = None
            self.result = GameResult(
                winners=[seat],
                draw=False,
                reason="reached_100",
                summary="با رسیدن به سیب ریوک در خانه ۱۰۰ پیروز شد!",
                extra={"map": self.map_id},
            )
            self.bump()
            return

        if bonus_reason is not None:
            self._next_turn = seat
        else:
            self._next_turn = (seat + 1) % self.seats

        dur = min(
            ANIM_MAX_S,
            ANIM_BASE_S + ANIM_PER_STEP_S * len(steps) + ANIM_PER_EVENT_S * len(events),
        )
        self.phase = "animating"
        self.pause_until = now + dur
        self.bump()

    def bot_action(self, seat: int, level: int) -> Dict[str, Any]:
        return {"type": "roll"}

    def forfeit(self, seat: int, now: float, reason: str = "resign") -> None:
        if self.result is not None:
            return
        others = [s for s in range(self.seats) if s != seat]
        # Highest position among remaining seats wins (or all others if tied)
        best = max((self.positions[s] for s in others), default=0)
        winners = [s for s in others if self.positions[s] == best] or others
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
        return {
            "map": self.map_id,
            "map_title": self.map_cfg["title"],
            "theme": self.map_cfg["theme"],
            "phase": self.phase,
            "turn": self.turn if self.phase != "over" else None,
            "positions": list(self.positions),
            "shields": list(self.shields),
            "ladders": [list(pair) for pair in self.map_cfg["ladders"]],
            "snakes": [list(pair) for pair in self.map_cfg["snakes"]],
            "specials": {str(k): v for k, v in self.specials.items()},
            "last_move": self.last_move,
            "move_seq": self.move_seq,
            "can_roll": (seat is not None and self.phase == "roll" and self.turn == seat and self.result is None),
        }


def normalize_snakes(opts: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    raw_mode = opts.get("mode", 2)
    try:
        seats = int(raw_mode)
    except (TypeError, ValueError):
        raise ValueError("تعداد بازیکن نامعتبر است")
    if seats not in (2, 3, 4):
        raise ValueError("مار و پله ۲ تا ۴ نفره است")
    map_id = str(opts.get("map") or DEFAULT_MAP).strip().lower()
    if map_id not in SNAKES_MAPS:
        raise ValueError("نقشه مار و پله نامعتبر است")
    return seats, {"mode": seats, "map": map_id}


def snakes_queue_key(seats: int, options: Dict[str, Any]) -> str:
    return f"snakes:{seats}:{options.get('map', DEFAULT_MAP)}"


def make_snakes(seats: int, options: Dict[str, Any]) -> SnakesEngine:
    return SnakesEngine(seats, options)

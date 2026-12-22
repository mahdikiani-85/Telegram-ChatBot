"""Authoritative 8-Ball Billiards GameEngine (2 players, 4 Death Note maps)."""
from __future__ import annotations

import math
import random
from typing import Any, Callable, Dict, List, Optional, Tuple

from games.base import GameEngine, GameResult, IllegalAction

from .ai import compute_billiards_bot_action
from .maps import BILLIARDS_CUES, BILLIARDS_MAPS, DEFAULT_MAP, get_billiards_map
from .physics import (
    BALL_R,
    POCKET_R,
    POCKETS,
    TABLE_H,
    TABLE_W,
    SimBall,
    find_safe_spot,
    initial_rack,
    is_valid_cue_placement,
    simulate_shot,
)


def _ball_group(bid: int) -> Optional[str]:
    if 1 <= bid <= 7:
        return "solid"
    if 9 <= bid <= 15:
        return "stripe"
    return None


class BilliardsEngine(GameEngine):
    KEY = "billiards"
    TURN_SECONDS = 35.0
    BOT_REPLACEABLE = True
    BOT_THREADED = True

    def __init__(self, seats: int, options: Dict[str, Any], rng: Optional[random.Random] = None):
        if seats != 2:
            raise ValueError("بیلیارد ۲ نفره است")
        super().__init__(seats, options, rng)
        map_id = str(self.options.get("map") or DEFAULT_MAP).strip().lower()
        self.map_cfg = get_billiards_map(map_id)
        self.map_id = self.map_cfg["id"]
        self.options["map"] = self.map_id

        self.balls: List[SimBall] = initial_rack()
        self.potted_order: List[int] = []
        self.groups: List[Optional[str]] = [None, None]
        self.turn: int = 0
        self.phase: str = "break"  # break | aim | ball_in_hand | animating | over
        self.is_break: bool = True
        self.shot_seq: int = 0
        self.last_shot: Optional[Dict[str, Any]] = None
        self.foul_reason: Optional[str] = None
        self.notice: str = "ضربه شروع (بریک) را بزنید!"
        self.pause_until: Optional[float] = None
        self._after_anim_phase: str = "aim"
        self._after_anim_turn: int = 0
        self._pending_result: Optional[GameResult] = None
        self.bot_rng = random.Random(self.rng.random())

    # ----- lifecycle -------------------------------------------------
    def start(self, now: float) -> None:
        self.balls = initial_rack()
        self.potted_order = []
        self.groups = [None, None]
        self.turn = 0
        self.phase = "break"
        self.is_break = True
        self.shot_seq = 0
        self.last_shot = None
        self.foul_reason = None
        self.notice = "ضربه شروع (بریک) را بزنید!"
        self.pause_until = None
        self._after_anim_phase = "aim"
        self._after_anim_turn = 0
        self._pending_result = None
        self.result = None
        self.bump()

    def to_move(self) -> List[int]:
        if self.result is not None or self.phase not in ("break", "aim", "ball_in_hand"):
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
            if self._pending_result is not None:
                self.result = self._pending_result
                self._pending_result = None
                self.phase = "over"
            else:
                self.turn = self._after_anim_turn
                self.phase = self._after_anim_phase
            self.bump()
            return True
        return False

    # ----- helpers ---------------------------------------------------
    def _remaining_of_group(self, group: str) -> int:
        if group == "solid":
            return sum(1 for b in self.balls if not b.potted and 1 <= b.id <= 7)
        if group == "stripe":
            return sum(1 for b in self.balls if not b.potted and 9 <= b.id <= 15)
        return 0

    def _get_ball(self, bid: int) -> SimBall:
        return next(b for b in self.balls if b.id == bid)

    # ----- actions ---------------------------------------------------
    def act(self, seat: int, action: Dict[str, Any], now: float) -> None:
        if self.result is not None:
            raise IllegalAction("بازی تمام شده است")
        if seat != self.turn:
            raise IllegalAction("نوبت شما نیست")
        if self.phase not in ("break", "aim", "ball_in_hand"):
            raise IllegalAction("تا توقف توپ‌ها صبر کنید")

        act_type = str(action.get("type") or "")

        if act_type == "place_cue":
            if self.phase not in ("ball_in_hand", "break"):
                raise IllegalAction("الان امکان جابه‌جایی توپ سفید نیست")
            try:
                cx = float(action.get("x"))
                cy = float(action.get("y"))
            except (TypeError, ValueError):
                raise IllegalAction("مختصات نامعتبر")
            if not (math.isfinite(cx) and math.isfinite(cy)):
                raise IllegalAction("مختصات نامعتبر")
            if not is_valid_cue_placement(self.balls, cx, cy, kitchen_only=(self.phase == "break")):
                raise IllegalAction("این نقطه برای قرار دادن توپ سفید مجاز نیست")
            cue = self._get_ball(0)
            cue.x = round(cx, 2)
            cue.y = round(cy, 2)
            cue.potted = False
            if self.phase == "ball_in_hand":
                self.phase = "aim"
                self.notice = "توپ سفید قرار گرفت · نشانه‌گیری کنید"
            self.bump()
            return

        if act_type != "shoot":
            raise IllegalAction("دستور نامعتبر")

        # Optional combined cue placement in ball_in_hand (handy for mobile & bot)
        if self.phase == "ball_in_hand":
            cue = self._get_ball(0)
            if "cue_x" in action and "cue_y" in action:
                try:
                    cx = float(action["cue_x"])
                    cy = float(action["cue_y"])
                except (TypeError, ValueError):
                    raise IllegalAction("مختصات توپ سفید نامعتبر")
                if not (math.isfinite(cx) and math.isfinite(cy)) or not is_valid_cue_placement(self.balls, cx, cy):
                    raise IllegalAction("محل توپ سفید مجاز نیست")
                cue.x, cue.y, cue.potted = round(cx, 2), round(cy, 2), False
            elif cue.potted or not is_valid_cue_placement(self.balls, cue.x, cue.y):
                cx, cy = find_safe_spot(self.balls, 250.0, TABLE_H / 2.0, ignore_id=0)
                cue.x, cue.y, cue.potted = cx, cy, False

        try:
            angle = float(action.get("angle"))
            power = float(action.get("power"))
            spin_x = float(action.get("spin_x", 0.0))
            spin_y = float(action.get("spin_y", 0.0))
        except (TypeError, ValueError):
            raise IllegalAction("پارامترهای ضربه نامعتبر است")

        if not all(math.isfinite(v) for v in (angle, power, spin_x, spin_y)):
            raise IllegalAction("پارامترهای ضربه نامعتبر است")
        if power < 0.04 or power > 1.05:
            raise IllegalAction("قدرت ضربه باید بین ۵ تا ۱۰۰ درصد باشد")

        # Snapshot pre-shot group status
        was_break = self.is_break
        my_group = self.groups[seat]
        opp = 1 - seat
        needed_8_before = my_group is not None and self._remaining_of_group(my_group) == 0

        sim = simulate_shot(self.balls, angle, power, spin_x, spin_y, record_frames=True)
        self.balls = sim["balls"]
        potted: List[int] = sim["potted"]
        first_hit: Optional[int] = sim["first_hit"]
        rail_after: bool = sim["rail_after_contact"]
        duration: float = sim["duration"]

        # Append non-cue potted balls to potted_order
        for bid in potted:
            if bid != 0 and bid not in self.potted_order:
                self.potted_order.append(bid)

        scratch = 0 in potted
        potted_8 = 8 in potted
        potted_solids = [b for b in potted if 1 <= b <= 7]
        potted_stripes = [b for b in potted if 9 <= b <= 15]
        potted_obj = potted_solids + potted_stripes

        foul: Optional[str] = None
        if scratch:
            foul = "خطای اسکراچ (توپ سفید در پاکت افتاد)"
        elif first_hit is None:
            foul = "خطا: توپ سفید به هیچ توپی برخورد نکرد"
        elif not was_break and my_group is not None:
            hit_grp = _ball_group(first_hit)
            if needed_8_before:
                if first_hit != 8:
                    foul = "خطا: باید ابتدا به توپ ۸ برخورد می‌کرد"
            elif hit_grp != my_group:
                foul = "خطا: اولین برخورد باید با توپ گروه خودتان باشد"
        elif not was_break and my_group is None and first_hit == 8:
            foul = "خطا: روی میز باز نمی‌توان ابتدا به توپ ۸ زد"

        if foul is None and not potted_obj and not potted_8 and not rail_after:
            foul = "خطا: پس از برخورد هیچ توپی به باند یا پاکت نرسید"

        # Handle 8-ball on the break (friendly re-spot!)
        if was_break and potted_8:
            b8 = self._get_ball(8)
            sx, sy = find_safe_spot(self.balls, 725.0, TABLE_H / 2.0, ignore_id=8)
            b8.x, b8.y, b8.potted = sx, sy, False
            if 8 in self.potted_order:
                self.potted_order.remove(8)
            potted_8 = False

        # Re-spot cue ball cleanly if scratched (so it's ready for Ball-in-Hand)
        if scratch:
            cue = self._get_ball(0)
            cx, cy = find_safe_spot(self.balls, 250.0, TABLE_H / 2.0, ignore_id=0)
            cue.x, cue.y, cue.potted = cx, cy, False

        self.is_break = False
        self.foul_reason = foul

        # Check 8-ball win/loss resolution
        pending_res: Optional[GameResult] = None
        if potted_8:
            if needed_8_before and foul is None:
                pending_res = GameResult(
                    winners=[seat],
                    draw=False,
                    reason="eight_ball_win",
                    summary="با پاکت کردن تمیز توپ ۸ برنده مسابقه شد!",
                    extra={"map": self.map_id},
                )
                self.notice = "توپ ۸ با موفقیت پاکت شد!"
            else:
                reason_txt = (
                    "توپ ۸ همراه با خطا پاکت شد!" if needed_8_before else "توپ ۸ پیش از اتمام گروه پاکت شد!"
                )
                pending_res = GameResult(
                    winners=[opp],
                    draw=False,
                    reason="eight_ball_foul",
                    summary=reason_txt,
                    extra={"map": self.map_id},
                )
                self.notice = reason_txt
        else:
            # Assign groups on first clean non-break pot on open table
            if not was_break and foul is None and my_group is None and potted_obj:
                first_obj = potted_obj[0]
                assigned = _ball_group(first_obj)
                if assigned:
                    self.groups[seat] = assigned
                    self.groups[opp] = "stripe" if assigned == "solid" else "solid"
                    my_group = assigned

            # Determine next turn & phase
            if foul is not None:
                self._after_anim_turn = opp
                self._after_anim_phase = "ball_in_hand"
                self.notice = f"{foul} · توپ در دست حریف!"
            else:
                kept_turn = False
                if was_break:
                    kept_turn = len(potted_obj) > 0
                elif my_group == "solid":
                    kept_turn = len(potted_solids) > 0
                elif my_group == "stripe":
                    kept_turn = len(potted_stripes) > 0
                else:
                    kept_turn = len(potted_obj) > 0

                if kept_turn:
                    self._after_anim_turn = seat
                    self._after_anim_phase = "aim"
                    self.notice = "ضربه عالی! نوبت ادامه دارد"
                else:
                    self._after_anim_turn = opp
                    self._after_anim_phase = "aim"
                    self.notice = "نوبت حریف است"

        self.shot_seq += 1
        self.last_shot = {
            "seq": self.shot_seq,
            "seat": seat,
            "angle": round(angle, 4),
            "power": round(max(0.05, min(1.0, power)), 3),
            "spin_x": round(max(-1.0, min(1.0, spin_x)), 2),
            "spin_y": round(max(-1.0, min(1.0, spin_y)), 2),
            "duration": duration,
            "frames": sim["frames"],
            "events": sim["events"],
            "potted": potted,
            "foul": foul,
            "assigned_groups": list(self.groups),
        }

        self._pending_result = pending_res
        self.phase = "animating"
        # Wait for full shot playback (+ small beat) before opening next turn or ending game
        self.pause_until = now + min(MAX_ANIM_PAUSE_S, duration + 0.45)
        self.bump()

    def bot_job(self, seat: int, level: int) -> Callable[[], Dict[str, Any]]:
        snap_balls = [SimBall(b.id, b.x, b.y, 0.0, 0.0, b.potted) for b in self.balls]
        phase = self.phase
        is_break = self.is_break
        group = self.groups[seat]
        seed = self.bot_rng.randrange(1 << 30)

        def _run() -> Dict[str, Any]:
            return compute_billiards_bot_action(
                snap_balls,
                phase=phase,
                is_break=is_break,
                group=group,
                level=level,
                rng=random.Random(seed),
            )

        return _run

    def bot_action(self, seat: int, level: int) -> Dict[str, Any]:
        return self.bot_job(seat, level)()

    def forfeit(self, seat: int, now: float, reason: str = "resign") -> None:
        if self.result is not None:
            return
        opp = 1 - seat
        self.phase = "over"
        self.pause_until = None
        self._pending_result = None
        self.result = GameResult(
            winners=[opp],
            draw=False,
            reason=reason,
            summary="حریف از ادامه بازی بیلیارد انصراف داد",
        )
        self.bump()

    def view(self, seat: Optional[int], now: float) -> Dict[str, Any]:
        return {
            "map": self.map_id,
            "map_title": self.map_cfg["title"],
            "theme": self.map_cfg["theme"],
            "table_w": TABLE_W,
            "table_h": TABLE_H,
            "ball_r": BALL_R,
            "pocket_r": POCKET_R,
            "pockets": [list(p) for p in POCKETS],
            "phase": self.phase,
            "turn": self.turn if self.phase != "over" else None,
            "is_break": self.is_break,
            "groups": list(self.groups),
            "balls": [
                {"id": b.id, "x": round(b.x, 1), "y": round(b.y, 1), "potted": b.potted}
                for b in self.balls
            ],
            "potted_order": list(self.potted_order),
            "shot_seq": self.shot_seq,
            "last_shot": self.last_shot,
            "foul_reason": self.foul_reason,
            "notice": self.notice,
            "can_act": (
                seat is not None
                and seat == self.turn
                and self.phase in ("break", "aim", "ball_in_hand")
                and self.result is None
            ),
            "cue_choices": [c["id"] for c in BILLIARDS_CUES],
        }


MAX_ANIM_PAUSE_S = 9.8


def normalize_billiards(opts: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    map_id = str(opts.get("map") or DEFAULT_MAP).strip().lower()
    if map_id not in BILLIARDS_MAPS:
        raise ValueError("نقشه بیلیارد نامعتبر است")
    return 2, {"map": map_id}


def billiards_queue_key(seats: int, options: Dict[str, Any]) -> str:
    return f"billiards:2:{options.get('map', DEFAULT_MAP)}"


def make_billiards(seats: int, options: Dict[str, Any]) -> BilliardsEngine:
    return BilliardsEngine(seats, options)

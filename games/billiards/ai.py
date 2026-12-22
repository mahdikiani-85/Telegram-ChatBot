"""3-tier geometric & physics-verified Bot AI for 8-Ball Billiards."""
from __future__ import annotations

import math
import random
from typing import Any, Dict, List, Optional, Tuple

from .physics import (
    BALL_R,
    POCKETS,
    TABLE_H,
    TABLE_W,
    SimBall,
    find_safe_spot,
    is_valid_cue_placement,
    simulate_shot,
)


def _segment_clear(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    balls: List[SimBall],
    ignore_ids: set[int],
    clearance: float,
) -> bool:
    vx = x2 - x1
    vy = y2 - y1
    seg_len_sq = vx * vx + vy * vy
    if seg_len_sq < 1e-6:
        return True
    for b in balls:
        if b.potted or b.id in ignore_ids:
            continue
        t = ((b.x - x1) * vx + (b.y - y1) * vy) / seg_len_sq
        if 0.02 < t < 0.98:
            px = x1 + t * vx
            py = y1 + t * vy
            if math.hypot(b.x - px, b.y - py) < clearance:
                return False
    return True


def _target_ids_for(balls: List[SimBall], group: Optional[str]) -> List[int]:
    alive = [b.id for b in balls if not b.potted and b.id != 0]
    if group == "solid":
        mine = [bid for bid in alive if 1 <= bid <= 7]
        return mine if mine else ([8] if 8 in alive else [])
    if group == "stripe":
        mine = [bid for bid in alive if 9 <= bid <= 15]
        return mine if mine else ([8] if 8 in alive else [])
    # Open table: any solid or stripe (avoid 8-ball!)
    return [bid for bid in alive if bid != 8]


def _pick_ball_in_hand_spot(balls: List[SimBall], targets: List[int]) -> Tuple[float, float]:
    """Place cue ball behind the easiest target ball lined directly toward a pocket."""
    best_spot: Optional[Tuple[float, float]] = None
    best_score = -1e9

    by_id = {b.id: b for b in balls}
    for tid in targets:
        tb = by_id.get(tid)
        if not tb or tb.potted:
            continue
        for px, py in POCKETS:
            dx = px - tb.x
            dy = py - tb.y
            d_tp = math.hypot(dx, dy)
            if d_tp < 1.0:
                continue
            ux = dx / d_tp
            uy = dy / d_tp
            for dist_back in (115.0, 175.0, 80.0):
                cx = tb.x - ux * (BALL_R * 2.0 + dist_back)
                cy = tb.y - uy * (BALL_R * 2.0 + dist_back)
                if not is_valid_cue_placement(balls, cx, cy):
                    continue
                if not _segment_clear(tb.x, tb.y, px, py, balls, {0, tid}, BALL_R * 1.92):
                    continue
                if not _segment_clear(cx, cy, tb.x, tb.y, balls, {0, tid}, BALL_R * 1.92):
                    continue
                score = 500.0 - d_tp * 0.5 - dist_back * 0.3
                if score > best_score:
                    best_score = score
                    best_spot = (round(cx, 1), round(cy, 1))

    if best_spot:
        return best_spot
    return find_safe_spot(balls, 250.0, TABLE_H / 2.0, ignore_id=0)


def compute_billiards_bot_action(
    balls_snapshot: List[SimBall],
    *,
    phase: str,
    is_break: bool,
    group: Optional[str],
    level: int,
    rng: random.Random,
) -> Dict[str, Any]:
    """Compute a complete legal shot (or break/placement) on an immutable ball snapshot."""
    balls = [SimBall(b.id, b.x, b.y, 0.0, 0.0, b.potted) for b in balls_snapshot]
    targets = _target_ids_for(balls, group)

    # Break shot: aim near apex ball (slightly offset for crisp scatter)
    if is_break or phase == "break":
        angle = rng.uniform(-0.045, 0.045)
        power = rng.uniform(0.86, 0.98) if level >= 2 else rng.uniform(0.72, 0.92)
        return {
            "type": "shoot",
            "angle": round(angle, 4),
            "power": round(power, 3),
            "spin_x": 0.0,
            "spin_y": 0.15,
        }

    # Handle Ball-in-Hand: compute ideal cue placement and include it in shoot action
    cue = next(b for b in balls if b.id == 0)
    cue_override: Optional[Tuple[float, float]] = None
    if phase == "ball_in_hand" or cue.potted:
        cx, cy = _pick_ball_in_hand_spot(balls, targets)
        cue.x, cue.y, cue.potted = cx, cy, False
        cue_override = (cx, cy)

    candidates: List[Tuple[float, float, float, int]] = []  # (heuristic, angle, power, target_id)
    by_id = {b.id: b for b in balls}

    for tid in targets:
        tb = by_id.get(tid)
        if not tb or tb.potted:
            continue
        for px, py in POCKETS:
            dx = px - tb.x
            dy = py - tb.y
            d_tp = math.hypot(dx, dy)
            if d_tp < 1.0:
                continue
            ux = dx / d_tp
            uy = dy / d_tp
            # Ghost ball point
            gx = tb.x - ux * (BALL_R * 2.0)
            gy = tb.y - uy * (BALL_R * 2.0)
            if gx < BALL_R or gx > TABLE_W - BALL_R or gy < BALL_R or gy > TABLE_H - BALL_R:
                continue

            cgx = gx - cue.x
            cgy = gy - cue.y
            d_cg = math.hypot(cgx, cgy)
            if d_cg < 2.0:
                continue
            cux = cgx / d_cg
            cuy = cgy / d_cg

            # Cut cosine (1.0 = dead straight, 0.0 = 90 deg)
            cut_cos = cux * ux + cuy * uy
            if cut_cos < 0.22:
                continue

            clear_cue = _segment_clear(cue.x, cue.y, gx, gy, balls, {0, tid}, BALL_R * 1.95)
            clear_obj = _segment_clear(tb.x, tb.y, px, py, balls, {0, tid}, BALL_R * 1.95)
            if not clear_cue or not clear_obj:
                continue

            angle = math.atan2(cgy, cgx)
            # Tune power to distance & cut sharpness
            raw_power = 0.32 + (d_cg + d_tp) / 1450.0 + (1.0 - cut_cos) * 0.25
            power = max(0.32, min(0.88, raw_power))
            score = cut_cos * 140.0 - (d_cg + d_tp) * 0.14
            candidates.append((score, angle, power, tid))

    candidates.sort(key=lambda item: item[0], reverse=True)

    chosen_angle = 0.0
    chosen_power = 0.55

    if candidates:
        # Level 3 verifies top 5 shots with actual physics to avoid scratches & 8-ball fouls!
        if level >= 3:
            best_sim_score = -1e9
            for h_score, ang, pwr, tid in candidates[:5]:
                res = simulate_shot(balls, ang, pwr, 0.0, 0.0, record_frames=False)
                potted = res["potted"]
                s_score = h_score
                if 0 in potted:
                    s_score -= 500.0
                if 8 in potted and tid != 8:
                    s_score -= 900.0
                if tid in potted:
                    s_score += 220.0
                if res["first_hit"] != tid:
                    s_score -= 150.0
                if s_score > best_sim_score:
                    best_sim_score = s_score
                    chosen_angle, chosen_power = ang, pwr
        else:
            pick_idx = 0 if (level == 2 or len(candidates) == 1) else rng.randrange(min(3, len(candidates)))
            _, chosen_angle, chosen_power, _ = candidates[pick_idx]
    elif targets:
        # Fallback: direct hit at closest legal target ball to avoid foul
        closest = min(
            (by_id[tid] for tid in targets if tid in by_id and not by_id[tid].potted),
            key=lambda b: math.hypot(b.x - cue.x, b.y - cue.y),
        )
        chosen_angle = math.atan2(closest.y - cue.y, closest.x - cue.x)
        chosen_power = 0.58
    else:
        chosen_angle = rng.uniform(-math.pi, math.pi)
        chosen_power = 0.55

    # Skill-calibrated human angular & power noise
    sigma_ang = {1: 0.075, 2: 0.026, 3: 0.004}.get(level, 0.026)
    sigma_pwr = {1: 0.10, 2: 0.04, 3: 0.015}.get(level, 0.04)
    final_angle = chosen_angle + rng.gauss(0.0, sigma_ang)
    final_power = max(0.18, min(0.96, chosen_power + rng.gauss(0.0, sigma_pwr)))

    act: Dict[str, Any] = {
        "type": "shoot",
        "angle": round(final_angle, 5),
        "power": round(final_power, 3),
        "spin_x": 0.0,
        "spin_y": 0.0,
    }
    if cue_override is not None:
        act["cue_x"] = cue_override[0]
        act["cue_y"] = cue_override[1]
    return act

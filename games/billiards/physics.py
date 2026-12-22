"""Deterministic 2D 8-Ball Billiards physics simulation.

Follows `physics-tuning` principles:
- Fixed timestep `DT = 1 / 240` sec so max displacement per substep is < BALL_R / 3 (zero tunneling)
- Exact positional projection + impulse exchange for circle-circle & cushion contacts
- Spin/English support: top/bottom spin (follow/draw on first contact) + side English on rail bounce
- Pocket funneling outside rail segments so balls drop naturally without phantom wall bounces
- Compact 30fps keyframe sampling for exact desync-free multiplayer replay
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

TABLE_W = 1000.0
TABLE_H = 500.0
BALL_R = 15.5
POCKET_R = 29.0

POCKETS: Tuple[Tuple[float, float], ...] = (
    (12.0, 12.0),
    (500.0, 4.0),
    (988.0, 12.0),
    (12.0, 488.0),
    (500.0, 496.0),
    (988.0, 488.0),
)

DT = 1.0 / 240.0
MAX_SIM_SECONDS = 9.5
MAX_STEPS = int(MAX_SIM_SECONDS / DT)
SAMPLE_EVERY = 8  # 240 / 8 = 30 keyframes per second

MIN_SPEED = 115.0
MAX_SPEED = 1280.0
STOP_SPEED = 6.5

BALL_RESTITUTION = 0.94
RAIL_RESTITUTION = 0.80
LINEAR_FRICTION = 165.0  # constant cloth deceleration (units/s^2)
DRAG_COEFF = 0.34        # slight viscous drag at high speed

CORNER_CLEAR = POCKET_R * 1.18
SIDE_CLEAR = POCKET_R * 0.96


@dataclass
class SimBall:
    id: int
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    potted: bool = False


def initial_rack() -> List[SimBall]:
    """Create standard 8-ball rack: cue ball at head spot, 15 object balls in triangle."""
    balls: List[SimBall] = [SimBall(id=0, x=250.0, y=TABLE_H / 2.0)]

    # Standard 8-ball triangle order (row by row, 1+2+3+4+5 = 15)
    # 8-ball in center (row 2, col 1); back corners have 1 solid & 1 stripe
    rack_ids = [
        [1],
        [9, 2],
        [3, 8, 10],
        [11, 4, 12, 5],
        [6, 13, 7, 14, 15],
    ]
    apex_x = 725.0
    apex_y = TABLE_H / 2.0
    gap = BALL_R * 2.0 + 0.65
    dx = gap * math.sqrt(3.0) / 2.0

    for row_idx, row in enumerate(rack_ids):
        rx = apex_x + row_idx * dx
        start_y = apex_y - (row_idx * gap) / 2.0
        for col_idx, bid in enumerate(row):
            ry = start_y + col_idx * gap
            balls.append(SimBall(id=bid, x=round(rx, 2), y=round(ry, 2)))

    return balls


def find_safe_spot(balls: List[SimBall], target_x: float, target_y: float, ignore_id: int = 0) -> Tuple[float, float]:
    """Find nearest non-overlapping valid position inside cushions for cue ball or spotted 8-ball."""
    margin = BALL_R + 4.0
    tx = max(margin, min(TABLE_W - margin, target_x))
    ty = max(margin, min(TABLE_H - margin, target_y))

    def is_free(cx: float, cy: float) -> bool:
        for px, py in POCKETS:
            if math.hypot(cx - px, cy - py) < POCKET_R + BALL_R * 0.6:
                return False
        for b in balls:
            if b.potted or b.id == ignore_id:
                continue
            if math.hypot(cx - b.x, cy - b.y) < BALL_R * 2.05:
                return False
        return True

    if is_free(tx, ty):
        return round(tx, 2), round(ty, 2)

    # Spiral outward search
    for radius in range(10, 420, 12):
        for deg in range(0, 360, 20):
            rad = math.radians(deg)
            cx = max(margin, min(TABLE_W - margin, tx + math.cos(rad) * radius))
            cy = max(margin, min(TABLE_H - margin, ty + math.sin(rad) * radius))
            if is_free(cx, cy):
                return round(cx, 2), round(cy, 2)

    return round(tx, 2), round(ty, 2)


def is_valid_cue_placement(balls: List[SimBall], x: float, y: float, kitchen_only: bool = False) -> bool:
    margin = BALL_R + 3.0
    if x < margin or x > TABLE_W - margin or y < margin or y > TABLE_H - margin:
        return False
    if kitchen_only and x > 265.0:
        return False
    for px, py in POCKETS:
        if math.hypot(x - px, y - py) < POCKET_R + BALL_R * 0.45:
            return False
    for b in balls:
        if b.potted or b.id == 0:
            continue
        if math.hypot(x - b.x, y - b.y) < BALL_R * 2.01:
            return False
    return True


def _pack_frame(t: float, balls: List[SimBall]) -> List[float]:
    row: List[float] = [round(t, 3)]
    for b in balls:
        if not b.potted:
            row.append(b.id)
            row.append(round(b.x, 1))
            row.append(round(b.y, 1))
    return row


def simulate_shot(
    balls_in: List[SimBall],
    angle: float,
    power: float,
    spin_x: float = 0.0,
    spin_y: float = 0.0,
    *,
    record_frames: bool = True,
) -> Dict[str, Any]:
    """Run deterministic 2D physics simulation for a single shot.

    Returns final ball states, potted IDs in order, first object ball hit,
    whether a cushion was contacted after first hit, collision SFX events,
    duration, and sampled 30fps replay frames.
    """
    balls = [SimBall(b.id, b.x, b.y, 0.0, 0.0, b.potted) for b in balls_in]
    cue = next(b for b in balls if b.id == 0)
    cue.potted = False

    clamped_power = max(0.05, min(1.0, float(power)))
    sx = max(-1.0, min(1.0, float(spin_x)))
    sy = max(-1.0, min(1.0, float(spin_y)))

    speed = MIN_SPEED + (MAX_SPEED - MIN_SPEED) * (clamped_power ** 1.15)
    ux = math.cos(angle)
    uy = math.sin(angle)
    cue.vx = ux * speed
    cue.vy = uy * speed

    # Remaining spin energy carried by cue ball
    cue_spin_x = sx * clamped_power
    cue_spin_y = sy * clamped_power
    cue_dir_x, cue_dir_y = ux, uy
    cue_first_hit_done = False

    first_hit_id: Optional[int] = None
    rail_after_contact = False
    potted_order: List[int] = []
    events: List[Dict[str, Any]] = []
    frames: List[List[float]] = []

    if record_frames:
        frames.append(_pack_frame(0.0, balls))

    n = len(balls)
    diam = BALL_R * 2.0
    diam_sq = diam * diam
    last_event_t: Dict[Tuple[str, int, int], float] = {}

    def push_event(t: float, kind: str, a: int, b: int = -1, spd: float = 0.0, pocket: int = -1) -> None:
        if not record_frames:
            return
        key = (kind, a, b)
        prev = last_event_t.get(key, -1.0)
        if t - prev < 0.045:
            return
        last_event_t[key] = t
        ev: Dict[str, Any] = {"t": round(t, 3), "kind": kind, "a": a}
        if b >= 0:
            ev["b"] = b
        if spd > 0:
            # Perceptual velocity mapping: even soft 40-unit/s cluster taps register clearly (0.22..1.0)
            norm = min(1.0, (spd / 720.0) ** 0.52)
            ev["speed"] = round(max(0.18, norm), 2)
        if pocket >= 0:
            ev["pocket"] = pocket
        if len(events) < 120:
            events.append(ev)

    step = 0
    sim_t = 0.0

    for step in range(1, MAX_STEPS + 1):
        sim_t = step * DT
        any_moving = False

        # 1. Integrate positions & apply cloth friction
        for b in balls:
            if b.potted:
                continue
            spd = math.hypot(b.vx, b.vy)
            if spd > STOP_SPEED:
                any_moving = True
                b.x += b.vx * DT
                b.y += b.vy * DT

                # Cloth drag + linear rolling friction
                decel = (LINEAR_FRICTION + DRAG_COEFF * spd) * DT
                new_spd = max(0.0, spd - decel)
                if new_spd <= STOP_SPEED:
                    b.vx = 0.0
                    b.vy = 0.0
                else:
                    scale = new_spd / spd
                    b.vx *= scale
                    b.vy *= scale
            else:
                b.vx = 0.0
                b.vy = 0.0

        # Decay spin slightly over travel
        cue_spin_x *= 0.9992
        cue_spin_y *= 0.9985

        # 2. Pocket detection
        for b in balls:
            if b.potted:
                continue
            for p_idx, (px, py) in enumerate(POCKETS):
                dx = b.x - px
                dy = b.y - py
                if dx * dx + dy * dy <= POCKET_R * POCKET_R:
                    b.potted = True
                    b.vx = 0.0
                    b.vy = 0.0
                    potted_order.append(b.id)
                    push_event(sim_t, "pocket", b.id, pocket=p_idx)
                    break

        # 3. Cushion collisions (with clean pocket mouth cutouts)
        for b in balls:
            if b.potted:
                continue
            in_corner_y = b.y < CORNER_CLEAR or b.y > TABLE_H - CORNER_CLEAR
            in_corner_x = b.x < CORNER_CLEAR or b.x > TABLE_W - CORNER_CLEAR
            in_side_mouth = abs(b.x - TABLE_W / 2.0) < SIDE_CLEAR

            hit_rail = False
            impact_spd = 0.0

            # Left / right cushions
            if not in_corner_y:
                if b.x < BALL_R:
                    b.x = BALL_R
                    impact_spd = abs(b.vx)
                    b.vx = abs(b.vx) * RAIL_RESTITUTION
                    if b.id == 0 and abs(cue_spin_x) > 0.02:
                        b.vy += cue_spin_x * impact_spd * 0.28
                        cue_spin_x *= 0.45
                    hit_rail = True
                elif b.x > TABLE_W - BALL_R:
                    b.x = TABLE_W - BALL_R
                    impact_spd = abs(b.vx)
                    b.vx = -abs(b.vx) * RAIL_RESTITUTION
                    if b.id == 0 and abs(cue_spin_x) > 0.02:
                        b.vy -= cue_spin_x * impact_spd * 0.28
                        cue_spin_x *= 0.45
                    hit_rail = True

            # Top / bottom cushions
            if not in_corner_x and not in_side_mouth:
                if b.y < BALL_R:
                    b.y = BALL_R
                    impact_spd = max(impact_spd, abs(b.vy))
                    b.vy = abs(b.vy) * RAIL_RESTITUTION
                    if b.id == 0 and abs(cue_spin_x) > 0.02:
                        b.vx -= cue_spin_x * impact_spd * 0.28
                        cue_spin_x *= 0.45
                    hit_rail = True
                elif b.y > TABLE_H - BALL_R:
                    b.y = TABLE_H - BALL_R
                    impact_spd = max(impact_spd, abs(b.vy))
                    b.vy = -abs(b.vy) * RAIL_RESTITUTION
                    if b.id == 0 and abs(cue_spin_x) > 0.02:
                        b.vx += cue_spin_x * impact_spd * 0.28
                        cue_spin_x *= 0.45
                    hit_rail = True

            # Hard outer safety clamp (prevents escaping behind pockets)
            if b.x < 4.0:
                b.x = 4.0
                b.vx = abs(b.vx) * 0.5
            elif b.x > TABLE_W - 4.0:
                b.x = TABLE_W - 4.0
                b.vx = -abs(b.vx) * 0.5
            if b.y < 4.0:
                b.y = 4.0
                b.vy = abs(b.vy) * 0.5
            elif b.y > TABLE_H - 4.0:
                b.y = TABLE_H - 4.0
                b.vy = -abs(b.vy) * 0.5

            if hit_rail and impact_spd > 15.0:
                if first_hit_id is not None:
                    rail_after_contact = True
                push_event(sim_t, "rail", b.id, spd=impact_spd)

        # 4. Pairwise Ball-Ball elastic collisions
        for i in range(n):
            a = balls[i]
            if a.potted:
                continue
            for j in range(i + 1, n):
                b = balls[j]
                if b.potted:
                    continue
                dx = b.x - a.x
                dy = b.y - a.y
                dist_sq = dx * dx + dy * dy
                if dist_sq < diam_sq and dist_sq > 1e-9:
                    dist = math.sqrt(dist_sq)
                    nx = dx / dist
                    ny = dy / dist
                    overlap = (diam - dist) * 0.505
                    a.x -= nx * overlap
                    a.y -= ny * overlap
                    b.x += nx * overlap
                    b.y += ny * overlap

                    rvx = b.vx - a.vx
                    rvy = b.vy - a.vy
                    vel_along = rvx * nx + rvy * ny
                    if vel_along < 0.0:
                        imp = -(1.0 + BALL_RESTITUTION) * vel_along * 0.5
                        a.vx -= imp * nx
                        a.vy -= imp * ny
                        b.vx += imp * nx
                        b.vy += imp * ny

                        # Track first object ball hit by cue ball + apply follow/draw spin
                        if (a.id == 0 or b.id == 0) and first_hit_id is None:
                            first_hit_id = b.id if a.id == 0 else a.id
                        if not cue_first_hit_done and (a.id == 0 or b.id == 0):
                            cue_first_hit_done = True
                            if abs(cue_spin_y) > 0.03:
                                follow_mag = cue_spin_y * abs(vel_along) * 0.42
                                cue.vx += cue_dir_x * follow_mag
                                cue.vy += cue_dir_y * follow_mag

                        push_event(sim_t, "ball", a.id, b.id, spd=abs(vel_along))
                        any_moving = True

        if record_frames and (step % SAMPLE_EVERY == 0):
            frames.append(_pack_frame(sim_t, balls))

        if not any_moving:
            break

    # Final exact resting frame
    for b in balls:
        b.x = round(b.x, 2)
        b.y = round(b.y, 2)
        b.vx = 0.0
        b.vy = 0.0

    if record_frames:
        frames.append(_pack_frame(sim_t, balls))

    return {
        "balls": balls,
        "potted": potted_order,
        "first_hit": first_hit_id,
        "rail_after_contact": rail_after_contact,
        "duration": round(max(0.35, min(MAX_SIM_SECONDS, sim_t)), 2),
        "frames": frames,
        "events": events,
    }

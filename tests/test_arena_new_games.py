"""Comprehensive tests for Billiards, Ludo, and Snakes & Ladders Arena games."""
from __future__ import annotations

import math
import random
import pytest

from games import CATALOG, SPECS
from games.base import IllegalAction
from games.billiards import BILLIARDS_MAPS, BilliardsEngine, make_billiards, normalize_billiards
from games.billiards.physics import (
    BALL_R,
    POCKETS,
    TABLE_H,
    TABLE_W,
    SimBall,
    initial_rack,
    is_valid_cue_placement,
    simulate_shot,
)
from games.ludo import LUDO_MAPS, LudoEngine, make_ludo, normalize_ludo
from games.snakes import SNAKES_MAPS, SnakesEngine, make_snakes, normalize_snakes


# =====================================================================
# Registry & Catalog checks
# =====================================================================

def test_new_games_registered_in_specs_and_catalog():
    for key in ("billiards", "ludo", "snakes"):
        assert key in SPECS
        entry = next((c for c in CATALOG if c["key"] == key), None)
        assert entry is not None
        assert entry.get("maps"), f"{key} must expose selectable maps"


# =====================================================================
# Snakes & Ladders
# =====================================================================

def test_snakes_maps_invariants():
    for mid, cfg in SNAKES_MAPS.items():
        ladder_starts = {a for a, _ in cfg["ladders"]}
        snake_heads = {a for a, _ in cfg["snakes"]}
        specials = set(cfg["specials"].keys())

        assert ladder_starts.isdisjoint(snake_heads), f"{mid}: ladder/snake overlap"
        assert ladder_starts.isdisjoint(specials), f"{mid}: ladder/special overlap"
        assert snake_heads.isdisjoint(specials), f"{mid}: snake/special overlap"

        for a, b in cfg["ladders"]:
            assert 1 < a < b < 100
        for h, t in cfg["snakes"]:
            assert 1 <= t < h < 100
        for s_cell in specials:
            assert 2 <= s_cell <= 99


def test_snakes_shield_blocks_snake_and_bounce_at_100():
    eng = SnakesEngine(2, {"mode": 2, "map": "checker"}, rng=random.Random(42))
    eng.start(0.0)

    # Give seat 0 a shield and position right before snake at 27
    eng.positions[0] = 24
    eng.shields[0] = True
    eng.rng.randint = lambda a, b: 3  # lands on 27 (snake 27 -> 5)
    eng.act(0, {"type": "roll"}, 1.0)

    assert eng.positions[0] == 27  # Shield blocked snake!
    assert eng.shields[0] is False
    assert any(ev["kind"] == "shield_block" for ev in eng.last_move["events"])

    # Advance tick to next player's turn, test bounce-back at 100
    assert eng.tick(10.0) is True
    assert eng.turn == 1
    eng.positions[1] = 98
    eng.rng.randint = lambda a, b: 5  # 98 -> 99 -> 100 -> 99 -> 98 -> 97 (snake 97->78!)
    eng.act(1, {"type": "roll"}, 11.0)
    assert eng.last_move["bounced"] is True
    assert eng.last_move["steps"] == [99, 100, 99, 98, 97]
    assert eng.positions[1] == 78  # bounced onto snake 97 -> 78


def test_snakes_special_tiles_and_full_game_completion():
    for map_id in SNAKES_MAPS:
        seats, opts = normalize_snakes({"mode": 3, "map": map_id})
        eng = make_snakes(seats, opts)
        eng.rng = random.Random(100 + len(map_id))
        t = 0.0
        eng.start(t)

        steps = 0
        while eng.result is None and steps < 500:
            if eng.phase == "animating":
                t = (eng.next_wake() or t) + 0.01
                eng.tick(t)
                continue
            turn = eng.to_move()[0]
            eng.act(turn, eng.bot_action(turn, 2), t)
            steps += 1
            t += 0.1

        assert eng.result is not None
        assert len(eng.result.winners) == 1
        assert eng.positions[eng.result.winners[0]] == 100


# =====================================================================
# Ludo
# =====================================================================

def test_ludo_all_maps_normalize_and_complete():
    for map_id in LUDO_MAPS:
        for seat_cnt in (2, 3, 4):
            seats, opts = normalize_ludo({"mode": seat_cnt, "map": map_id})
            assert seats == seat_cnt
            eng = make_ludo(seats, opts)
            eng.rng = random.Random(77 + seat_cnt)
            eng.bot_rng = random.Random(99 + seat_cnt)
            t = 0.0
            eng.start(t)

            moves = 0
            while eng.result is None and moves < 2500:
                if eng.phase == "animating":
                    t = (eng.next_wake() or t) + 0.01
                    eng.tick(t)
                    continue
                turn = eng.to_move()[0]
                act = eng.bot_action(turn, (turn % 3) + 1)
                eng.act(turn, act, t)
                moves += 1
                t += 0.1

            assert eng.result is not None, f"Ludo {map_id}/{seat_cnt}P did not finish"
            winner = eng.result.winners[0]
            assert all(p == eng.finish_prog for p in eng.pawns[winner])


def test_ludo_three_sixes_forfeit_and_capture_bonus():
    eng = LudoEngine(2, {"mode": 2, "map": "classic"}, rng=random.Random(1))
    eng.start(0.0)

    # Three consecutive 6s burns the 3rd roll
    eng.rng.randint = lambda a, b: 6
    eng.act(0, {"type": "roll"}, 1.0)
    eng.act(0, {"type": "move", "pawn": 0}, 1.5)
    eng.tick(5.0)
    assert eng.turn == 0
    eng.act(0, {"type": "roll"}, 6.0)
    eng.act(0, {"type": "move", "pawn": 0}, 6.5)
    eng.tick(10.0)
    assert eng.turn == 0
    eng.act(0, {"type": "roll"}, 11.0)
    assert eng.last_event["type"] == "three_sixes"
    eng.tick(15.0)
    assert eng.turn == 1

    # Capture on non-safe track square returns rival pawn to base and grants bonus turn
    eng.pawns[1][0] = 2  # global idx = (26 + 2) % 52 = 28 (non-safe)
    eng.pawns[0][0] = 25  # global idx = 25; rolling 3 lands on 28!
    eng.turn = 0
    eng.phase = "roll"
    eng.consecutive_sixes = 0
    eng.rng.randint = lambda a, b: 3
    eng.act(0, {"type": "roll"}, 20.0)
    eng.act(0, {"type": "move", "pawn": 0}, 20.5)
    assert eng.pawns[1][0] == -1
    assert eng.last_event["bonus_reason"] == "capture"
    eng.tick(25.0)
    assert eng.turn == 0


def test_ludo_graveyard_special_tiles():
    eng = LudoEngine(2, {"mode": 2, "map": "graveyard"}, rng=random.Random(5))
    eng.start(0.0)
    # Seat 0 offset 0 -> prog 7 is a portal (+6 -> prog 13)
    eng.pawns[0][0] = 4
    eng.rng.randint = lambda a, b: 3
    eng.act(0, {"type": "roll"}, 1.0)
    eng.act(0, {"type": "move", "pawn": 0}, 1.5)
    assert eng.last_event["special"]["kind"] == "portal"
    assert eng.pawns[0][0] == 13


# =====================================================================
# 8-Ball Billiards
# =====================================================================

def test_billiards_physics_no_tunneling_and_spin_effect():
    rack = initial_rack()
    assert len(rack) == 16
    # Max power break should stay within table bounds (no ball tunneling out)
    res = simulate_shot(rack, angle=0.01, power=1.0, spin_x=0.0, spin_y=0.0)
    for b in res["balls"]:
        if not b.potted:
            assert 0.0 <= b.x <= TABLE_W
            assert 0.0 <= b.y <= TABLE_H
    assert res["first_hit"] == 1
    assert len(res["frames"]) >= 2

    # Follow vs Draw spin should produce distinct resting cue ball X positions on straight hit
    setup = [
        SimBall(0, 300.0, 250.0),
        SimBall(1, 500.0, 250.0),
    ]
    res_follow = simulate_shot(setup, angle=0.0, power=0.55, spin_y=1.0, record_frames=False)
    res_draw = simulate_shot(setup, angle=0.0, power=0.55, spin_y=-1.0, record_frames=False)
    cue_follow = next(b for b in res_follow["balls"] if b.id == 0)
    cue_draw = next(b for b in res_draw["balls"] if b.id == 0)
    assert cue_follow.x > cue_draw.x + 25.0


def test_billiards_rules_scratch_bih_and_8ball_win_loss():
    for map_id in BILLIARDS_MAPS:
        seats, opts = normalize_billiards({"map": map_id})
        assert seats == 2
        eng = make_billiards(seats, opts)
        assert eng.map_id == map_id

    # Scratch produces Ball-in-Hand for opponent
    eng = BilliardsEngine(2, {"map": "kira"}, rng=random.Random(10))
    eng.start(0.0)
    eng.is_break = False
    eng.phase = "aim"
    # Aim cue ball directly into top-left corner pocket (12, 12)
    eng.balls = [SimBall(0, 120.0, 120.0), SimBall(1, 600.0, 250.0), SimBall(8, 800.0, 250.0)]
    ang = math.atan2(12.0 - 120.0, 12.0 - 120.0)
    eng.act(0, {"type": "shoot", "angle": ang, "power": 0.5}, 1.0)
    assert eng.foul_reason is not None
    eng.tick(20.0)
    assert eng.turn == 1
    assert eng.phase == "ball_in_hand"

    # Place cue cleanly and pocket 8-ball when group cleared -> WIN!
    eng.groups = ["solid", "stripe"]
    # Seat 1 has no stripes left -> only 8-ball remains
    eng.balls = [SimBall(0, 250.0, 250.0), SimBall(1, 200.0, 400.0), SimBall(8, 880.0, 120.0)]
    px, py = POCKETS[2]  # top-right (988, 12)
    dx, dy = px - 880.0, py - 120.0
    d = math.hypot(dx, dy)
    # Place cue ball straight behind 8-ball toward top-right pocket
    cx = 880.0 - (dx / d) * 90.0
    cy = 120.0 - (dy / d) * 90.0
    assert is_valid_cue_placement(eng.balls, cx, cy)
    eng.act(1, {"type": "place_cue", "x": cx, "y": cy}, 21.0)
    assert eng.phase == "aim"

    shot_ang = math.atan2(120.0 - cy, 880.0 - cx)
    eng.act(1, {"type": "shoot", "angle": shot_ang, "power": 0.6}, 22.0)
    eng.tick(40.0)
    assert eng.result is not None
    assert eng.result.winners == [1]
    assert eng.result.reason == "eight_ball_win"


def test_billiards_bot_plays_legally():
    eng = BilliardsEngine(2, {"map": "shinigami"}, rng=random.Random(123))
    eng.start(0.0)
    t = 0.0
    for _ in range(8):
        if eng.result is not None:
            break
        if eng.phase == "animating":
            t = (eng.next_wake() or t) + 0.05
            eng.tick(t)
            continue
        seat = eng.to_move()[0]
        act = eng.bot_job(seat, 3 if seat == 0 else 2)()
        eng.act(seat, act, t)
        t += 0.1
    assert eng.shot_seq >= 2


def test_billiards_rejects_bad_actions():
    eng = BilliardsEngine(2, {"map": "detective"})
    eng.start(0.0)
    with pytest.raises(IllegalAction):
        eng.act(1, {"type": "shoot", "angle": 0.0, "power": 0.5}, 1.0)
    with pytest.raises(IllegalAction):
        eng.act(0, {"type": "shoot", "angle": float("nan"), "power": 0.5}, 1.0)
    with pytest.raises(IllegalAction):
        eng.act(0, {"type": "shoot", "angle": 0.0, "power": 5.0}, 1.0)

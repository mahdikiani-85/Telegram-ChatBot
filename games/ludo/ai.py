"""3-tier tactical AI for Death Note Ludo."""
from __future__ import annotations

import random
from typing import TYPE_CHECKING, Dict, List

if TYPE_CHECKING:
    from .engine import LudoEngine


def _threat_count(engine: "LudoEngine", seat: int, track_idx: int) -> int:
    """Count enemy pawns 1..6 steps behind `track_idx` on the shared track."""
    if track_idx in engine.safe_set:
        return 0
    threats = 0
    tlen = engine.track_len
    for other in range(engine.seats):
        if other == seat:
            continue
        off = engine.start_offsets[other]
        for p in engine.pawns[other]:
            if 0 <= p < engine.home_entry_prog:
                other_idx = (off + p) % tlen
                dist = (track_idx - other_idx) % tlen
                if 1 <= dist <= 6:
                    # Only threatens if moving dist wouldn't push enemy past their home turn-in
                    if p + dist < engine.home_entry_prog:
                        threats += 1
    return threats


def choose_ludo_pawn(engine: "LudoEngine", seat: int, level: int, rng: random.Random) -> int:
    legal = engine.legal_pawns(seat)
    if not legal:
        return 0
    if len(legal) == 1:
        return legal[0]

    dice = engine.dice or 1
    tlen = engine.track_len
    finish_prog = engine.finish_prog
    my_off = engine.start_offsets[seat]

    if level <= 1:
        # Easy: prefers exiting base or finishing, otherwise mostly random
        for idx in legal:
            cur = engine.pawns[seat][idx]
            if cur == -1 or cur + dice == finish_prog:
                return idx
        return rng.choice(legal)

    best_pawn = legal[0]
    best_score = -1e9

    for idx in legal:
        cur = engine.pawns[seat][idx]
        nxt = 0 if cur == -1 else cur + dice
        score = 0.0

        # Reaching home crown
        if nxt == finish_prog:
            score += 110.0

        # Entering private home lane (safe forever!)
        if cur < engine.home_entry_prog <= nxt < finish_prog:
            score += 62.0

        # Exiting base on a 6
        if cur == -1:
            score += 52.0

        # Shared track analysis
        if 0 <= nxt < engine.home_entry_prog:
            dest_idx = (my_off + nxt) % tlen
            # Simulate special tile jump
            spec = engine.special_tiles.get(dest_idx)
            if spec:
                kind = spec["kind"]
                if kind == "portal":
                    score += 36.0
                elif kind == "boost":
                    score += 22.0
                elif kind == "trap":
                    score -= 28.0
                nxt_eff = max(0, min(engine.home_entry_prog - 1, nxt + int(spec.get("delta", 0))))
                dest_idx = (my_off + nxt_eff) % tlen
            else:
                nxt_eff = nxt

            # Capture check
            captures = 0
            if dest_idx not in engine.safe_set:
                for other in range(engine.seats):
                    if other == seat:
                        continue
                    o_off = engine.start_offsets[other]
                    for op in engine.pawns[other]:
                        if 0 <= op < engine.home_entry_prog and (o_off + op) % tlen == dest_idx:
                            captures += 1
                if captures > 0:
                    score += 88.0 * captures

            # Landing on safe star
            if dest_idx in engine.safe_set:
                score += 24.0

            # Progress value
            score += nxt_eff * 0.45

            if level >= 3:
                # Threat awareness: reward escaping danger, penalize walking into danger
                if 0 <= cur < engine.home_entry_prog:
                    cur_idx = (my_off + cur) % tlen
                    cur_threats = _threat_count(engine, seat, cur_idx)
                    if cur_threats > 0:
                        score += 32.0 * cur_threats + cur * 0.35
                    if cur_idx in engine.safe_set and captures == 0:
                        # Reluctant to leave safe star if danger awaits
                        score -= 10.0
                new_threats = _threat_count(engine, seat, dest_idx)
                if new_threats > 0:
                    score -= (28.0 + nxt_eff * 0.35) * new_threats
        else:
            # Inside home lane progress
            score += nxt * 0.6

        # Tiny deterministic tie-breaker jitter for medium level
        if level == 2:
            score += rng.uniform(-6.0, 6.0)
        else:
            score += rng.uniform(-0.8, 0.8)

        if score > best_score:
            best_score = score
            best_pawn = idx

    return best_pawn

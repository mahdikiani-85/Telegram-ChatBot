"""Hokm bots (levels 1..3).

Bots only use information the seat legitimately knows: its own hand, the
trump suit, the current trick and the cards already played this hand
(completed tricks are public). Never the other hands or the stock.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

from .cards import RANKS, SUITS, beats, build_deck, legal_moves, rank, trick_winner

HIGH_WEIGHT = {"A": 4.0, "K": 3.0, "Q": 2.0, "J": 1.0, "T": 0.5}


# ----- trump choice ----------------------------------------------------
def suit_strength(cards: Sequence[str], s: str) -> float:
    mine = [c for c in cards if c[1] == s]
    return sum(1.5 + HIGH_WEIGHT.get(c[0], 0.0) + rank(c) * 0.05 for c in mine)


def choose_trump(hand: Sequence[str], level: int, rng: random.Random) -> str:
    if level <= 1 and rng.random() < 0.4:
        held = sorted({c[1] for c in hand}) or list(SUITS)
        return rng.choice(held)
    return max(SUITS, key=lambda s: (suit_strength(hand, s), -SUITS.index(s)))


# ----- 2-player draft ---------------------------------------------------
def draft_keep(hand: Sequence[str], card: str, trump: Optional[str], level: int, rng: random.Random) -> bool:
    if level <= 1:
        return rng.random() < 0.5
    r = rank(card)
    s = card[1]
    length = sum(1 for c in hand if c[1] == s)
    value = float(r)
    if s == trump:
        value += 6.0
    elif r >= RANKS.index("K"):
        value += 2.0
    if length >= 3 and s != trump:
        value += 1.0 + 0.5 * (length - 3)
    if level >= 3:
        # A replacement card is random: expected value ~ 6 + trump bonus/4.
        # Keep anything clearly above that; trumps are always welcome.
        if s == trump and r >= 2:
            return True
        return value >= 9.0
    return value >= 9.5


# ----- card play --------------------------------------------------------
@dataclass
class PlayContext:
    seat: int
    seats: int
    hand: List[str]
    trump: Optional[str]
    trick: List[Tuple[int, str]]
    history: List[List[Tuple[int, str]]]
    teams: List[List[int]]
    hakem: Optional[int] = None
    # derived
    played: Set[str] = field(default_factory=set)
    voids: Dict[int, Set[str]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        played: Set[str] = set()
        voids: Dict[int, Set[str]] = {s: set() for s in range(self.seats)}
        for t in self.history + ([self.trick] if self.trick else []):
            if not t:
                continue
            led = t[0][1][1]
            for s, c in t:
                played.add(c)
                if c[1] != led:
                    voids[s].add(led)
        self.played = played
        self.voids = voids

    @property
    def led(self) -> Optional[str]:
        return self.trick[0][1][1] if self.trick else None

    def partner(self) -> Optional[int]:
        for t in self.teams:
            if self.seat in t and len(t) > 1:
                return next(s for s in t if s != self.seat)
        return None

    def opponents(self) -> List[int]:
        mine = next((t for t in self.teams if self.seat in t), [self.seat])
        return [s for s in range(self.seats) if s not in mine]

    def unseen(self) -> Set[str]:
        """Cards that could still be in someone else's hand."""
        return set(build_deck(self.seats)) - self.played - set(self.hand)

    def players_after(self) -> List[int]:
        """Seats that still play to the current trick after me."""
        left = self.seats - len(self.trick) - 1
        return [(self.seat + i) % self.seats for i in range(1, left + 1)]


def _is_master(card: str, ctx: PlayContext, unseen: Set[str]) -> bool:
    s = card[1]
    return not any(r + s in unseen for r in RANKS[rank(card) + 1:])


def _beats(a: str, b: str, led: str, trump: Optional[str]) -> bool:
    return beats(a, b, led, trump)


def _lowest(cards: Sequence[str], ctx: PlayContext, unseen: Set[str]) -> str:
    """Cheapest discard: avoid trumps, masters and high cards; prefer short suits."""
    counts = {s: sum(1 for c in ctx.hand if c[1] == s) for s in SUITS}

    def key(c: str):
        return (c[1] == ctx.trump, _is_master(c, ctx, unseen) and rank(c) >= 8, rank(c), counts[c[1]])

    return min(cards, key=key)


def choose_card(ctx: PlayContext, level: int, rng: random.Random) -> str:
    legal = legal_moves(ctx.hand, ctx.led)
    if len(legal) == 1:
        return legal[0]
    if level <= 1:
        return _level1(ctx, legal, rng)
    unseen = ctx.unseen()
    if not ctx.trick:
        return _lead(ctx, legal, level, unseen)
    return _follow(ctx, legal, level, unseen)


def _level1(ctx: PlayContext, legal: List[str], rng: random.Random) -> str:
    if ctx.trick and rng.random() < 0.7:
        follow = [c for c in legal if c[1] == ctx.led]
        if follow:
            return min(follow, key=rank)
    return rng.choice(legal)


def _partner_safe(ctx: PlayContext, unseen: Set[str], level: int) -> bool:
    """Is the partner winning the trick with a card that likely holds?"""
    p = ctx.partner()
    if p is None:
        return False
    wseat, wcard = trick_winner(ctx.trick, ctx.trump)
    if wseat != p:
        return False
    after = ctx.players_after()
    if not after:
        return True
    led = ctx.led
    trump = ctx.trump
    higher = [c for c in unseen if _beats(c, wcard, led, trump)]
    if not higher:
        return True
    if level >= 3:
        # Opponents behind me who are void in led suit and not void in trump may ruff.
        for s in after:
            v = ctx.voids.get(s, set())
            follows = led not in v
            if follows and any(c[1] == led for c in higher):
                return False
            if not follows and trump and trump not in v and any(c[1] == trump for c in higher):
                return False
        return True
    # Level 2: a high card from partner is "probably fine".
    return wcard[1] == trump and rank(wcard) >= RANKS.index("Q") or (wcard[1] == led and rank(wcard) >= RANKS.index("K"))


def _follow(ctx: PlayContext, legal: List[str], level: int, unseen: Set[str]) -> str:
    led, trump = ctx.led, ctx.trump
    wseat, wcard = trick_winner(ctx.trick, trump)
    if _partner_safe(ctx, unseen, level):
        return _lowest(legal, ctx, unseen)
    beating = sorted((c for c in legal if _beats(c, wcard, led, trump)), key=lambda c: (c[1] == trump, rank(c)))
    if not beating:
        return _lowest(legal, ctx, unseen)
    after = ctx.players_after()
    opp_after = [s for s in after if s in ctx.opponents()]
    if not opp_after:
        return beating[0]
    following = legal[0][1] == led
    if following:
        # Cheapest master that cannot be overtaken in the led suit.
        masters = [c for c in beating if _is_master(c, ctx, unseen)]
        if masters:
            if level >= 3 and trump and led != trump:
                # Ruff risk: an opponent behind me void in led suit with trumps.
                risky = any(
                    led in ctx.voids.get(s, set()) and trump not in ctx.voids.get(s, set()) for s in opp_after
                )
                if risky:
                    return _lowest(legal, ctx, unseen)
            return masters[0]
        # Third hand high-ish in 4p when partner already played low.
        if ctx.seats == 4 and len(ctx.trick) == 2 and rank(beating[-1]) >= RANKS.index("Q"):
            return beating[-1]
        return _lowest(legal, ctx, unseen)
    # Void in led suit: ruff / over-ruff with the cheapest winning trump.
    trumps = [c for c in beating if c[1] == trump]
    if trumps:
        if level >= 3:
            # If an opponent behind is also void and may over-ruff, ruff higher.
            danger = [s for s in opp_after if led in ctx.voids.get(s, set()) and trump not in ctx.voids.get(s, set())]
            if danger:
                safe = [c for c in trumps if _is_master(c, ctx, unseen)]
                if safe:
                    return safe[0]
                return trumps[-1]
        return trumps[0]
    return _lowest(legal, ctx, unseen)


def _lead(ctx: PlayContext, legal: List[str], level: int, unseen: Set[str]) -> str:
    trump = ctx.trump
    hand = legal
    my_trumps = sorted((c for c in hand if c[1] == trump), key=rank, reverse=True)
    unseen_trumps = [c for c in unseen if c[1] == trump]
    side = [c for c in hand if c[1] != trump]
    opps = ctx.opponents()
    partner = ctx.partner()

    def opp_can_ruff(s: str) -> bool:
        if level < 3 or not trump or s == trump:
            return False
        return any(s in ctx.voids.get(o, set()) and trump not in ctx.voids.get(o, set()) for o in opps)

    # Pull trumps when strong: hold the master trump and outnumber the rest.
    if my_trumps and unseen_trumps:
        strong = len(my_trumps) >= max(4, len(unseen_trumps) // max(1, len(opps)) + 2)
        if _is_master(my_trumps[0], ctx, unseen) and (strong or (level >= 3 and len(my_trumps) >= len(unseen_trumps))):
            return my_trumps[0]

    # Cash side-suit masters (longest suit first).
    counts = {s: sum(1 for c in hand if c[1] == s) for s in SUITS}
    masters = [c for c in side if _is_master(c, ctx, unseen) and not opp_can_ruff(c[1])]
    if level >= 3:
        # A master is only worth cashing if someone else can still follow.
        masters = [c for c in masters if any(u[1] == c[1] for u in unseen) or not unseen_trumps]
    if masters:
        return max(masters, key=lambda c: (counts[c[1]], rank(c)))

    if side:
        # Level 3, 4p: lead a suit partner is void in (partner ruffs).
        if level >= 3 and partner is not None and trump:
            pv = ctx.voids.get(partner, set())
            if trump not in pv:
                ruffable = [c for c in side if c[1] in pv and not opp_can_ruff(c[1])]
                if ruffable:
                    return min(ruffable, key=rank)
        candidates = [c for c in side if not opp_can_ruff(c[1])] or side
        best_suit = max({c[1] for c in candidates}, key=lambda s: (counts[s], -SUITS.index(s)))
        return min((c for c in candidates if c[1] == best_suit), key=rank)

    # Only trumps left.
    if my_trumps and _is_master(my_trumps[0], ctx, unseen):
        return my_trumps[0]
    return min(hand, key=rank)

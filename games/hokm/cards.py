"""Card primitives for Hokm: codes, decks, sorting, trick resolution, legality.

A card is a 2-char code: rank (``23456789TJQKA``) + suit (``SHDC``),
e.g. ``"AS"``, ``"TH"``, ``"2C"``.
"""
from __future__ import annotations

from typing import Iterable, List, Optional, Sequence, Tuple

RANKS = "23456789TJQKA"
SUITS = "SHDC"
#: Display order of suit groups (alternating colours).
DISPLAY_SUITS = "SHCD"


def rank(card: str) -> int:
    """0 (deuce) .. 12 (ace)."""
    return RANKS.index(card[0])


def suit(card: str) -> str:
    return card[1]


def is_card(card: object) -> bool:
    return isinstance(card, str) and len(card) == 2 and card[0] in RANKS and card[1] in SUITS


def full_deck() -> List[str]:
    return [r + s for s in SUITS for r in RANKS]


def build_deck(seats: int) -> List[str]:
    """52 cards; the 3-player game drops the 2 of clubs (51 = 3 x 17)."""
    deck = full_deck()
    if seats == 3:
        deck.remove("2C")
    return deck


def sort_hand(cards: Iterable[str], trump: Optional[str] = None) -> List[str]:
    """Group by suit (S, H, C, D; trump group first once known), rank descending."""
    order = DISPLAY_SUITS
    if trump:
        order = trump + order.replace(trump, "")
    return sorted(cards, key=lambda c: (order.index(c[1]), -rank(c)))


def beats(a: str, b: str, led: str, trump: Optional[str]) -> bool:
    """True if card ``a`` beats card ``b`` in a trick led with suit ``led``."""
    sa, sb = a[1], b[1]
    if trump:
        if sa == trump and sb != trump:
            return True
        if sb == trump and sa != trump:
            return False
        if sa == trump and sb == trump:
            return rank(a) > rank(b)
    if sa == led and sb != led:
        return True
    if sa != led:
        return False
    return rank(a) > rank(b)


def trick_winner(trick: Sequence[Tuple[int, str]], trump: Optional[str]) -> Tuple[int, str]:
    """Return ``(seat, card)`` winning the (partial) trick of ``(seat, card)`` pairs."""
    if not trick:
        raise ValueError("empty trick")
    led = trick[0][1][1]
    best = trick[0]
    for entry in trick[1:]:
        if beats(entry[1], best[1], led, trump):
            best = entry
    return best


def legal_moves(hand: Sequence[str], led_suit: Optional[str]) -> List[str]:
    """Must follow the led suit if able; otherwise anything."""
    if led_suit:
        follow = [c for c in hand if c[1] == led_suit]
        if follow:
            return list(follow)
    return list(hand)

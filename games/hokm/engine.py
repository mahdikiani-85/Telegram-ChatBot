"""Authoritative Iranian Hokm engine (2, 3 or 4 players)."""
from __future__ import annotations

import random
from typing import Any, Dict, List, Optional, Tuple

from games.base import GameEngine, GameResult, IllegalAction

from . import ai
from .cards import SUITS, build_deck, full_deck, is_card, legal_moves, sort_hand, trick_winner

SUIT_FA = {"S": "پیک", "H": "دل", "D": "خشت", "C": "گشنیز"}

DRAFT_TURNS = 16
CEREMONY_BASE = 1.2
CEREMONY_PER_CARD = 0.18
CEREMONY_MAX = 3.5
TRICK_END_SECONDS = 1.3
HAND_END_SECONDS = 3.5


class HokmEngine(GameEngine):
    KEY = "hokm"
    TURN_SECONDS = 25.0
    BOT_REPLACEABLE = True

    def __init__(self, seats: int, options: Dict[str, Any], rng: Optional[random.Random] = None):
        if seats not in (2, 3, 4):
            raise ValueError("hokm supports 2, 3 or 4 seats")
        super().__init__(seats, options, rng)
        self.target = int(self.options.get("target", 7))
        if self.target not in (3, 5, 7):
            raise ValueError("target must be 3, 5 or 7")
        self.options["target"] = self.target
        self.options["mode"] = seats
        n = seats
        self.phase = "ceremony"
        self.hand_no = 0
        self.hakem: Optional[int] = None
        self.trump: Optional[str] = None
        self.ceremony: List[Dict[str, Any]] = []
        self.hands: List[List[str]] = [[] for _ in range(n)]
        self.deck: List[str] = []  # undealt cards / draft stock (private)
        self.trick: List[Tuple[int, str]] = []
        self.leader: Optional[int] = None
        self.turn: Optional[int] = None
        self.trick_winner: Optional[int] = None
        self.last_trick: Optional[Dict[str, Any]] = None
        self.history: List[List[Tuple[int, str]]] = []  # completed tricks this hand
        self.tricks = [0] * n
        self.scores = [0] * len(self.teams())
        self.played: List[str] = []
        self.last_hand: Optional[Dict[str, Any]] = None
        self.pause_until: Optional[float] = None
        # 2-player draft
        self.drafter: Optional[int] = None
        self.draft_turn = 0
        self.received: List[Optional[str]] = [None] * n
        self._hand_winner_team: Optional[int] = None
        #: Separate stream for bot decisions (derived from ``self.rng`` so
        #: seeding stays deterministic) — bots may run in a worker thread.
        self.bot_rng = random.Random(self.rng.random())

    # ----- helpers ---------------------------------------------------
    def teams(self) -> List[List[int]]:
        if self.seats == 4:
            return [[0, 2], [1, 3]]
        return [[s] for s in range(self.seats)]

    def team_index(self, seat: int) -> int:
        for i, t in enumerate(self.teams()):
            if seat in t:
                return i
        raise ValueError(seat)

    def team_tricks(self) -> List[int]:
        return [sum(self.tricks[s] for s in t) for t in self.teams()]

    def hand_size(self) -> int:
        return {2: 13, 3: 17, 4: 13}[self.seats]

    def tricks_to_win(self) -> int:
        return 9 if self.seats == 3 else 7

    @property
    def led_suit(self) -> Optional[str]:
        return self.trick[0][1][1] if self.trick else None

    # ----- lifecycle -------------------------------------------------
    def start(self, now: float) -> None:
        deck = full_deck()
        self.rng.shuffle(deck)
        self.ceremony = []
        seat = 0
        for card in deck:
            self.ceremony.append({"seat": seat, "card": card})
            if card[0] == "A":
                break
            seat = (seat + 1) % self.seats
        self.hakem = self.ceremony[-1]["seat"]
        self.hand_no = 1
        self.phase = "ceremony"
        self.pause_until = now + min(CEREMONY_MAX, CEREMONY_BASE + CEREMONY_PER_CARD * len(self.ceremony))
        self.bump()

    def _deal_hand(self) -> None:
        n = self.seats
        self.trump = None
        self.hands = [[] for _ in range(n)]
        self.trick = []
        self.leader = None
        self.turn = None
        self.trick_winner = None
        self.last_trick = None
        self.history = []
        self.tricks = [0] * n
        self.played = []
        self.drafter = None
        self.draft_turn = 0
        self.received = [None] * n
        self.pause_until = None
        self.deck = build_deck(n)
        self.rng.shuffle(self.deck)
        self.hands[self.hakem] = [self.deck.pop() for _ in range(5)]
        self.phase = "trump"

    def to_move(self) -> List[int]:
        if self.result is not None:
            return []
        if self.phase == "trump":
            return [self.hakem]
        if self.phase == "draft":
            return [self.drafter]
        if self.phase == "play" and self.turn is not None:
            return [self.turn]
        return []

    def act(self, seat: int, action: Dict[str, Any], now: float) -> None:
        if self.result is not None or self.phase == "over":
            raise IllegalAction("بازی تمام شده است")
        if not isinstance(action, dict):
            raise IllegalAction("حرکت نامعتبر")
        if seat not in self.to_move():
            raise IllegalAction("نوبت شما نیست")
        kind = action.get("type")
        if self.phase == "trump":
            if kind != "trump":
                raise IllegalAction("اکنون باید حکم را انتخاب کنید")
            self._choose_trump(action.get("suit"))
        elif self.phase == "draft":
            if kind != "draft":
                raise IllegalAction("اکنون باید کارت را نگه دارید یا رد کنید")
            keep = action.get("keep")
            if not isinstance(keep, bool):
                raise IllegalAction("انتخاب نامعتبر")
            self._draft(keep)
        elif self.phase == "play":
            if kind != "play":
                raise IllegalAction("اکنون باید کارت بازی کنید")
            self._play(seat, action.get("card"), now)
        else:
            raise IllegalAction("اکنون زمان حرکت نیست")
        self.bump()

    def _choose_trump(self, s: Any) -> None:
        if not isinstance(s, str) or len(s) != 1 or s not in SUITS:
            raise IllegalAction("خال حکم نامعتبر است")
        self.trump = s
        n = self.seats
        if n == 2:
            other = 1 - self.hakem
            self.hands[other] = [self.deck.pop() for _ in range(5)]
            self.drafter = self.hakem
            self.draft_turn = 1
            self.phase = "draft"
            return
        size = self.hand_size()
        order = [(self.hakem + i) % n for i in range(n)]
        for s2 in order:
            while len(self.hands[s2]) < size:
                self.hands[s2].append(self.deck.pop())
        self.deck = []
        self._begin_play()

    def _begin_play(self) -> None:
        self.phase = "play"
        self.drafter = None
        self.leader = self.turn = self.hakem

    def _draft(self, keep: bool) -> None:
        d = self.drafter
        offer = self.deck.pop()
        if keep:
            self.hands[d].append(offer)
            self.deck.pop()  # burned unseen
            self.received[d] = None
        else:
            got = self.deck.pop()
            self.hands[d].append(got)
            self.received[d] = got
        self.draft_turn += 1
        if self.draft_turn > DRAFT_TURNS:
            self.deck = []  # remaining cards are unused
            self._begin_play()
        else:
            self.drafter = 1 - d

    def _play(self, seat: int, card: Any, now: float) -> None:
        hand = self.hands[seat]
        if not is_card(card) or card not in hand:
            raise IllegalAction("این کارت در دست شما نیست")
        if card not in legal_moves(hand, self.led_suit):
            raise IllegalAction("باید از خال زمین بازی کنید")
        hand.remove(card)
        self.trick.append((seat, card))
        self.played.append(card)
        if len(self.trick) == self.seats:
            w, _ = trick_winner(self.trick, self.trump)
            self.trick_winner = w
            self.tricks[w] += 1
            self.turn = None
            self.phase = "trick_end"
            self.pause_until = now + TRICK_END_SECONDS
        else:
            self.turn = (seat + 1) % self.seats

    # ----- time ------------------------------------------------------
    def next_wake(self) -> Optional[float]:
        if self.result is None and self.phase in ("ceremony", "trick_end", "hand_end"):
            return self.pause_until
        return None

    def tick(self, now: float) -> bool:
        if self.result is not None or self.pause_until is None or now < self.pause_until:
            return False
        if self.phase == "ceremony":
            self._deal_hand()
        elif self.phase == "trick_end":
            w = self.trick_winner
            self.last_trick = {"cards": [{"seat": s, "card": c} for s, c in self.trick], "winner": w}
            self.history.append(list(self.trick))
            self.trick = []
            self.trick_winner = None
            self.pause_until = None
            if not self._check_hand_end(now):
                self.phase = "play"
                self.leader = self.turn = w
        elif self.phase == "hand_end":
            self.pause_until = None
            self._after_hand()
        else:
            return False
        self.bump()
        return True

    def _check_hand_end(self, now: float) -> bool:
        tt = self.team_tricks()
        need = self.tricks_to_win()
        winner: Optional[int] = None
        draw = False
        for i, t in enumerate(tt):
            if t >= need:
                winner = i
        if winner is None:
            if any(self.hands):
                return False
            top = max(tt)
            leaders = [i for i, t in enumerate(tt) if t == top]
            if len(leaders) == 1:
                winner = leaders[0]
            else:
                draw = True
        self._end_hand(winner, draw, now)
        return True

    def _end_hand(self, winner: Optional[int], draw: bool, now: float) -> None:
        """Score a finished hand (``winner`` = team index) and pause."""
        tt = self.team_tricks()
        hakem_team = self.team_index(self.hakem)
        points, kot, hakem_kot = 0, False, False
        winners: List[int] = []
        if not draw and winner is not None:
            winners = list(self.teams()[winner])
            points = 1
            if self.seats == 3:
                if winner == hakem_team:
                    kot = all(t == 0 for i, t in enumerate(tt) if i != winner)
                else:
                    hakem_kot = tt[hakem_team] == 0
            else:
                loser = 1 - winner
                if tt[loser] == 0:
                    if loser == hakem_team:
                        hakem_kot = True
                    else:
                        kot = True
            if hakem_kot:
                points, kot = 3, True
            elif kot:
                points = 2
            self.scores[winner] += points
        self.last_hand = {
            "winners": winners,
            "team": None if draw else winner,
            "points": points,
            "kot": kot,
            "hakem_kot": hakem_kot,
            "draw": draw,
            "tricks": list(self.tricks),
        }
        self._hand_winner_team = None if draw else winner
        self.turn = None
        self.phase = "hand_end"
        self.pause_until = now + HAND_END_SECONDS

    def _after_hand(self) -> None:
        for i, sc in enumerate(self.scores):
            if sc >= self.target:
                winners = list(self.teams()[i])
                self.phase = "over"
                self.result = GameResult(
                    winners=winners,
                    reason="points",
                    summary=self._winners_fa(winners) + f" با {sc} امتیاز برنده شد" + ("ند" if len(winners) > 1 else ""),
                    extra={"scores": list(self.scores)},
                )
                return
        wt = self._hand_winner_team
        if wt is not None and wt != self.team_index(self.hakem):
            if self.seats == 3:
                self.hakem = wt
            else:
                self.hakem = (self.hakem + 1) % self.seats
        self.hand_no += 1
        self.ceremony = []
        self._deal_hand()

    @staticmethod
    def _winners_fa(winners: List[int]) -> str:
        names = " و ".join(f"بازیکن {s + 1}" for s in winners)
        return names

    def forfeit(self, seat: int, now: float, reason: str = "resign") -> None:
        if self.result is not None:
            return
        # If a team/player already clinched the match and we are only in the
        # post-hand celebration pause, finalize the earned result instead of
        # flipping the outcome to the losing side.
        if self.phase == "hand_end" and any(sc >= self.target for sc in self.scores):
            self.pause_until = None
            self._after_hand()
            self.bump()
            return
        team = self.team_of(seat)
        winners = [s for s in range(self.seats) if s not in team]
        self.phase = "over"
        self.turn = None
        self.pause_until = None
        self.result = GameResult(
            winners=winners,
            reason=reason,
            summary=f"بازیکن {seat + 1} از بازی خارج شد؛ " + self._winners_fa(winners) + " برنده شد" + ("ند" if len(winners) > 1 else ""),
            extra={"scores": list(self.scores)},
        )
        self.bump()

    # ----- view ------------------------------------------------------
    def legal_for(self, seat: Optional[int]) -> List[str]:
        if seat is None or self.result is not None or self.phase != "play" or self.turn != seat:
            return []
        return sort_hand(legal_moves(self.hands[seat], self.led_suit), self.trump)

    def view(self, seat: Optional[int], now: float) -> Dict[str, Any]:
        if seat is not None and not (0 <= seat < self.seats):
            seat = None
        turn: Optional[int] = None
        if self.result is None:
            if self.phase == "trump":
                turn = self.hakem
            elif self.phase == "draft":
                turn = self.drafter
            elif self.phase == "play":
                turn = self.turn
        draft = None
        if self.phase == "draft" and self.result is None:
            draft = {
                "drafter": self.drafter,
                "turn_no": self.draft_turn,
                "of": DRAFT_TURNS,
                "stock": len(self.deck),
                "offer": self.deck[-1] if (seat is not None and seat == self.drafter and self.deck) else None,
                "received": self.received[seat] if seat is not None else None,
            }
        return {
            "mode": self.seats,
            "phase": self.phase,
            "hand_no": self.hand_no,
            "hakem": self.hakem,
            "trump": self.trump,
            "ceremony": [dict(c) for c in self.ceremony] if self.hand_no == 1 else [],
            "hand": sort_hand(self.hands[seat], self.trump) if seat is not None else [],
            "hand_counts": [len(h) for h in self.hands],
            "legal": self.legal_for(seat),
            "turn": turn,
            "leader": self.leader if self.phase in ("play", "trick_end") else None,
            "led_suit": self.led_suit,
            "trick": [{"seat": s, "card": c} for s, c in self.trick],
            "trick_winner": self.trick_winner,
            "last_trick": self.last_trick,
            "tricks": list(self.tricks),
            "team_tricks": self.team_tricks(),
            "scores": list(self.scores),
            "target": self.target,
            "teams": [list(t) for t in self.teams()],
            "draft": draft,
            "last_hand": self.last_hand,
            "played": list(self.played),
        }

    # ----- bots ------------------------------------------------------
    def bot_action(self, seat: int, level: int) -> Dict[str, Any]:
        level = max(1, min(3, int(level or 1)))
        rng = self.bot_rng
        if self.phase == "trump" and seat == self.hakem:
            return {"type": "trump", "suit": ai.choose_trump(self.hands[seat], level, rng)}
        if self.phase == "draft" and seat == self.drafter:
            keep = ai.draft_keep(self.hands[seat], self.deck[-1], self.trump, level, rng)
            return {"type": "draft", "keep": keep}
        if self.phase == "play" and seat == self.turn:
            ctx = ai.PlayContext(
                seat=seat,
                seats=self.seats,
                hand=list(self.hands[seat]),
                trump=self.trump,
                trick=list(self.trick),
                history=[list(t) for t in self.history],
                teams=self.teams(),
                hakem=self.hakem,
            )
            return {"type": "play", "card": ai.choose_card(ctx, level, rng)}
        raise IllegalAction("نوبت شما نیست")


def _strict_int(val: Any, default: int) -> int:
    if val is None:
        return default
    if isinstance(val, bool) or isinstance(val, float):
        raise ValueError("invalid integer option")
    try:
        return int(val)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("invalid integer option")


def normalize_hokm(opts: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
    opts = opts or {}
    try:
        mode = _strict_int(opts.get("mode"), 4)
        target = _strict_int(opts.get("target"), 7)
    except ValueError:
        raise ValueError("invalid hokm options")
    if mode not in (2, 3, 4):
        raise ValueError("mode must be 2, 3 or 4")
    if target not in (3, 5, 7):
        raise ValueError("target must be 3, 5 or 7")
    return mode, {"mode": mode, "target": target}


def hokm_queue_key(seats: int, options: Dict[str, Any]) -> str:
    return f"hokm:{seats}:{int(options.get('target', 7))}"


def make_hokm(seats: int, options: Dict[str, Any]) -> HokmEngine:
    return HokmEngine(seats, options)

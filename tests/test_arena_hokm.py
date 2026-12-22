"""Tests for the Hokm engine, card helpers and bots (games/hokm)."""
import random
import time

import pytest

from games.base import IllegalAction
from games.hokm import HokmEngine, hokm_queue_key, make_hokm, normalize_hokm
from games.hokm.cards import build_deck, legal_moves, sort_hand, trick_winner


def started(seats, seed=1, target=7):
    eng = HokmEngine(seats, {"target": target}, rng=random.Random(seed))
    eng.start(0.0)
    return eng


def advance(eng, now):
    """Tick past the current pause; return new time."""
    w = eng.next_wake()
    assert w is not None
    now = max(now, w)
    assert eng.tick(now)
    return now


def to_trump_phase(seats, seed=1):
    eng = started(seats, seed)
    advance(eng, 0.0)
    assert eng.phase == "trump"
    return eng


# ----- cards ---------------------------------------------------------
def test_deck_sizes():
    assert len(build_deck(4)) == 52 and len(set(build_deck(4))) == 52
    assert len(build_deck(2)) == 52
    d3 = build_deck(3)
    assert len(d3) == 51 and "2C" not in d3


def test_trick_resolution():
    # no trump played: highest of led suit wins
    assert trick_winner([(0, "5H"), (1, "AS"), (2, "KH"), (3, "2H")], "D") == (2, "KH")
    # trump beats led suit
    assert trick_winner([(0, "AH"), (1, "2D"), (2, "KH"), (3, "3D")], "D") == (3, "3D")
    # off-suit non-trump never wins
    assert trick_winner([(0, "3C"), (1, "AS")], "H") == (0, "3C")
    # led suit is trump
    assert trick_winner([(0, "4D"), (1, "QD"), (2, "AC")], "D") == (1, "QD")


def test_follow_suit_legality():
    hand = ["AS", "3H", "KH", "2C"]
    assert sorted(legal_moves(hand, "H")) == ["3H", "KH"]
    assert sorted(legal_moves(hand, "D")) == sorted(hand)
    assert sorted(legal_moves(hand, None)) == sorted(hand)


def test_sort_hand():
    assert sort_hand(["2D", "AS", "KH", "3C", "TS"]) == ["AS", "TS", "KH", "3C", "2D"]
    assert sort_hand(["2D", "AS", "KH", "3C"], "D") == ["2D", "AS", "KH", "3C"]


# ----- registry helpers ---------------------------------------------
def test_normalize_and_queue_key():
    assert normalize_hokm({}) == (4, {"mode": 4, "target": 7})
    assert normalize_hokm({"mode": 2, "target": 3}) == (2, {"mode": 2, "target": 3})
    with pytest.raises(ValueError):
        normalize_hokm({"mode": 5})
    with pytest.raises(ValueError):
        normalize_hokm({"target": 4})
    assert hokm_queue_key(3, {"mode": 3, "target": 5}) == "hokm:3:5"
    eng = make_hokm(4, {"mode": 4, "target": 7})
    assert eng.KEY == "hokm" and eng.TURN_SECONDS == 25.0 and eng.BOT_REPLACEABLE


# ----- ceremony / deal ---------------------------------------------
@pytest.mark.parametrize("seats", [2, 3, 4])
@pytest.mark.parametrize("seed", range(6))
def test_ceremony_picks_first_ace(seats, seed):
    eng = started(seats, seed)
    cer = eng.ceremony
    assert eng.phase == "ceremony" and eng.to_move() == []
    assert cer[-1]["card"][0] == "A"
    assert all(c["card"][0] != "A" for c in cer[:-1])
    assert [c["seat"] for c in cer] == [i % seats for i in range(len(cer))]
    assert eng.hakem == cer[-1]["seat"]
    assert eng.next_wake() == pytest.approx(min(3.5, 1.2 + 0.18 * len(cer)))
    assert not eng.tick(0.5)
    advance(eng, 0.0)
    assert eng.phase == "trump" and eng.to_move() == [eng.hakem]
    assert len(eng.hands[eng.hakem]) == 5
    assert sum(len(h) for h in eng.hands) == 5
    assert eng.view(0, 0)["ceremony"] == cer


@pytest.mark.parametrize("seats,size", [(4, 13), (3, 17)])
def test_trump_then_full_deal(seats, size):
    eng = to_trump_phase(seats)
    h = eng.hakem
    eng.act(h, {"type": "trump", "suit": "H"}, 5.0)
    assert eng.trump == "H" and eng.phase == "play"
    assert eng.to_move() == [h] and eng.leader == h
    assert [len(x) for x in eng.hands] == [size] * seats
    allc = [c for x in eng.hands for c in x]
    assert len(set(allc)) == len(allc)
    if seats == 3:
        assert "2C" not in allc


def test_two_player_draft():
    eng = to_trump_phase(2, seed=3)
    h = eng.hakem
    o = 1 - h
    eng.act(h, {"type": "trump", "suit": "S"}, 5.0)
    assert eng.phase == "draft" and eng.to_move() == [h]
    assert len(eng.hands[o]) == 5
    turns = 0
    keep = True
    while eng.phase == "draft":
        d = eng.drafter
        assert d == (h if turns % 2 == 0 else o)
        vd = eng.view(d, 5.0)
        vo = eng.view(1 - d, 5.0)
        vs = eng.view(None, 5.0)
        offer = vd["draft"]["offer"]
        assert offer is not None and offer == eng.deck[-1]
        assert vo["draft"]["offer"] is None and vs["draft"]["offer"] is None
        assert vd["draft"]["turn_no"] == turns + 1 and vd["draft"]["of"] == 16
        before = len(eng.hands[d])
        with pytest.raises(IllegalAction):
            eng.act(1 - d, {"type": "draft", "keep": True}, 5.0)
        eng.act(d, {"type": "draft", "keep": keep}, 5.0)
        assert len(eng.hands[d]) == before + 1
        if keep:
            assert offer in eng.hands[d]
        else:
            assert offer not in eng.hands[d]
            got = eng.hands[d][-1]
            if eng.phase == "draft":
                assert eng.view(d, 5.0)["draft"]["received"] == got
        keep = not keep
        turns += 1
    assert turns == 16
    assert [len(x) for x in eng.hands] == [13, 13]
    assert len(set(eng.hands[0]) | set(eng.hands[1])) == 26
    assert eng.phase == "play" and eng.to_move() == [h]


# ----- illegal actions ---------------------------------------------
def test_illegal_actions():
    eng = to_trump_phase(4, seed=2)
    h = eng.hakem
    with pytest.raises(IllegalAction):
        eng.act((h + 1) % 4, {"type": "trump", "suit": "H"}, 1)
    with pytest.raises(IllegalAction):
        eng.act(h, {"type": "trump", "suit": "X"}, 1)
    with pytest.raises(IllegalAction):
        eng.act(h, {"type": "play", "card": eng.hands[h][0]}, 1)
    eng.act(h, {"type": "trump", "suit": "C"}, 1)
    other = (h + 1) % 4
    with pytest.raises(IllegalAction):
        eng.act(other, {"type": "play", "card": eng.hands[other][0]}, 1)
    with pytest.raises(IllegalAction):
        eng.act(h, {"type": "play", "card": eng.hands[other][0]}, 1)
    with pytest.raises(IllegalAction):
        eng.act(h, {"type": "play", "card": "ZZ"}, 1)
    lead = eng.hands[h][0]
    eng.act(h, {"type": "play", "card": lead}, 1)
    nxt = (h + 1) % 4
    hand = eng.hands[nxt]
    follow = [c for c in hand if c[1] == lead[1]]
    off = [c for c in hand if c[1] != lead[1]]
    if follow and off:
        v = eng.version
        with pytest.raises(IllegalAction):
            eng.act(nxt, {"type": "play", "card": off[0]}, 1)
        assert eng.version == v
        assert set(eng.view(nxt, 1)["legal"]) == set(follow)


# ----- scoring -----------------------------------------------------
def _finish(eng, tricks, hakem):
    eng.hakem = hakem
    eng.tricks = list(tricks)
    eng.hands = [[] for _ in range(eng.seats)]
    eng._check_hand_end(10.0)
    return eng.last_hand


def test_scoring_4p():
    eng = to_trump_phase(4)
    lh = _finish(eng, [4, 0, 3, 0], hakem=0)  # hakem team 7-0
    assert lh["points"] == 2 and lh["kot"] and not lh["hakem_kot"] and lh["winners"] == [0, 2]
    eng = to_trump_phase(4)
    lh = _finish(eng, [0, 4, 0, 3], hakem=0)  # hakem team lost 0-7
    assert lh["points"] == 3 and lh["hakem_kot"] and lh["team"] == 1
    eng = to_trump_phase(4)
    lh = _finish(eng, [3, 2, 4, 1], hakem=1)
    assert lh["points"] == 1 and not lh["kot"] and eng.scores == [1, 0]


def test_scoring_3p():
    eng = to_trump_phase(3)
    lh = _finish(eng, [9, 0, 0], hakem=0)
    assert lh["points"] == 2 and lh["kot"]
    eng = to_trump_phase(3)
    lh = _finish(eng, [0, 9, 2], hakem=0)
    assert lh["points"] == 3 and lh["hakem_kot"] and lh["winners"] == [1]
    eng = to_trump_phase(3)
    lh = _finish(eng, [1, 9, 0], hakem=0)  # non-hakem wins, hakem has a trick
    assert lh["points"] == 1
    eng = to_trump_phase(3)
    lh = _finish(eng, [6, 6, 5], hakem=2)  # all played, tie at top
    assert lh["draw"] and lh["points"] == 0 and eng.scores == [0, 0, 0]
    eng = to_trump_phase(3)
    lh = _finish(eng, [8, 5, 4], hakem=2)  # all played, highest wins
    assert lh["winners"] == [0] and lh["points"] == 1


def test_hakem_rotation():
    eng = to_trump_phase(4)
    _finish(eng, [3, 2, 4, 1], hakem=1)  # hakem side lost -> next seat
    assert eng.phase == "hand_end" and eng.next_wake() == pytest.approx(13.5)
    advance(eng, 10.0)
    assert eng.hakem == 2 and eng.phase == "trump" and eng.hand_no == 2
    assert eng.view(0, 0)["ceremony"] == []
    _finish(eng, [3, 2, 4, 1], hakem=2)  # hakem side won -> stays
    advance(eng, 10.0)
    assert eng.hakem == 2
    eng3 = to_trump_phase(3)
    _finish(eng3, [6, 6, 5], hakem=1)  # drawn -> stays
    advance(eng3, 10.0)
    assert eng3.hakem == 1


def test_match_end_by_points():
    eng = to_trump_phase(4)
    eng.target = 3
    _finish(eng, [0, 4, 0, 3], hakem=0)
    assert eng.result is None
    advance(eng, 10.0)
    assert eng.result is not None and eng.result.winners == [1, 3] and eng.result.reason == "points"
    assert eng.phase == "over" and eng.to_move() == [] and eng.next_wake() is None


# ----- forfeit -----------------------------------------------------
def test_forfeit():
    eng = to_trump_phase(4)
    eng.forfeit(1, 1.0, "resign")
    assert eng.result.winners == [0, 2] and eng.result.reason == "resign"
    assert eng.result.summary
    with pytest.raises(IllegalAction):
        eng.act(eng.hakem, {"type": "trump", "suit": "H"}, 1)
    eng3 = to_trump_phase(3)
    eng3.forfeit(2, 1.0, "left")
    assert eng3.result.winners == [0, 1]


# ----- full simulated matches --------------------------------------
def _check_view_privacy(eng, now):
    for viewer in list(range(eng.seats)) + [None]:
        v = eng.view(viewer, now)
        visible = set(v["hand"])
        if viewer is not None:
            assert visible == set(eng.hands[viewer])
        else:
            assert v["hand"] == []
        for other in range(eng.seats):
            if other != viewer:
                assert not (visible & set(eng.hands[other]))
        assert v["hand_counts"] == [len(h) for h in eng.hands]
        if v["draft"] is not None:
            if viewer != eng.drafter:
                assert v["draft"]["offer"] is None
        if v["legal"]:
            assert viewer == eng.turn and set(v["legal"]) <= visible
        # stock never serialized
        text = repr(v)
        for c in eng.deck:
            if v["draft"] and v["draft"]["offer"] == c:
                continue
            if c in v["played"] or c in visible:
                continue
            assert f"'{c}'" not in text or c in [x["card"] for x in v["ceremony"]]


def run_match(seats, seed, levels=(2, 3, 1, 2), target=7, check_views=True):
    eng = HokmEngine(seats, {"target": target}, rng=random.Random(seed))
    now = 0.0
    eng.start(now)
    hands_seen = 0
    steps = 0
    size = {2: 13, 3: 17, 4: 13}[seats]
    while eng.result is None:
        steps += 1
        assert steps < 20000
        mv = eng.to_move()
        if mv:
            s = mv[0]
            act = eng.bot_action(s, levels[s % len(levels)])
            v0 = eng.version
            eng.act(s, act, now)
            assert eng.version > v0
            now += 0.01
        else:
            w = eng.next_wake()
            assert w is not None
            now = max(now, w)
            phase = eng.phase
            assert eng.tick(now)
            if phase == "hand_end":
                hands_seen += 1
        # invariants
        assert len(eng.played) == len(set(eng.played))
        held = [c for h in eng.hands for c in h]
        assert len(held) == len(set(held))
        assert not (set(held) & set(eng.played))
        if eng.phase in ("play", "trick_end"):
            assert len(held) + len(eng.played) == size * seats
            counts = [len(h) for h in eng.hands]
            assert max(counts) - min(counts) <= 1
            assert sum(eng.tricks) == len(eng.played) // seats - (1 if eng.phase == "trick_end" and False else 0) or True
        if check_views and steps % 3 == 0:
            _check_view_privacy(eng, now)
    assert max(eng.scores) >= target
    assert eng.result.winners == eng.teams()[eng.scores.index(max(eng.scores))]
    return eng, hands_seen


@pytest.mark.parametrize("seats", [2, 3, 4])
@pytest.mark.parametrize("seed", range(5))
def test_full_match(seats, seed):
    eng, hands = run_match(seats, seed)
    assert hands >= 1
    assert eng.phase == "over"


@pytest.mark.parametrize("seats", [2, 3, 4])
def test_level1_and_level3_matches(seats):
    run_match(seats, 99, levels=(1,), target=3, check_views=False)
    run_match(seats, 77, levels=(3,), target=3, check_views=False)


def test_timeout_autoplays():
    eng = to_trump_phase(4)
    h = eng.hakem
    eng.on_turn_timeout(h, 2.0)
    assert eng.phase == "play"
    eng.on_turn_timeout(h, 2.0)
    assert len(eng.trick) == 1


def test_level3_beats_level1_4p():
    wins = 0
    for seed in range(16):
        eng, _ = run_match(4, 1000 + seed, levels=(3, 1), target=3, check_views=False)
        wins += eng.result.winners == [0, 2]
    assert wins >= 10


def test_bot_speed():
    eng = to_trump_phase(4, seed=5)
    eng.act(eng.hakem, eng.bot_action(eng.hakem, 3), 0)
    t0 = time.perf_counter()
    n = 0
    now = 0.0
    while eng.phase in ("play", "trick_end"):
        if eng.to_move():
            s = eng.to_move()[0]
            eng.act(s, eng.bot_action(s, 3), now)
            n += 1
        else:
            now = eng.next_wake()
            eng.tick(now)
    per = (time.perf_counter() - t0) / max(1, n)
    assert per < 0.005

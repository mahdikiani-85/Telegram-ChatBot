"""Chess bot: negamax alpha-beta with iterative deepening, quiescence search,
MVV-LVA move ordering, killer moves and piece-square tables.

Operates on its own `chess.Board` copy, so it is safe to run in a worker
thread. Difficulty levels trade depth/time for deliberate imprecision.
"""
from __future__ import annotations

import random
import time
from typing import Dict, Optional, Tuple

import chess

PIECE_VALUE = {
    chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 330,
    chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0,
}

# Piece-square tables from White's perspective, index 0 = a8 ... 63 = h1
# (written rank 8 first for readability; flipped below for python-chess).
_PST_SRC = {
    chess.PAWN: [
        0, 0, 0, 0, 0, 0, 0, 0,
        50, 50, 50, 50, 50, 50, 50, 50,
        10, 10, 20, 30, 30, 20, 10, 10,
        5, 5, 10, 25, 25, 10, 5, 5,
        0, 0, 0, 20, 20, 0, 0, 0,
        5, -5, -10, 0, 0, -10, -5, 5,
        5, 10, 10, -20, -20, 10, 10, 5,
        0, 0, 0, 0, 0, 0, 0, 0,
    ],
    chess.KNIGHT: [
        -50, -40, -30, -30, -30, -30, -40, -50,
        -40, -20, 0, 0, 0, 0, -20, -40,
        -30, 0, 10, 15, 15, 10, 0, -30,
        -30, 5, 15, 20, 20, 15, 5, -30,
        -30, 0, 15, 20, 20, 15, 0, -30,
        -30, 5, 10, 15, 15, 10, 5, -30,
        -40, -20, 0, 5, 5, 0, -20, -40,
        -50, -40, -30, -30, -30, -30, -40, -50,
    ],
    chess.BISHOP: [
        -20, -10, -10, -10, -10, -10, -10, -20,
        -10, 0, 0, 0, 0, 0, 0, -10,
        -10, 0, 5, 10, 10, 5, 0, -10,
        -10, 5, 5, 10, 10, 5, 5, -10,
        -10, 0, 10, 10, 10, 10, 0, -10,
        -10, 10, 10, 10, 10, 10, 10, -10,
        -10, 5, 0, 0, 0, 0, 5, -10,
        -20, -10, -10, -10, -10, -10, -10, -20,
    ],
    chess.ROOK: [
        0, 0, 0, 0, 0, 0, 0, 0,
        5, 10, 10, 10, 10, 10, 10, 5,
        -5, 0, 0, 0, 0, 0, 0, -5,
        -5, 0, 0, 0, 0, 0, 0, -5,
        -5, 0, 0, 0, 0, 0, 0, -5,
        -5, 0, 0, 0, 0, 0, 0, -5,
        -5, 0, 0, 0, 0, 0, 0, -5,
        0, 0, 0, 5, 5, 0, 0, 0,
    ],
    chess.QUEEN: [
        -20, -10, -10, -5, -5, -10, -10, -20,
        -10, 0, 0, 0, 0, 0, 0, -10,
        -10, 0, 5, 5, 5, 5, 0, -10,
        -5, 0, 5, 5, 5, 5, 0, -5,
        0, 0, 5, 5, 5, 5, 0, -5,
        -10, 5, 5, 5, 5, 5, 0, -10,
        -10, 0, 5, 0, 0, 0, 0, -10,
        -20, -10, -10, -5, -5, -10, -10, -20,
    ],
    chess.KING: [
        -30, -40, -40, -50, -50, -40, -40, -30,
        -30, -40, -40, -50, -50, -40, -40, -30,
        -30, -40, -40, -50, -50, -40, -40, -30,
        -30, -40, -40, -50, -50, -40, -40, -30,
        -20, -30, -30, -40, -40, -30, -30, -20,
        -10, -20, -20, -20, -20, -20, -20, -10,
        20, 20, 0, 0, 0, 0, 20, 20,
        20, 30, 10, 0, 0, 10, 30, 20,
    ],
}
_KING_END = [
    -50, -40, -30, -20, -20, -30, -40, -50,
    -30, -20, -10, 0, 0, -10, -20, -30,
    -30, -10, 20, 30, 30, 20, -10, -30,
    -30, -10, 30, 40, 40, 30, -10, -30,
    -30, -10, 30, 40, 40, 30, -10, -30,
    -30, -10, 20, 30, 30, 20, -10, -30,
    -30, -30, 0, 0, 0, 0, -30, -30,
    -50, -30, -30, -30, -30, -30, -30, -50,
]


def _flip_table(src):
    # src index i: rank 8 - i//8, file i%8  →  python-chess square
    out = [0] * 64
    for i, v in enumerate(src):
        rank = 7 - i // 8
        file = i % 8
        out[rank * 8 + file] = v
    return out


PST_WHITE = {p: _flip_table(t) for p, t in _PST_SRC.items()}
PST_BLACK = {p: [PST_WHITE[p][chess.square_mirror(s)] for s in range(64)] for p in PST_WHITE}
KING_END_WHITE = _flip_table(_KING_END)
KING_END_BLACK = [KING_END_WHITE[chess.square_mirror(s)] for s in range(64)]

MATE = 100_000


def evaluate(board: chess.Board) -> int:
    """Static eval in centipawns from the side-to-move's perspective."""
    score = 0
    non_pawn = 0
    for piece_type in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN):
        non_pawn += (len(board.pieces(piece_type, chess.WHITE)) +
                     len(board.pieces(piece_type, chess.BLACK))) * PIECE_VALUE[piece_type]
    endgame = non_pawn <= 1300
    for sq, piece in board.piece_map().items():
        val = PIECE_VALUE[piece.piece_type]
        if piece.color == chess.WHITE:
            if piece.piece_type == chess.KING and endgame:
                val += KING_END_WHITE[sq]
            else:
                val += PST_WHITE[piece.piece_type][sq]
            score += val
        else:
            if piece.piece_type == chess.KING and endgame:
                val += KING_END_BLACK[sq]
            else:
                val += PST_BLACK[piece.piece_type][sq]
            score -= val
    # bishop pair
    if len(board.pieces(chess.BISHOP, chess.WHITE)) >= 2:
        score += 30
    if len(board.pieces(chess.BISHOP, chess.BLACK)) >= 2:
        score -= 30
    return score if board.turn == chess.WHITE else -score


class _Timeout(Exception):
    pass


class Searcher:
    def __init__(self, board: chess.Board, deadline: float, rng: random.Random):
        self.board = board
        self.deadline = deadline
        self.nodes = 0
        self.killers: Dict[int, list] = {}
        self.history: Dict[Tuple[int, int], int] = {}
        self.tt: Dict[object, Tuple[int, int, int, Optional[chess.Move]]] = {}
        self.rng = rng

    def _check_time(self):
        self.nodes += 1
        if self.nodes & 1023 == 0 and time.monotonic() > self.deadline:
            raise _Timeout()

    def _order(self, moves, ply, tt_move=None):
        board = self.board
        killers = self.killers.get(ply, [])

        def key(m: chess.Move):
            if tt_move is not None and m == tt_move:
                return -10_000_000
            s = 0
            if board.is_capture(m):
                victim = board.piece_type_at(m.to_square)
                if victim is None:  # en passant
                    victim = chess.PAWN
                attacker = board.piece_type_at(m.from_square) or chess.PAWN
                s -= 1_000_000 + PIECE_VALUE[victim] * 10 - PIECE_VALUE[attacker]
            elif m in killers:
                s -= 500_000
            else:
                s -= self.history.get((m.from_square, m.to_square), 0)
            if m.promotion:
                s -= 900_000
            return s

        return sorted(moves, key=key)

    def quiesce(self, alpha: int, beta: int, ply: int = 0, depth: int = 0) -> int:
        self._check_time()
        board = self.board
        if board.is_check():
            evasions = list(board.legal_moves)
            if not evasions:
                return -MATE + ply
            if depth >= 4:
                return evaluate(board)
            for m in self._order(evasions, 99):
                board.push(m)
                score = -self.quiesce(-beta, -alpha, ply + 1, depth + 1)
                board.pop()
                if score >= beta:
                    return beta
                if score > alpha:
                    alpha = score
            return alpha

        stand = evaluate(board)
        if stand >= beta:
            return beta
        if alpha < stand:
            alpha = stand
        if depth > 6:
            return stand
        captures = [m for m in board.legal_moves if board.is_capture(m) or m.promotion]
        for m in self._order(captures, 99):
            board.push(m)
            score = -self.quiesce(-beta, -alpha, ply + 1, depth + 1)
            board.pop()
            if score >= beta:
                return beta
            if score > alpha:
                alpha = score
        return alpha

    def negamax(self, depth: int, alpha: int, beta: int, ply: int) -> int:
        self._check_time()
        board = self.board
        if ply > 0:
            if board.is_repetition(2) or board.halfmove_clock >= 100:
                return 0
        key = board._transposition_key()
        entry = self.tt.get(key)
        tt_move = None
        if entry is not None:
            e_depth, e_score, e_flag, tt_move = entry
            if e_depth >= depth and ply > 0:
                if e_score > MATE - 1000:
                    e_score -= ply
                elif e_score < -MATE + 1000:
                    e_score += ply
                if e_flag == 0:
                    return e_score
                if e_flag == 1 and e_score >= beta:
                    return e_score
                if e_flag == -1 and e_score <= alpha:
                    return e_score

        moves = list(board.legal_moves)
        if not moves:
            if board.is_check():
                return -MATE + ply
            return 0
        in_check = board.is_check()
        if in_check and ply < 16:
            depth += 1
        if depth <= 0:
            return self.quiesce(alpha, beta, ply)

        best = -MATE * 2
        best_move = None
        orig_alpha = alpha
        for m in self._order(moves, ply, tt_move):
            board.push(m)
            score = -self.negamax(depth - 1, -beta, -alpha, ply + 1)
            board.pop()
            if score > best:
                best = score
                best_move = m
            if score > alpha:
                alpha = score
            if alpha >= beta:
                if not board.is_capture(m):
                    ks = self.killers.setdefault(ply, [])
                    if m not in ks:
                        ks.insert(0, m)
                        del ks[2:]
                    hk = (m.from_square, m.to_square)
                    self.history[hk] = self.history.get(hk, 0) + depth * depth
                break
        flag = 0 if orig_alpha < best < beta else (1 if best >= beta else -1)
        store_score = best
        if store_score > MATE - 1000:
            store_score += ply
        elif store_score < -MATE + 1000:
            store_score -= ply
        if len(self.tt) > 200_000:
            self.tt.clear()
        self.tt[key] = (depth, store_score, flag, best_move)
        return best

    def root(self, depth: int, noise: int) -> Tuple[Optional[chess.Move], int, list]:
        board = self.board
        entry = self.tt.get(board._transposition_key())
        tt_move = entry[3] if entry else None
        scored = []
        alpha = -MATE * 2
        for m in self._order(list(board.legal_moves), 0, tt_move):
            board.push(m)
            score = -self.negamax(depth - 1, -MATE * 2, -alpha + noise, 1)
            board.pop()
            scored.append((score, m))
            if score > alpha:
                alpha = score
        scored.sort(key=lambda x: -x[0])
        if not scored:
            return None, 0, []
        self.tt[board._transposition_key()] = (depth, scored[0][0], 0, scored[0][1])
        return scored[0][1], scored[0][0], scored


LEVELS = {
    # level: (max depth, seconds, noise centipawns, blunder chance)
    1: (1, 0.25, 220, 0.25),
    2: (3, 0.8, 50, 0.04),
    3: (5, 1.8, 0, 0.0),
}


def quiesce_evaluate(board: chess.Board, seconds: float = 0.08) -> int:
    """Tactically quiet eval from the side-to-move's perspective (avoids mid-exchange blunders)."""
    b = board.copy(stack=False)
    searcher = Searcher(b, time.monotonic() + seconds, random.Random(0))
    try:
        return searcher.quiesce(-MATE * 2, MATE * 2, ply=0, depth=0)
    except _Timeout:
        return evaluate(b)


def choose_move(board: chess.Board, level: int = 2, rng: Optional[random.Random] = None) -> chess.Move:
    """Pick a move for the side to move. Always returns a legal move."""
    rng = rng or random.Random()
    board = board.copy(stack=True)
    legal = list(board.legal_moves)
    if not legal:
        raise ValueError("no legal moves")
    if len(legal) == 1:
        return legal[0]
    max_depth, seconds, noise, blunder = LEVELS.get(level, LEVELS[2])
    if rng.random() < blunder:
        return rng.choice(legal)

    deadline = time.monotonic() + seconds
    searcher = Searcher(board, deadline, rng)
    best_move = legal[0]
    scored = []
    for depth in range(1, max_depth + 1):
        try:
            mv, _score, sc = searcher.root(depth, noise)
            if mv is not None:
                best_move, scored = mv, sc
        except _Timeout:
            break
        if time.monotonic() > deadline - seconds * 0.45:
            break  # next iteration would likely not finish

    if noise and scored:
        top = scored[0][0]
        if abs(top) < MATE // 2:
            near = [m for s, m in scored if s >= top - noise]
            return rng.choice(near)
    return best_move

"""Lightweight SQLite WAL store for Games Arena ratings, stats and match history.

Uses its own `arena_*` tables inside the bot's SQLite database (`DB_FILE`),
keeping zero coupling with legacy tables while sharing the same daily backup.
"""
from __future__ import annotations

import json
import math
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from config import DB_FILE

INITIAL_RATING = 1200


def tier_for(rating: int) -> Tuple[str, str]:
    """Return (tier_key, Persian label) for an Elo rating."""
    if rating >= 2000:
        return "master", "استاد بزرگ"
    if rating >= 1750:
        return "diamond", "الماس"
    if rating >= 1500:
        return "platinum", "پلاتینیوم"
    if rating >= 1320:
        return "gold", "طلایی"
    if rating >= 1150:
        return "silver", "نقره‌ای"
    return "bronze", "برنزی"


class ArenaStore:
    """Thread-safe SQLite store (WAL mode, per-thread connection)."""

    def __init__(self, db_file: Optional[str] = None):
        self.db_file = db_file or DB_FILE
        self._lock = threading.Lock()
        self._local = threading.local()
        self._init()

    def _conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.db_file, timeout=20, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            self._local.conn = c
        return c

    def _init(self) -> None:
        with self._lock:
            c = self._conn()
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS arena_players (
                    user_id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    last_scope TEXT NOT NULL DEFAULT 'global',
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS arena_ratings (
                    user_id INTEGER NOT NULL,
                    game TEXT NOT NULL,
                    rating INTEGER NOT NULL DEFAULT 1200,
                    peak_rating INTEGER NOT NULL DEFAULT 1200,
                    played INTEGER NOT NULL DEFAULT 0,
                    wins INTEGER NOT NULL DEFAULT 0,
                    losses INTEGER NOT NULL DEFAULT 0,
                    draws INTEGER NOT NULL DEFAULT 0,
                    streak INTEGER NOT NULL DEFAULT 0,
                    best_streak INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (user_id, game)
                );
                CREATE INDEX IF NOT EXISTS idx_arena_ratings_board
                    ON arena_ratings(game, rating DESC, wins DESC);
                CREATE TABLE IF NOT EXISTS arena_matches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    room_id TEXT NOT NULL,
                    game TEXT NOT NULL,
                    scope TEXT NOT NULL DEFAULT 'global',
                    rated INTEGER NOT NULL DEFAULT 1,
                    players_json TEXT NOT NULL,
                    winners_json TEXT NOT NULL,
                    draw INTEGER NOT NULL DEFAULT 0,
                    reason TEXT NOT NULL DEFAULT '',
                    summary TEXT NOT NULL DEFAULT '',
                    duration_s INTEGER NOT NULL DEFAULT 0,
                    finished_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_arena_matches_recent
                    ON arena_matches(finished_at DESC);
                CREATE TABLE IF NOT EXISTS arena_scope_members (
                    scope TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (scope, user_id)
                );
                """
            )
            c.commit()

    def touch_player(self, user_id: int, name: str, scope: str = "global") -> None:
        uid = int(user_id)
        if uid <= 0:
            # Never persist ephemeral browser guests into SQLite or group scopes.
            return
        now = time.time()
        clean = (name or f"کاربر {uid}").strip()[:64]
        with self._lock:
            c = self._conn()
            try:
                c.execute(
                    """INSERT INTO arena_players (user_id, name, last_scope, updated_at)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(user_id) DO UPDATE SET
                         name = excluded.name,
                         last_scope = excluded.last_scope,
                         updated_at = excluded.updated_at""",
                    (uid, clean, str(scope or "global"), now),
                )
                if scope and scope != "global":
                    c.execute(
                        """INSERT INTO arena_scope_members (scope, user_id, updated_at)
                           VALUES (?, ?, ?)
                           ON CONFLICT(scope, user_id) DO UPDATE SET updated_at = excluded.updated_at""",
                        (str(scope), uid, now),
                    )
                c.commit()
            except Exception:
                c.rollback()
                raise

    def get_player_rating(self, user_id: int, game: str) -> int:
        """Fast single-row rating lookup (no match-history scan)."""
        uid = int(user_id)
        if uid <= 0:
            return INITIAL_RATING
        c = self._conn()
        row = c.execute(
            "SELECT rating FROM arena_ratings WHERE user_id = ? AND game = ?",
            (uid, game),
        ).fetchone()
        return int(row["rating"]) if row else INITIAL_RATING

    def _get_rating_row(self, c: sqlite3.Connection, user_id: int, game: str) -> Dict[str, int]:
        row = c.execute(
            "SELECT rating, peak_rating, played, wins, losses, draws, streak, best_streak "
            "FROM arena_ratings WHERE user_id = ? AND game = ?",
            (int(user_id), game),
        ).fetchone()
        if not row:
            return {
                "rating": INITIAL_RATING,
                "peak_rating": INITIAL_RATING,
                "played": 0,
                "wins": 0,
                "losses": 0,
                "draws": 0,
                "streak": 0,
                "best_streak": 0,
            }
        return dict(row)

    def get_player_rating(self, user_id: int, game: str) -> int:
        """Return the player's current Elo rating for `game` (defaults to INITIAL_RATING)."""
        if int(user_id) <= 0:
            return INITIAL_RATING
        with self._lock, self._conn() as c:
            row = c.execute(
                "SELECT rating FROM arena_ratings WHERE user_id = ? AND game = ?",
                (int(user_id), str(game)),
            ).fetchone()
            return int(row["rating"]) if row else INITIAL_RATING

    def record_match(
        self,
        *,
        room_id: str,
        game: str,
        scope: str,
        rated: bool,
        seats: List[Dict[str, Any]],
        winner_seats: List[int],
        draw: bool,
        reason: str,
        summary: str,
        duration_s: int,
        abandoned_uids: Optional[set[int]] = None,
    ) -> Dict[int, Dict[str, int]]:
        """Persist match + update Elo/stats for real Telegram human participants.

        Returns `{user_id: {"before": int, "after": int, "delta": int}}`.
        """
        now = time.time()
        deltas: Dict[int, Dict[str, int]] = {}
        abandoned = {int(u) for u in (abandoned_uids or set())}
        humans = [s for s in seats if not s.get("bot") and s.get("user_id")]
        real_humans = [s for s in humans if int(s["user_id"]) > 0]
        has_guest = any(int(s["user_id"]) <= 0 for s in humans)

        with self._lock:
            c = self._conn()
            try:
                # Ensure real Telegram player names (and group membership) exist
                for s in real_humans:
                    uid = int(s["user_id"])
                    c.execute(
                        """INSERT INTO arena_players (user_id, name, last_scope, updated_at)
                           VALUES (?, ?, ?, ?)
                           ON CONFLICT(user_id) DO UPDATE SET name = excluded.name, updated_at = excluded.updated_at""",
                        (uid, str(s.get("name") or f"کاربر {uid}")[:64], scope or "global", now),
                    )
                    if scope and scope != "global" and reason != "aborted":
                        c.execute(
                            """INSERT INTO arena_scope_members (scope, user_id, updated_at)
                               VALUES (?, ?, ?)
                               ON CONFLICT(scope, user_id) DO UPDATE SET updated_at = excluded.updated_at""",
                            (str(scope), uid, now),
                        )

                # Compute Elo only for rated games with >= 2 distinct real Telegram humans
                # (guest games & vs-bot games are strictly unrated and never inflate PvP stats)
                distinct_humans = {int(s["user_id"]) for s in real_humans}
                apply_elo = rated and (not has_guest) and len(distinct_humans) >= 2 and reason != "aborted"

                # Gather current rows for real Telegram players
                cur_rows: Dict[int, Dict[str, int]] = {}
                for s in real_humans:
                    uid = int(s["user_id"])
                    if uid not in cur_rows:
                        cur_rows[uid] = self._get_rating_row(c, uid, game)

                if apply_elo:
                    winner_uids = {
                        int(s["user_id"])
                        for s in real_humans
                        if s["seat"] in winner_seats and int(s["user_id"]) not in abandoned
                    }
                    loser_uids = {
                        int(s["user_id"])
                        for s in real_humans
                        if s["seat"] not in winner_seats or int(s["user_id"]) in abandoned
                    }
                    is_team_4p = (not draw) and len(distinct_humans) == 4 and len(winner_uids) == 2 and len(loser_uids) == 2
                    is_ffa_multi = (not draw) and len(distinct_humans) >= 3 and not is_team_4p
                    if winner_uids:
                        w_avg = sum(cur_rows[u]["rating"] for u in winner_uids) / len(winner_uids)
                    else:
                        w_avg = sum(cur_rows[u]["rating"] for u in distinct_humans) / len(distinct_humans)
                    if loser_uids:
                        l_avg = sum(cur_rows[u]["rating"] for u in loser_uids) / len(loser_uids)
                    else:
                        l_avg = sum(cur_rows[u]["rating"] for u in distinct_humans) / len(distinct_humans)

                for s in real_humans:
                    uid = int(s["user_id"])
                    row = cur_rows[uid]
                    before = row["rating"]
                    if not apply_elo:
                        deltas[uid] = {"before": before, "after": before, "delta": 0}
                        continue

                    forced_loss = uid in abandoned
                    is_win = (not draw) and (not forced_loss) and (s["seat"] in winner_seats)
                    is_loss = forced_loss or ((not draw) and (s["seat"] not in winner_seats))
                    k = 32 if row["played"] < 20 else 24

                    if draw and not forced_loss:
                        opps = [o for o in distinct_humans if o != uid]
                        opp_avg = sum(cur_rows[o]["rating"] for o in opps) / len(opps) if opps else before
                        expected = 1.0 / (1.0 + math.pow(10.0, (opp_avg - before) / 400.0))
                        delta = round(k * (0.5 - expected))
                    elif is_ffa_multi:
                        # Zero-sum pairwise Elo across all opponents (prevents 3P Elo deflation)
                        opps = [o for o in distinct_humans if o != uid]
                        total_diff = 0.0
                        for o in opps:
                            exp_o = 1.0 / (1.0 + math.pow(10.0, (cur_rows[o]["rating"] - before) / 400.0))
                            o_won = o in winner_uids
                            if is_win and not o_won:
                                sc_o = 1.0
                            elif (not is_win) and o_won:
                                sc_o = 0.0
                            else:
                                sc_o = 0.5
                            total_diff += sc_o - exp_o
                        delta = round((k / max(1, len(opps))) * total_diff)
                        if is_win and delta < 4:
                            delta = 4
                        if is_loss and delta > -2:
                            delta = -2
                    elif is_team_4p:
                        # Compare team average vs opposing team average
                        my_avg = w_avg if is_win else l_avg
                        opp_avg = l_avg if is_win else w_avg
                        expected = 1.0 / (1.0 + math.pow(10.0, (opp_avg - my_avg) / 400.0))
                        score = 1.0 if is_win else 0.0
                        delta = round(k * (score - expected))
                        if is_win and delta < 4:
                            delta = 4
                        if is_loss and delta > -4:
                            delta = -4
                    else:
                        opp_avg = l_avg if is_win else w_avg
                        expected = 1.0 / (1.0 + math.pow(10.0, (opp_avg - before) / 400.0))
                        score = 1.0 if is_win else 0.0
                        delta = round(k * (score - expected))
                        if is_win and delta < 4:
                            delta = 4
                        if is_loss and delta > -4:
                            delta = -4

                    after = max(400, before + delta)
                    played = row["played"] + 1
                    wins = row["wins"] + (1 if is_win else 0)
                    losses = row["losses"] + (1 if is_loss else 0)
                    draws = row["draws"] + (1 if (draw and not forced_loss) else 0)
                    streak = (row["streak"] + 1) if is_win else (0 if is_loss else row["streak"])
                    best_streak = max(row["best_streak"], streak)
                    peak = max(row["peak_rating"], after)

                    c.execute(
                        """INSERT INTO arena_ratings
                           (user_id, game, rating, peak_rating, played, wins, losses, draws, streak, best_streak, updated_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                           ON CONFLICT(user_id, game) DO UPDATE SET
                             rating = excluded.rating,
                             peak_rating = excluded.peak_rating,
                             played = excluded.played,
                             wins = excluded.wins,
                             losses = excluded.losses,
                             draws = excluded.draws,
                             streak = excluded.streak,
                             best_streak = excluded.best_streak,
                             updated_at = excluded.updated_at""",
                        (uid, game, after, peak, played, wins, losses, draws, streak, best_streak, now),
                    )
                    deltas[uid] = {"before": before, "after": after, "delta": after - before}

                if reason != "aborted" and real_humans:
                    c.execute(
                        """INSERT INTO arena_matches
                           (room_id, game, scope, rated, players_json, winners_json, draw, reason, summary, duration_s, finished_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            room_id,
                            game,
                            scope or "global",
                            1 if apply_elo else 0,
                            json.dumps(
                                [
                                    {
                                        "seat": s["seat"],
                                        "user_id": s.get("user_id"),
                                        "name": s.get("name"),
                                        "bot": bool(s.get("bot")),
                                    }
                                    for s in seats
                                ],
                                ensure_ascii=False,
                            ),
                            json.dumps(winner_seats),
                            1 if draw else 0,
                            reason,
                            summary,
                            max(0, int(duration_s)),
                            now,
                        ),
                    )
                c.commit()
            except Exception:
                c.rollback()
                raise
        return deltas

    def player_profile(self, user_id: int) -> Dict[str, Any]:
        c = self._conn()
        p = c.execute(
            "SELECT user_id, name FROM arena_players WHERE user_id = ?", (int(user_id),)
        ).fetchone()
        rows = c.execute(
            "SELECT game, rating, peak_rating, played, wins, losses, draws, streak, best_streak "
            "FROM arena_ratings WHERE user_id = ?",
            (int(user_id),),
        ).fetchall()
        by_game: Dict[str, Any] = {}
        totals = {"played": 0, "wins": 0, "losses": 0, "draws": 0, "best_streak": 0}
        for r in rows:
            tier_key, tier_label = tier_for(r["rating"])
            by_game[r["game"]] = {
                "rating": r["rating"],
                "peak": r["peak_rating"],
                "tier": tier_key,
                "tier_label": tier_label,
                "played": r["played"],
                "wins": r["wins"],
                "losses": r["losses"],
                "draws": r["draws"],
                "streak": r["streak"],
                "best_streak": r["best_streak"],
            }
            totals["played"] += r["played"]
            totals["wins"] += r["wins"]
            totals["losses"] += r["losses"]
            totals["draws"] += r["draws"]
            totals["best_streak"] = max(totals["best_streak"], r["best_streak"])

        # Recent matches involving this user (last 12, filtered in SQL so busy servers don't drop older history)
        uid_int = int(user_id)
        recent_rows = c.execute(
            "SELECT id, game, players_json, winners_json, draw, reason, summary, duration_s, finished_at "
            "FROM arena_matches WHERE players_json LIKE ? ORDER BY finished_at DESC LIMIT 60",
            (f"%{uid_int}%",),
        ).fetchall()
        recent: List[Dict[str, Any]] = []
        for mr in recent_rows:
            players = json.loads(mr["players_json"])
            mine = next((pl for pl in players if pl.get("user_id") == uid_int), None)
            if not mine:
                continue
            winners = json.loads(mr["winners_json"])
            outcome = "draw" if mr["draw"] else ("win" if mine["seat"] in winners else "loss")
            recent.append(
                {
                    "id": mr["id"],
                    "game": mr["game"],
                    "outcome": outcome,
                    "reason": mr["reason"],
                    "summary": mr["summary"],
                    "players": players,
                    "duration_s": mr["duration_s"],
                    "finished_at": mr["finished_at"],
                }
            )
            if len(recent) >= 12:
                break

        badges: List[Dict[str, str]] = []
        if totals["played"] >= 1:
            badges.append({"id": "first_game", "emoji": "🌱", "label": "شروع‌کننده"})
        if totals["best_streak"] >= 3:
            badges.append({"id": "streak3", "emoji": "🔥", "label": "روی دور برد (۳+)"})
        if totals["best_streak"] >= 5:
            badges.append({"id": "streak5", "emoji": "⚡", "label": "شکست‌ناپذیر (۵+)"})
        if totals["wins"] >= 10:
            badges.append({"id": "veteran", "emoji": "🏆", "label": "قهرمان کهنه‌کار"})
        if by_game.get("hokm") and (by_game["hokm"]["rating"] >= 1300 or by_game["hokm"]["wins"] >= 5):
            badges.append({"id": "hokm_master", "emoji": "👑", "label": "استاد حکم"})
        if by_game.get("chess") and (by_game["chess"]["rating"] >= 1300 or by_game["chess"]["wins"] >= 5):
            badges.append({"id": "chess_master", "emoji": "♟️", "label": "استاد شطرنج"})
        if by_game.get("billiards") and (by_game["billiards"]["rating"] >= 1300 or by_game["billiards"]["wins"] >= 5):
            badges.append({"id": "billiards_master", "emoji": "🎱", "label": "استاد بیلیارد"})
        if by_game.get("ludo") and (by_game["ludo"]["rating"] >= 1300 or by_game["ludo"]["wins"] >= 5):
            badges.append({"id": "ludo_master", "emoji": "🎲", "label": "پادشاه منچ"})
        if by_game.get("snakes") and (by_game["snakes"]["rating"] >= 1300 or by_game["snakes"]["wins"] >= 5):
            badges.append({"id": "snakes_master", "emoji": "🍎", "label": "فاتح سیب ریوک"})
        if len(by_game) >= 3:
            badges.append({"id": "all_rounder", "emoji": "🎯", "label": "همه‌فن‌حریف"})

        return {
            "user_id": int(user_id),
            "name": p["name"] if p else f"کاربر {user_id}",
            "totals": totals,
            "games": by_game,
            "badges": badges,
            "recent": recent,
        }

    def leaderboard(
        self,
        game: str = "overall",
        scope: str = "global",
        user_id: Optional[int] = None,
        limit: int = 25,
    ) -> Dict[str, Any]:
        c = self._conn()
        limit = max(1, min(50, int(limit)))
        scoped = bool(scope and scope != "global")

        if game == "overall":
            if scoped:
                sql = """
                    SELECT p.user_id, p.name,
                           CAST(ROUND(AVG(r.rating)) AS INTEGER) AS rating,
                           SUM(r.played) AS played,
                           SUM(r.wins) AS wins
                    FROM arena_ratings r
                    JOIN arena_players p ON p.user_id = r.user_id
                    JOIN arena_scope_members m ON m.user_id = r.user_id AND m.scope = ?
                    WHERE r.played > 0 AND r.user_id > 0
                    GROUP BY p.user_id
                    ORDER BY rating DESC, wins DESC
                    LIMIT ?
                """
                rows = c.execute(sql, (scope, limit)).fetchall()
            else:
                sql = """
                    SELECT p.user_id, p.name,
                           CAST(ROUND(AVG(r.rating)) AS INTEGER) AS rating,
                           SUM(r.played) AS played,
                           SUM(r.wins) AS wins
                    FROM arena_ratings r
                    JOIN arena_players p ON p.user_id = r.user_id
                    WHERE r.played > 0 AND r.user_id > 0
                    GROUP BY p.user_id
                    ORDER BY rating DESC, wins DESC
                    LIMIT ?
                """
                rows = c.execute(sql, (limit,)).fetchall()
        else:
            if scoped:
                sql = """
                    SELECT p.user_id, p.name, r.rating, r.played, r.wins
                    FROM arena_ratings r
                    JOIN arena_players p ON p.user_id = r.user_id
                    JOIN arena_scope_members m ON m.user_id = r.user_id AND m.scope = ?
                    WHERE r.game = ? AND r.played > 0 AND r.user_id > 0
                    ORDER BY r.rating DESC, r.wins DESC
                    LIMIT ?
                """
                rows = c.execute(sql, (scope, game, limit)).fetchall()
            else:
                sql = """
                    SELECT p.user_id, p.name, r.rating, r.played, r.wins
                    FROM arena_ratings r
                    JOIN arena_players p ON p.user_id = r.user_id
                    WHERE r.game = ? AND r.played > 0 AND r.user_id > 0
                    ORDER BY r.rating DESC, r.wins DESC
                    LIMIT ?
                """
                rows = c.execute(sql, (game, limit)).fetchall()

        out = []
        you = None
        for idx, r in enumerate(rows, start=1):
            tier_key, tier_label = tier_for(r["rating"])
            item = {
                "rank": idx,
                "user_id": r["user_id"],
                "name": r["name"],
                "rating": r["rating"],
                "tier": tier_key,
                "tier_label": tier_label,
                "played": r["played"],
                "wins": r["wins"],
            }
            out.append(item)
            if user_id is not None and r["user_id"] == int(user_id):
                you = item

        if user_id is not None and int(user_id) > 0 and you is None:
            uid_int = int(user_id)
            in_scope = True
            if scoped:
                in_scope = bool(
                    c.execute(
                        "SELECT 1 FROM arena_scope_members WHERE scope = ? AND user_id = ?",
                        (scope, uid_int),
                    ).fetchone()
                )
            if in_scope:
                p_row = c.execute(
                    "SELECT name FROM arena_players WHERE user_id = ?", (uid_int,)
                ).fetchone()
                p_name = p_row["name"] if p_row else f"کاربر {uid_int}"
                if game == "overall":
                    me = c.execute(
                        "SELECT CAST(ROUND(AVG(rating)) AS INTEGER) AS rating, "
                        "SUM(played) AS played, SUM(wins) AS wins "
                        "FROM arena_ratings WHERE user_id = ? AND played > 0",
                        (uid_int,),
                    ).fetchone()
                    if me and me["played"]:
                        if scoped:
                            higher = c.execute(
                                """
                                SELECT COUNT(*) FROM (
                                    SELECT r.user_id,
                                           CAST(ROUND(AVG(r.rating)) AS INTEGER) AS rating,
                                           SUM(r.wins) AS wins
                                    FROM arena_ratings r
                                    JOIN arena_scope_members m ON m.user_id = r.user_id AND m.scope = ?
                                    WHERE r.played > 0 AND r.user_id > 0
                                    GROUP BY r.user_id
                                ) t
                                WHERE t.rating > ? OR (t.rating = ? AND t.wins > ?)
                                """,
                                (scope, me["rating"], me["rating"], me["wins"]),
                            ).fetchone()[0]
                        else:
                            higher = c.execute(
                                """
                                SELECT COUNT(*) FROM (
                                    SELECT user_id,
                                           CAST(ROUND(AVG(rating)) AS INTEGER) AS rating,
                                           SUM(wins) AS wins
                                    FROM arena_ratings
                                    WHERE played > 0 AND user_id > 0
                                    GROUP BY user_id
                                ) t
                                WHERE t.rating > ? OR (t.rating = ? AND t.wins > ?)
                                """,
                                (me["rating"], me["rating"], me["wins"]),
                            ).fetchone()[0]
                        tier_key, tier_label = tier_for(me["rating"])
                        you = {
                            "rank": int(higher) + 1,
                            "user_id": uid_int,
                            "name": p_name,
                            "rating": me["rating"],
                            "tier": tier_key,
                            "tier_label": tier_label,
                            "played": me["played"],
                            "wins": me["wins"],
                        }
                else:
                    me = c.execute(
                        "SELECT rating, played, wins FROM arena_ratings WHERE user_id = ? AND game = ?",
                        (uid_int, game),
                    ).fetchone()
                    if me and me["played"] > 0:
                        if scoped:
                            higher = c.execute(
                                """SELECT COUNT(*) FROM arena_ratings r
                                   JOIN arena_scope_members m ON m.user_id = r.user_id AND m.scope = ?
                                   WHERE r.game = ? AND r.played > 0 AND r.user_id > 0
                                     AND (r.rating > ? OR (r.rating = ? AND r.wins > ?))""",
                                (scope, game, me["rating"], me["rating"], me["wins"]),
                            ).fetchone()[0]
                        else:
                            higher = c.execute(
                                """SELECT COUNT(*) FROM arena_ratings
                                   WHERE game = ? AND played > 0 AND user_id > 0
                                     AND (rating > ? OR (rating = ? AND wins > ?))""",
                                (game, me["rating"], me["rating"], me["wins"]),
                            ).fetchone()[0]
                        tier_key, tier_label = tier_for(me["rating"])
                        you = {
                            "rank": int(higher) + 1,
                            "user_id": uid_int,
                            "name": p_name,
                            "rating": me["rating"],
                            "tier": tier_key,
                            "tier_label": tier_label,
                            "played": me["played"],
                            "wins": me["wins"],
                        }

        return {"game": game, "scope": scope, "rows": out, "you": you}


arena_store = ArenaStore()

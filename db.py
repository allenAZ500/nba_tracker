import sqlite3
from pathlib import Path
from typing import Iterator

DB_PATH = Path(__file__).parent / "nba_tracker.db"

SCORE_COLUMNS: dict[str, str] = {
    "away_q1": "INTEGER NOT NULL DEFAULT 0",
    "away_q2": "INTEGER NOT NULL DEFAULT 0",
    "away_q3": "INTEGER NOT NULL DEFAULT 0",
    "away_q4": "INTEGER NOT NULL DEFAULT 0",
    "away_tot": "INTEGER NOT NULL DEFAULT 0",
    "home_q1": "INTEGER NOT NULL DEFAULT 0",
    "home_q2": "INTEGER NOT NULL DEFAULT 0",
    "home_q3": "INTEGER NOT NULL DEFAULT 0",
    "home_q4": "INTEGER NOT NULL DEFAULT 0",
    "home_tot": "INTEGER NOT NULL DEFAULT 0",
    "game_tot": "INTEGER NOT NULL DEFAULT 0",
}

QUARTER_META_COLUMNS: dict[str, str] = {
    "q1_tot": "INTEGER NOT NULL DEFAULT 0",
    "q2_tot": "INTEGER NOT NULL DEFAULT 0",
    "q3_tot": "INTEGER NOT NULL DEFAULT 0",
    "q4_tot": "INTEGER NOT NULL DEFAULT 0",
    "q1_diff": "INTEGER NOT NULL DEFAULT 0",
    "q2_diff": "INTEGER NOT NULL DEFAULT 0",
    "q3_diff": "INTEGER NOT NULL DEFAULT 0",
    "q4_diff": "INTEGER NOT NULL DEFAULT 0",
}

DIFF_COLUMNS: dict[str, str] = {
    "away_1h": "INTEGER NOT NULL DEFAULT 0",
    "home_1h": "INTEGER NOT NULL DEFAULT 0",
    "away_2h": "INTEGER NOT NULL DEFAULT 0",
    "home_2h": "INTEGER NOT NULL DEFAULT 0",
    "diff_1h": "INTEGER NOT NULL DEFAULT 0",
    "diff_2h": "INTEGER NOT NULL DEFAULT 0",
    "diff_q3": "INTEGER NOT NULL DEFAULT 0",
    "diff_q4": "INTEGER NOT NULL DEFAULT 0",
    "diff_q3_q4": "INTEGER NOT NULL DEFAULT 0",
}


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def recompute_differentials(conn: sqlite3.Connection) -> None:
    """Keep per-quarter, half, and Q3/Q4 totals and differentials synced with quarter columns."""
    conn.execute(
        """
        UPDATE games
        SET
            q1_tot     = away_q1 + home_q1,
            q2_tot     = away_q2 + home_q2,
            q3_tot     = away_q3 + home_q3,
            q4_tot     = away_q4 + home_q4,
            q1_diff    = away_q1 - home_q1,
            q2_diff    = away_q2 - home_q2,
            q3_diff    = away_q3 - home_q3,
            q4_diff    = away_q4 - home_q4,
            away_1h    = away_q1 + away_q2,
            home_1h    = home_q1 + home_q2,
            away_2h    = away_q3 + away_q4,
            home_2h    = home_q3 + home_q4,
            diff_1h    = (away_q1 + away_q2) - (home_q1 + home_q2),
            diff_2h    = (away_q3 + away_q4) - (home_q3 + home_q4),
            diff_q3    = away_q3 - home_q3,
            diff_q4    = away_q4 - home_q4,
            diff_q3_q4 = (away_q3 + away_q4) - (home_q3 + home_q4);
        """
    )


def init_db() -> None:
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS games (
                game_id TEXT PRIMARY KEY,
                league_tag TEXT NOT NULL,
                status TEXT NOT NULL,
                start_time_mst TEXT,
                start_time_utc TEXT,
                away_team TEXT NOT NULL,
                away_q1 INTEGER NOT NULL DEFAULT 0,
                away_q2 INTEGER NOT NULL DEFAULT 0,
                away_q3 INTEGER NOT NULL DEFAULT 0,
                away_q4 INTEGER NOT NULL DEFAULT 0,
                away_tot INTEGER NOT NULL DEFAULT 0,
                home_team TEXT NOT NULL,
                home_q1 INTEGER NOT NULL DEFAULT 0,
                home_q2 INTEGER NOT NULL DEFAULT 0,
                home_q3 INTEGER NOT NULL DEFAULT 0,
                home_q4 INTEGER NOT NULL DEFAULT 0,
                home_tot INTEGER NOT NULL DEFAULT 0,
                game_tot INTEGER NOT NULL DEFAULT 0,
                q1_tot INTEGER NOT NULL DEFAULT 0,
                q2_tot INTEGER NOT NULL DEFAULT 0,
                q3_tot INTEGER NOT NULL DEFAULT 0,
                q4_tot INTEGER NOT NULL DEFAULT 0,
                q1_diff INTEGER NOT NULL DEFAULT 0,
                q2_diff INTEGER NOT NULL DEFAULT 0,
                q3_diff INTEGER NOT NULL DEFAULT 0,
                q4_diff INTEGER NOT NULL DEFAULT 0,
                away_1h INTEGER NOT NULL DEFAULT 0,
                home_1h INTEGER NOT NULL DEFAULT 0,
                away_2h INTEGER NOT NULL DEFAULT 0,
                home_2h INTEGER NOT NULL DEFAULT 0,
                diff_1h INTEGER NOT NULL DEFAULT 0,
                diff_2h INTEGER NOT NULL DEFAULT 0,
                diff_q3 INTEGER NOT NULL DEFAULT 0,
                diff_q4 INTEGER NOT NULL DEFAULT 0,
                diff_q3_q4 INTEGER NOT NULL DEFAULT 0,
                arena TEXT NOT NULL,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
            """
        )

        existing_cols = {
            row["name"] for row in conn.execute("PRAGMA table_info(games);").fetchall()
        }
        if "start_time_mst" not in existing_cols:
            conn.execute("ALTER TABLE games ADD COLUMN start_time_mst TEXT;")
        if "start_time_utc" not in existing_cols:
            conn.execute("ALTER TABLE games ADD COLUMN start_time_utc TEXT;")

        all_new_cols = {**SCORE_COLUMNS, **QUARTER_META_COLUMNS, **DIFF_COLUMNS}
        for col_name, col_def in all_new_cols.items():
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE games ADD COLUMN {col_name} {col_def};")

        if {"away_score", "home_score"}.issubset(existing_cols):
            conn.execute(
                """
                UPDATE games
                SET away_tot = COALESCE(NULLIF(away_tot, 0), away_score),
                    home_tot = COALESCE(NULLIF(home_tot, 0), home_score),
                    game_tot = COALESCE(
                        NULLIF(game_tot, 0),
                        COALESCE(NULLIF(away_tot, 0), away_score) + COALESCE(NULLIF(home_tot, 0), home_score)
                    );
                """
            )

        recompute_differentials(conn)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_games_start_mst ON games(start_time_mst);")


def get_db() -> Iterator[sqlite3.Connection]:
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()

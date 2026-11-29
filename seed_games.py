from db import get_connection, init_db

# Tuple layout:
# (
#   game_id, league_tag, status, start_time_mst, start_time_utc,
#   away_team, away_q1, away_q2, away_q3, away_q4, away_tot,
#   home_team, home_q1, home_q2, home_q3, home_q4, home_tot,
#   game_tot, arena,
# )
GAMES_2026_11_25 = [
    (
        "20261125_MIA_PHI",
        "NBA Cup • Group Stage",
        "FINAL",
        "2026-11-25T15:00:00-07:00",
        "2026-11-25T22:00:00Z",
        "Miami Heat", 0, 0, 0, 0, 104,
        "Philadelphia 76ers", 0, 0, 0, 0, 111,
        215,
        "Xfinity Mobile Arena",
    ),
    (
        "20261125_CHI_CHA",
        "NBA Cup • Group Stage",
        "FINAL",
        "2026-11-25T17:00:00-07:00",
        "2026-11-26T00:00:00Z",
        "Chicago Bulls", 0, 0, 0, 0, 107,
        "Charlotte Hornets", 0, 0, 0, 0, 105,
        212,
        "Spectrum Center",
    ),
    (
        "20261125_CLE_NYK",
        "NBA Cup • Group Stage",
        "FINAL",
        "2026-11-25T17:30:00-07:00",
        "2026-11-26T00:30:00Z",
        "Cleveland Cavaliers", 0, 0, 0, 0, 102,
        "New York Knicks", 0, 0, 0, 0, 121,
        223,
        "Madison Square Garden",
    ),
    (
        "20261125_MIN_OKC",
        "NBA Cup • Group Stage",
        "FINAL",
        "2026-11-25T17:30:00-07:00",
        "2026-11-26T00:30:00Z",
        "Minnesota Timberwolves", 26, 21, 40, 26, 113,
        "Oklahoma City Thunder", 16, 37, 30, 23, 106,
        219,
        "Paycom Center",
    ),
    (
        "20261125_LAC_MEM",
        "NBA Cup • Group Stage",
        "FINAL",
        "2026-11-25T18:00:00-07:00",
        "2026-11-26T01:00:00Z",
        "LA Clippers", 0, 0, 0, 0, 97,
        "Memphis Grizzlies", 0, 0, 0, 0, 115,
        212,
        "FedExForum",
    ),
    (
        "20261125_BKN_MIL",
        "NBA Cup • Group Stage",
        "FINAL",
        "2026-11-25T18:00:00-07:00",
        "2026-11-26T01:00:00Z",
        "Brooklyn Nets", 28, 23, 26, 27, 104,
        "Milwaukee Bucks", 24, 23, 24, 26, 97,
        201,
        "Fiserv Forum",
    ),
    (
        "20261125_PHX_HOU",
        "NBA Cup • Group Stage",
        "FINAL",
        "2026-11-25T18:30:00-07:00",
        "2026-11-26T01:30:00Z",
        "Phoenix Suns", 0, 0, 0, 0, 104,
        "Houston Rockets", 0, 0, 0, 0, 116,
        220,
        "Toyota Center",
    ),
    (
        "20261125_SAS_POR",
        "NBA Cup • Group Stage",
        "FINAL",
        "2026-11-25T20:00:00-07:00",
        "2026-11-26T03:00:00Z",
        "San Antonio Spurs", 0, 0, 0, 0, 111,
        "Portland Trail Blazers", 0, 0, 0, 0, 116,
        227,
        "Moda Center",
    ),
    (
        "20261125_SAC_GSW",
        "NBA Cup • Group Stage",
        "FINAL",
        "2026-11-25T20:00:00-07:00",
        "2026-11-26T03:00:00Z",
        "Sacramento Kings", 0, 0, 0, 0, 110,
        "Golden State Warriors", 0, 0, 0, 0, 129,
        239,
        "Chase Center",
    ),
]


def seed() -> None:
    init_db()
    with get_connection() as conn:
        conn.executemany(
            """
            INSERT INTO games (
                game_id, league_tag, status, start_time_mst, start_time_utc,
                away_team, away_q1, away_q2, away_q3, away_q4, away_tot,
                home_team, home_q1, home_q2, home_q3, home_q4, home_tot,
                game_tot, arena
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(game_id) DO UPDATE SET
                league_tag     = excluded.league_tag,
                status         = excluded.status,
                start_time_mst = excluded.start_time_mst,
                start_time_utc = excluded.start_time_utc,
                away_team      = excluded.away_team,
                away_q1        = excluded.away_q1,
                away_q2        = excluded.away_q2,
                away_q3        = excluded.away_q3,
                away_q4        = excluded.away_q4,
                away_tot       = excluded.away_tot,
                home_team      = excluded.home_team,
                home_q1        = excluded.home_q1,
                home_q2        = excluded.home_q2,
                home_q3        = excluded.home_q3,
                home_q4        = excluded.home_q4,
                home_tot       = excluded.home_tot,
                game_tot       = excluded.game_tot,
                arena          = excluded.arena,
                updated_at     = CURRENT_TIMESTAMP;
            """,
            GAMES_2026_11_25,
        )
    print(f"Upserted {len(GAMES_2026_11_25)} games with q1, q2, q3, q4, and tot columns.")


if __name__ == "__main__":
    seed()

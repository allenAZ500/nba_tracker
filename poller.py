import json
import logging
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from nba_api.live.nba.endpoints import boxscore, playbyplay

DB_PATH = Path(__file__).parent / "nba_tracker.db"
TARGET_GAME_ID = "0022600070"  # DAL @ PHX (Nov 27, 2026)
POLL_INTERVAL = 15

logging.basicConfig(
    stream=sys.stdout,
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    force=True,
)


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.row_factory = sqlite3.Row
    return conn


def get_quarters(team: dict) -> tuple[int, int, int, int]:
    periods = {p["period"]: p["score"] for p in team.get("periods", [])}
    return (
        periods.get(1, 0),
        periods.get(2, 0),
        periods.get(3, 0),
        periods.get(4, 0),
    )


def get_top_scorers(team: dict, limit: int = 5) -> list[dict[str, int | str]]:
    """Return top N scorers sorted by points descending."""
    players = []
    for p in team.get("players", []):
        stats = p.get("statistics", {})
        pts = int(stats.get("points", 0))
        if pts <= 0 and p.get("played") != "1":
            continue
        name = p.get("nameI") or f"{p.get('firstName', '')[:1]}. {p.get('familyName', '')}".strip()
        players.append({"name": name, "pts": pts})
    players.sort(key=lambda x: x["pts"], reverse=True)
    return players[:limit]


def calc_efg_from_counts(fgm: int, tpm: int, fga: int) -> float:
    if fga <= 0:
        return 0.0
    return round(((fgm + 0.5 * tpm) / fga) * 100.0, 1)


def calc_efg(stats: dict) -> float:
    return calc_efg_from_counts(
        int(stats.get("fieldGoalsMade", 0)),
        int(stats.get("threePointersMade", 0)),
        int(stats.get("fieldGoalsAttempted", 0)),
    )


def reconcile_quarters(q_counts: list[int], official_total: int) -> list[int]:
    current_sum = sum(q_counts)
    if current_sum == official_total:
        return q_counts
    if official_total <= 0:
        return [0, 0, 0, 0]
    if current_sum == 0:
        base, rem = divmod(official_total, 4)
        out = [base] * 4
        for i in range(rem):
            out[i] += 1
        return out

    scaled = [int(round(x * official_total / current_sum)) for x in q_counts]
    diff = official_total - sum(scaled)
    if diff != 0:
        idx = max(range(4), key=lambda i: scaled[i])
        scaled[idx] = max(0, scaled[idx] + diff)
    return scaled


def get_pbp_metrics(
    game_id: str,
    away_team_id: int,
    home_team_id: int,
    away_oreb_tot: int,
    home_oreb_tot: int,
    away_tov_tot: int,
    home_tov_tot: int,
    away_fta_tot: int,
    home_fta_tot: int,
) -> tuple[list[int], list[int], list[int], list[int], list[int], list[int], float, float]:
    away_oreb_q = [0, 0, 0, 0]
    home_oreb_q = [0, 0, 0, 0]
    away_tov_q = [0, 0, 0, 0]
    home_tov_q = [0, 0, 0, 0]
    away_fta_q = [0, 0, 0, 0]
    home_fta_q = [0, 0, 0, 0]

    away_1h_shots = [0, 0, 0]
    home_1h_shots = [0, 0, 0]

    try:
        actions = playbyplay.PlayByPlay(game_id=game_id).get_dict()["game"]["actions"]
        for act in actions:
            period = int(act.get("period", 0))
            if not (1 <= period <= 4):
                continue
            tid = act.get("teamId")
            action_type = act.get("actionType")

            if (
                action_type == "rebound"
                and act.get("subType") == "offensive"
                and act.get("personId")
            ):
                if tid == away_team_id:
                    away_oreb_q[period - 1] += 1
                elif tid == home_team_id:
                    home_oreb_q[period - 1] += 1

            elif action_type == "turnover":
                if tid == away_team_id:
                    away_tov_q[period - 1] += 1
                elif tid == home_team_id:
                    home_tov_q[period - 1] += 1

            elif action_type == "freethrow":
                if tid == away_team_id:
                    away_fta_q[period - 1] += 1
                elif tid == home_team_id:
                    home_fta_q[period - 1] += 1

            elif period in (1, 2) and action_type in ("2pt", "3pt"):
                target = (
                    away_1h_shots
                    if tid == away_team_id
                    else home_1h_shots
                    if tid == home_team_id
                    else None
                )
                if target is not None:
                    target[2] += 1
                    if act.get("shotResult") == "Made":
                        target[0] += 1
                        if action_type == "3pt":
                            target[1] += 1
    except Exception as exc:
        logging.warning("Play-by-play lookup failed for %s: %s", game_id, exc)

    away_1h_efg = calc_efg_from_counts(*away_1h_shots)
    home_1h_efg = calc_efg_from_counts(*home_1h_shots)

    return (
        reconcile_quarters(away_oreb_q, away_oreb_tot),
        reconcile_quarters(home_oreb_q, home_oreb_tot),
        reconcile_quarters(away_tov_q, away_tov_tot),
        reconcile_quarters(home_tov_q, home_tov_tot),
        reconcile_quarters(away_fta_q, away_fta_tot),
        reconcile_quarters(home_fta_q, home_fta_tot),
        away_1h_efg,
        home_1h_efg,
    )


def format_mst_time(utc_str: str) -> str:
    if not utc_str:
        return "Fri, Nov 27 • 7:00 PM MST"
    dt_utc = datetime.fromisoformat(utc_str.replace("Z", "+00:00"))
    dt_mst = dt_utc.astimezone(ZoneInfo("America/Phoenix"))
    return dt_mst.strftime("%a, %b %d • %-I:%M %p MST")


def poll_once(conn: sqlite3.Connection) -> str:
    game = boxscore.BoxScore(game_id=TARGET_GAME_ID).game.get_dict()

    status_raw = game.get("gameStatusText", "Final").strip()
    status = "FINAL" if "Final" in status_raw else status_raw.upper()

    start_time_utc = game.get("gameTimeUTC", "2026-11-28T02:00:00Z")
    start_time_mst = format_mst_time(start_time_utc)

    arena_info = game.get("arena", {})
    arena = arena_info.get("arenaName", "Mortgage Matchup Center")

    away = game.get("awayTeam", {})
    home = game.get("homeTeam", {})

    away_team = f"{away.get('teamCity', 'Dallas')} {away.get('teamName', 'Mavericks')}".strip()
    home_team = f"{home.get('teamCity', 'Phoenix')} {home.get('teamName', 'Suns')}".strip()

    away_score = int(away.get("score", 0))
    home_score = int(home.get("score", 0))

    aq1, aq2, aq3, aq4 = get_quarters(away)
    hq1, hq2, hq3, hq4 = get_quarters(home)

    away_top_scorers = json.dumps(get_top_scorers(away))
    home_top_scorers = json.dumps(get_top_scorers(home))

    away_stats = away.get("statistics", {})
    home_stats = home.get("statistics", {})

    away_oreb_tot = int(away_stats.get("reboundsOffensive", 0))
    home_oreb_tot = int(home_stats.get("reboundsOffensive", 0))
    away_tov_tot = int(away_stats.get("turnovers", 0))
    home_tov_tot = int(home_stats.get("turnovers", 0))
    away_fta_tot = int(away_stats.get("freeThrowsAttempted", 0))
    home_fta_tot = int(home_stats.get("freeThrowsAttempted", 0))

    away_efg = calc_efg(away_stats)
    home_efg = calc_efg(home_stats)

    (
        away_oreb_q,
        home_oreb_q,
        away_tov_q,
        home_tov_q,
        away_fta_q,
        home_fta_q,
        away_1h_efg,
        home_1h_efg,
    ) = get_pbp_metrics(
        TARGET_GAME_ID,
        int(away.get("teamId", 0)),
        int(home.get("teamId", 0)),
        away_oreb_tot,
        home_oreb_tot,
        away_tov_tot,
        home_tov_tot,
        away_fta_tot,
        home_fta_tot,
    )

    away_tot = away_score
    home_tot = home_score
    game_tot = away_tot + home_tot

    away_1h = aq1 + aq2
    home_1h = hq1 + hq2
    away_2h = aq3 + aq4
    home_2h = hq3 + hq4

    q1_diff = aq1 - hq1
    q2_diff = aq2 - hq2
    diff_q3 = aq3 - hq3
    diff_q4 = aq4 - hq4

    diff_1h = away_1h - home_1h
    diff_2h = away_2h - home_2h
    diff_q3_q4 = diff_q3 + diff_q4

    q1_tot = aq1 + hq1
    q2_tot = aq2 + hq2
    q3_tot = aq3 + hq3
    q4_tot = aq4 + hq4

    now_iso = datetime.now(timezone.utc).isoformat()

    conn.execute("DELETE FROM games WHERE game_id != ?", (TARGET_GAME_ID,))

    conn.execute(
        """
        INSERT INTO games (
            game_id, league_tag, status, start_time_mst, start_time_utc,
            away_team, away_score, home_team, home_score, arena, updated_at,
            away_q1, away_q2, away_q3, away_q4,
            home_q1, home_q2, home_q3, home_q4,
            away_q1_oreb, away_q2_oreb, away_q3_oreb, away_q4_oreb,
            home_q1_oreb, home_q2_oreb, home_q3_oreb, home_q4_oreb,
            away_oreb_tot, home_oreb_tot,
            away_q1_tov, away_q2_tov, away_q3_tov, away_q4_tov,
            home_q1_tov, home_q2_tov, home_q3_tov, home_q4_tov,
            away_tov_tot, home_tov_tot,
            away_q1_fta, away_q2_fta, away_q3_fta, away_q4_fta,
            home_q1_fta, home_q2_fta, home_q3_fta, home_q4_fta,
            away_fta_tot, home_fta_tot,
            away_1h_efg, home_1h_efg,
            away_efg, home_efg,
            away_top_scorers, home_top_scorers,
            away_tot, home_tot, game_tot,
            away_1h, home_1h, away_2h, home_2h,
            diff_1h, diff_2h, diff_q3, diff_q4, diff_q3_q4,
            q1_tot, q2_tot, q3_tot, q4_tot,
            q1_diff, q2_diff, q3_diff, q4_diff
        )
        VALUES (
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?,
            ?, ?,
            ?, ?,
            ?, ?,
            ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?, ?,
            ?, ?, ?, ?,
            ?, ?, ?, ?
        )
        ON CONFLICT(game_id) DO UPDATE SET
            league_tag=excluded.league_tag,
            status=excluded.status,
            start_time_mst=excluded.start_time_mst,
            start_time_utc=excluded.start_time_utc,
            away_team=excluded.away_team,
            away_score=excluded.away_score,
            home_team=excluded.home_team,
            home_score=excluded.home_score,
            arena=excluded.arena,
            updated_at=excluded.updated_at,
            away_q1=excluded.away_q1,
            away_q2=excluded.away_q2,
            away_q3=excluded.away_q3,
            away_q4=excluded.away_q4,
            home_q1=excluded.home_q1,
            home_q2=excluded.home_q2,
            home_q3=excluded.home_q3,
            home_q4=excluded.home_q4,
            away_q1_oreb=excluded.away_q1_oreb,
            away_q2_oreb=excluded.away_q2_oreb,
            away_q3_oreb=excluded.away_q3_oreb,
            away_q4_oreb=excluded.away_q4_oreb,
            home_q1_oreb=excluded.home_q1_oreb,
            home_q2_oreb=excluded.home_q2_oreb,
            home_q3_oreb=excluded.home_q3_oreb,
            home_q4_oreb=excluded.home_q4_oreb,
            away_oreb_tot=excluded.away_oreb_tot,
            home_oreb_tot=excluded.home_oreb_tot,
            away_q1_tov=excluded.away_q1_tov,
            away_q2_tov=excluded.away_q2_tov,
            away_q3_tov=excluded.away_q3_tov,
            away_q4_tov=excluded.away_q4_tov,
            home_q1_tov=excluded.home_q1_tov,
            home_q2_tov=excluded.home_q2_tov,
            home_q3_tov=excluded.home_q3_tov,
            home_q4_tov=excluded.home_q4_tov,
            away_tov_tot=excluded.away_tov_tot,
            home_tov_tot=excluded.home_tov_tot,
            away_q1_fta=excluded.away_q1_fta,
            away_q2_fta=excluded.away_q2_fta,
            away_q3_fta=excluded.away_q3_fta,
            away_q4_fta=excluded.away_q4_fta,
            home_q1_fta=excluded.home_q1_fta,
            home_q2_fta=excluded.home_q2_fta,
            home_q3_fta=excluded.home_q3_fta,
            home_q4_fta=excluded.home_q4_fta,
            away_fta_tot=excluded.away_fta_tot,
            home_fta_tot=excluded.home_fta_tot,
            away_1h_efg=excluded.away_1h_efg,
            home_1h_efg=excluded.home_1h_efg,
            away_efg=excluded.away_efg,
            home_efg=excluded.home_efg,
            away_top_scorers=excluded.away_top_scorers,
            home_top_scorers=excluded.home_top_scorers,
            away_tot=excluded.away_tot,
            home_tot=excluded.home_tot,
            game_tot=excluded.game_tot,
            away_1h=excluded.away_1h,
            home_1h=excluded.home_1h,
            away_2h=excluded.away_2h,
            home_2h=excluded.home_2h,
            diff_1h=excluded.diff_1h,
            diff_2h=excluded.diff_2h,
            diff_q3=excluded.diff_q3,
            diff_q4=excluded.diff_q4,
            diff_q3_q4=excluded.diff_q3_q4,
            q1_tot=excluded.q1_tot,
            q2_tot=excluded.q2_tot,
            q3_tot=excluded.q3_tot,
            q4_tot=excluded.q4_tot,
            q1_diff=excluded.q1_diff,
            q2_diff=excluded.q2_diff,
            q3_diff=excluded.q3_diff,
            q4_diff=excluded.q4_diff
        """,
        (
            TARGET_GAME_ID, "NBA CUP • GROUP STAGE", status, start_time_mst, start_time_utc,
            away_team, away_score, home_team, home_score, arena, now_iso,
            aq1, aq2, aq3, aq4,
            hq1, hq2, hq3, hq4,
            away_oreb_q[0], away_oreb_q[1], away_oreb_q[2], away_oreb_q[3],
            home_oreb_q[0], home_oreb_q[1], home_oreb_q[2], home_oreb_q[3],
            away_oreb_tot, home_oreb_tot,
            away_tov_q[0], away_tov_q[1], away_tov_q[2], away_tov_q[3],
            home_tov_q[0], home_tov_q[1], home_tov_q[2], home_tov_q[3],
            away_tov_tot, home_tov_tot,
            away_fta_q[0], away_fta_q[1], away_fta_q[2], away_fta_q[3],
            home_fta_q[0], home_fta_q[1], home_fta_q[2], home_fta_q[3],
            away_fta_tot, home_fta_tot,
            away_1h_efg, home_1h_efg,
            away_efg, home_efg,
            away_top_scorers, home_top_scorers,
            away_tot, home_tot, game_tot,
            away_1h, home_1h, away_2h, home_2h,
            diff_1h, diff_2h, diff_q3, diff_q4, diff_q3_q4,
            q1_tot, q2_tot, q3_tot, q4_tot,
            q1_diff, q2_diff, diff_q3, diff_q4,
        ),
    )
    conn.commit()
    return (
        f"{away_team} {away_score} @ {home_team} {home_score} ({status}) "
        f"| 1H eFG {away_1h_efg}%-{home_1h_efg}% | Tot eFG {away_efg}%-{home_efg}%"
    )


def main() -> None:
    logging.info("Starting single-game poller for %s", TARGET_GAME_ID)
    with get_conn() as conn:
        while True:
            try:
                summary = poll_once(conn)
                logging.info("Polled: %s", summary)
                if "FINAL" in summary:
                    logging.info("Game is Final. Stopping poller.")
                    break
            except Exception as exc:
                logging.exception("Poll error for %s: %s", TARGET_GAME_ID, exc)
            time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    main()

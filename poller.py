import argparse
import json
import logging
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from nba_api.live.nba.endpoints import boxscore, playbyplay

from get_ids import get_game_ids as fetch_slate_game_ids

DB_PATH = Path(__file__).parent / "nba_tracker.db"
MST = ZoneInfo("America/Phoenix")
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
        name = (
            p.get("nameI")
            or f"{p.get('firstName', '')[:1]}. {p.get('familyName', '')}".strip()
        )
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
        return ""
    try:
        dt_utc = datetime.fromisoformat(utc_str.replace("Z", "+00:00"))
        dt_mst = dt_utc.astimezone(MST)
        return dt_mst.strftime("%a, %b %d • %-I:%M %p MST")
    except ValueError:
        return utc_str


def poll_game(conn: sqlite3.Connection, game_id: str) -> tuple[str, bool]:
    """Poll a single NBA game ID, upsert into SQLite, and return (summary, is_final)."""
    game = boxscore.BoxScore(game_id=game_id).game.get_dict()

    status_raw = (game.get("gameStatusText") or "").strip()
    status = "FINAL" if "final" in status_raw.lower() else (status_raw.upper() or "SCHEDULED")
    is_final = status == "FINAL"

    start_time_utc = (game.get("gameTimeUTC") or "").strip()
    start_time_mst = format_mst_time(start_time_utc)

    arena_info = game.get("arena", {}) or {}
    arena = arena_info.get("arenaName", "")

    away = game.get("awayTeam", {}) or {}
    home = game.get("homeTeam", {}) or {}

    away_team = f"{away.get('teamCity', '')} {away.get('teamName', '')}".strip() or "Away"
    home_team = f"{home.get('teamCity', '')} {home.get('teamName', '')}".strip() or "Home"

    away_score = int(away.get("score", 0) or 0)
    home_score = int(home.get("score", 0) or 0)

    aq1, aq2, aq3, aq4 = get_quarters(away)
    hq1, hq2, hq3, hq4 = get_quarters(home)

    away_top_scorers = json.dumps(get_top_scorers(away))
    home_top_scorers = json.dumps(get_top_scorers(home))

    away_stats = away.get("statistics", {}) or {}
    home_stats = home.get("statistics", {}) or {}

    away_oreb_tot = int(away_stats.get("reboundsOffensive", 0) or 0)
    home_oreb_tot = int(home_stats.get("reboundsOffensive", 0) or 0)
    away_tov_tot = int(away_stats.get("turnovers", 0) or 0)
    home_tov_tot = int(home_stats.get("turnovers", 0) or 0)
    away_fta_tot = int(away_stats.get("freeThrowsAttempted", 0) or 0)
    home_fta_tot = int(home_stats.get("freeThrowsAttempted", 0) or 0)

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
        game_id,
        int(away.get("teamId", 0) or 0),
        int(home.get("teamId", 0) or 0),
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
            game_id, "NBA REGULAR SEASON", status, start_time_mst, start_time_utc,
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

    summary = (
        f"[{game_id}] {away_team} {away_score} @ {home_team} {home_score} ({status}) "
        f"| 1H eFG {away_1h_efg}%-{home_1h_efg}% | Tot eFG {away_efg}%-{home_efg}%"
    )
    return summary, is_final


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Poll one or more NBA games and write stats to nba_tracker.db."
    )
    parser.add_argument(
        "game_ids",
        nargs="*",
        help="Optional NBA game IDs to poll. Defaults to today's slate in MST.",
    )
    parser.add_argument(
        "--date",
        default=datetime.now(MST).strftime("%m-%d"),
        help="Slate date in MM-DD format (MST) when game_ids are omitted.",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=POLL_INTERVAL,
        help=f"Seconds between poll cycles (default: {POLL_INTERVAL}).",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single poll cycle across all target games and exit.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    game_ids = args.game_ids or fetch_slate_game_ids(args.date)
    if not game_ids:
        logging.warning("No game IDs found to poll.")
        return

    logging.info("Starting poller for %d game(s): %s", len(game_ids), ", ".join(game_ids))
    with get_conn() as conn:
        while True:
            all_final = True
            for gid in game_ids:
                try:
                    summary, is_final = poll_game(conn, gid)
                    logging.info("Polled: %s", summary)
                    if not is_final:
                        all_final = False
                except Exception as exc:
                    all_final = False
                    logging.exception("Poll error for %s: %s", gid, exc)

            if args.once:
                logging.info("Completed single poll pass (--once).")
                break

            if all_final:
                logging.info("All %d game(s) are Final. Stopping poller.", len(game_ids))
                break

            time.sleep(max(1, args.interval))


if __name__ == "__main__":
    main()

import argparse
from datetime import datetime
import json
import sys
from zoneinfo import ZoneInfo

from nba_api.stats.endpoints import scoreboardv3

ET = ZoneInfo("America/New_York")
MST = ZoneInfo("America/Phoenix")  # Arizona stays on MST year-round


def resolve_iso_date(mm_dd: str) -> str:
    """Convert MM-DD to YYYY-MM-DD using the current year in MST."""
    now_mst = datetime.now(MST)
    try:
        parsed = datetime.strptime(f"{now_mst.year}-{mm_dd}", "%Y-%m-%d")
        return parsed.strftime("%Y-%m-%d")
    except ValueError:
        print(
            f"Error: '{mm_dd}' is not a valid MM-DD date (e.g., 11-28).",
            file=sys.stderr,
        )
        sys.exit(1)


def format_mst_status(game: dict) -> str:
    """Convert tip-off time to MST for scheduled games, or return live/final status."""
    status_code = int(game.get("gameStatus", 0) or 0)
    status_text = (game.get("gameStatusText") or "").strip()

    if status_code != 1:
        return status_text

    game_time_utc = (game.get("gameTimeUTC") or "").strip()
    if game_time_utc:
        try:
            dt_utc = datetime.fromisoformat(game_time_utc.replace("Z", "+00:00"))
            dt_mst = dt_utc.astimezone(MST)
            return dt_mst.strftime("%-I:%M %p MST")
        except ValueError:
            pass

    if status_text.lower().endswith("et"):
        raw_time = status_text[:-2].strip().upper()
        try:
            today_et = datetime.now(ET).date()
            parsed_t = datetime.strptime(raw_time, "%I:%M %p").time()
            dt_et = datetime.combine(today_et, parsed_t, tzinfo=ET)
            dt_mst = dt_et.astimezone(MST)
            return dt_mst.strftime("%-I:%M %p MST")
        except ValueError:
            pass

    return status_text


def fetch_scoreboard_games(mm_dd: str) -> tuple[str, list[dict]]:
    """Fetch scoreboard game entries for MM-DD (in MST)."""
    iso_date = resolve_iso_date(mm_dd)
    board = scoreboardv3.ScoreboardV3(game_date=iso_date, timeout=30)
    games = board.get_dict().get("scoreboard", {}).get("games", [])
    return iso_date, games


def get_game_ids(mm_dd: str) -> list[str]:
    """Return ordered NBA game IDs for MM-DD (in MST)."""
    _, games = fetch_scoreboard_games(mm_dd)
    return [str(g.get("gameId", "")) for g in games if g.get("gameId")]


def print_game_ids(mm_dd: str, as_json: bool = False) -> None:
    """Print game IDs with MST tip-off times, or JSON if requested."""
    iso_date, games = fetch_scoreboard_games(mm_dd)

    if as_json:
        payload = []
        for g in games:
            gid = str(g.get("gameId", ""))
            away = g.get("awayTeam", {}).get("teamTricode", "UNK")
            home = g.get("homeTeam", {}).get("teamTricode", "UNK")
            payload.append({
                "game_id": gid,
                "away": away,
                "home": home,
                "status_mst": format_mst_status(g),
                "game_status": int(g.get("gameStatus", 0) or 0),
            })
        print(json.dumps({"date": iso_date, "games": payload}))
        return

    if not games:
        print(f"No NBA games found for {iso_date}.")
        return

    print(f"NBA Game IDs for {iso_date} (MST):\n")
    game_ids: list[str] = []

    for g in games:
        gid = str(g.get("gameId", ""))
        away = g.get("awayTeam", {}).get("teamTricode", "UNK")
        home = g.get("homeTeam", {}).get("teamTricode", "UNK")
        mst_status = format_mst_status(g)
        if gid:
            game_ids.append(gid)
        print(f"  {gid}  |  {away} @ {home}  ({mst_status})")

    print(f"\nCLI batch: {' '.join(game_ids)}")


if __name__ == "__main__":
    default_mm_dd = datetime.now(MST).strftime("%m-%d")
    parser = argparse.ArgumentParser(
        description="Fetch NBA game IDs for an MM-DD date with MST tip-off times."
    )
    parser.add_argument(
        "date",
        nargs="?",
        default=default_mm_dd,
        help=(
            "Date in MM-DD format (defaults to today in MST, e.g., "
            f"{default_mm_dd})"
        ),
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON.",
    )
    args = parser.parse_args()
    print_game_ids(args.date, as_json=args.json)

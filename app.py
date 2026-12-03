import json
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime
from fastapi import Depends, FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from db import get_db, init_db

NBA_TRICODES = {
    "Atlanta Hawks": "ATL",
    "Boston Celtics": "BOS",
    "Brooklyn Nets": "BKN",
    "Charlotte Hornets": "CHA",
    "Chicago Bulls": "CHI",
    "Cleveland Cavaliers": "CLE",
    "Dallas Mavericks": "DAL",
    "Denver Nuggets": "DEN",
    "Detroit Pistons": "DET",
    "Golden State Warriors": "GSW",
    "Houston Rockets": "HOU",
    "Indiana Pacers": "IND",
    "LA Clippers": "LAC",
    "Los Angeles Clippers": "LAC",
    "Los Angeles Lakers": "LAL",
    "Memphis Grizzlies": "MEM",
    "Miami Heat": "MIA",
    "Milwaukee Bucks": "MIL",
    "Minnesota Timberwolves": "MIN",
    "New Orleans Pelicans": "NOP",
    "New York Knicks": "NYK",
    "Oklahoma City Thunder": "OKC",
    "Orlando Magic": "ORL",
    "Philadelphia 76ers": "PHI",
    "Phoenix Suns": "PHX",
    "Portland Trail Blazers": "POR",
    "Sacramento Kings": "SAC",
    "San Antonio Spurs": "SAS",
    "Toronto Raptors": "TOR",
    "Utah Jazz": "UTA",
    "Washington Wizards": "WAS",
}


class GameOut(BaseModel):
    game_id: str
    league_tag: str
    status: str
    start_time_mst: str | None = None
    start_time_utc: str | None = None
    away_team: str
    away_q1: int
    away_q2: int
    away_q3: int
    away_q4: int
    away_tot: int
    home_team: str
    home_q1: int
    home_q2: int
    home_q3: int
    home_q4: int
    home_tot: int
    away_q1_oreb: int = 0
    away_q2_oreb: int = 0
    away_q3_oreb: int = 0
    away_q4_oreb: int = 0
    home_q1_oreb: int = 0
    home_q2_oreb: int = 0
    home_q3_oreb: int = 0
    home_q4_oreb: int = 0
    away_oreb_tot: int = 0
    home_oreb_tot: int = 0
    away_q1_tov: int = 0
    away_q2_tov: int = 0
    away_q3_tov: int = 0
    away_q4_tov: int = 0
    home_q1_tov: int = 0
    home_q2_tov: int = 0
    home_q3_tov: int = 0
    home_q4_tov: int = 0
    away_tov_tot: int = 0
    home_tov_tot: int = 0
    away_q1_fta: int = 0
    away_q2_fta: int = 0
    away_q3_fta: int = 0
    away_q4_fta: int = 0
    home_q1_fta: int = 0
    home_q2_fta: int = 0
    home_q3_fta: int = 0
    home_q4_fta: int = 0
    away_fta_tot: int = 0
    home_fta_tot: int = 0
    away_1h_efg: float = 0.0
    home_1h_efg: float = 0.0
    away_efg: float = 0.0
    home_efg: float = 0.0
    away_top_scorers: str = "[]"
    home_top_scorers: str = "[]"
    game_tot: int
    q1_tot: int
    q2_tot: int
    q3_tot: int
    q4_tot: int
    q1_diff: int
    q2_diff: int
    q3_diff: int
    q4_diff: int
    away_1h: int
    home_1h: int
    away_2h: int
    home_2h: int
    diff_1h: int
    diff_2h: int
    diff_q3: int
    diff_q4: int
    diff_q3_q4: int
    arena: str


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="NBA Tracker", lifespan=lifespan)


def format_tipoff(val: str | None) -> str:
    if not val:
        return "Time TBD"
    if "•" in val or "MST" in val:
        return val
    try:
        dt = datetime.fromisoformat(val)
        return f"{dt.strftime('%a, %b %d')} • {dt.strftime('%I:%M %p').lstrip('0')} MST"
    except ValueError:
        return val


def team_abbrev(name: str) -> str:
    return NBA_TRICODES.get(name, name[:3].upper())


def fmt_signed(val: int) -> str:
    return f"+{val}" if val > 0 else str(val)


def diff_class(val: int) -> str:
    if val > 0:
        return "pos"
    if val < 0:
        return "neg"
    return "even"


def parse_scorers(raw: str | None) -> list[dict]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def render_scorer_list(scorers: list[dict]) -> str:
    if not scorers:
        return '<div class="scorer-empty">No scoring data yet</div>'
    items = []
    for s in scorers[:5]:
        items.append(
            f'<div class="scorer-row"><span>{s.get("name", "")}</span><span class="scorer-pts">{s.get("pts", 0)}</span></div>'
        )
    return "".join(items)


def query_games(db: sqlite3.Connection, date_filter: str | None = None) -> list[sqlite3.Row]:
    if date_filter:
        # Matches start_time_mst like "Sat, Nov 28 • ..." or start_time_utc / game_id
        normalized = date_filter.strip()
        return db.execute(
            """
            SELECT * FROM games
            WHERE start_time_mst LIKE ? OR start_time_utc LIKE ?
            ORDER BY start_time_utc ASC, game_id ASC
            """,
            (f"%{normalized}%", f"%{normalized}%"),
        ).fetchall()

    return db.execute(
        "SELECT * FROM games ORDER BY start_time_utc DESC, game_id ASC"
    ).fetchall()


def render_cards_html(games: list[sqlite3.Row]) -> str:
    if not games:
        return "<p>No games in database yet.</p>"

    cards_html = []
    for g in games:
        row = dict(g)
        away_tot = row["away_tot"]
        home_tot = row["home_tot"]
        game_tot = row["game_tot"] if row["game_tot"] else away_tot + home_tot
        final_diff = away_tot - home_tot

        away_oreb_tot = row.get("away_oreb_tot", 0)
        home_oreb_tot = row.get("home_oreb_tot", 0)
        away_tov_tot = row.get("away_tov_tot", 0)
        home_tov_tot = row.get("home_tov_tot", 0)
        away_fta_tot = row.get("away_fta_tot", 0)
        home_fta_tot = row.get("home_fta_tot", 0)
        away_1h_efg = row.get("away_1h_efg", 0.0)
        home_1h_efg = row.get("home_1h_efg", 0.0)
        away_efg = row.get("away_efg", 0.0)
        home_efg = row.get("home_efg", 0.0)

        away_scorers = parse_scorers(row.get("away_top_scorers"))
        home_scorers = parse_scorers(row.get("home_top_scorers"))

        quarters = [
            (
                "Q1",
                row["away_q1"],
                row["home_q1"],
                row.get("away_q1_oreb", 0),
                row.get("home_q1_oreb", 0),
                row.get("away_q1_tov", 0),
                row.get("home_q1_tov", 0),
                row.get("away_q1_fta", 0),
                row.get("home_q1_fta", 0),
            ),
            (
                "Q2",
                row["away_q2"],
                row["home_q2"],
                row.get("away_q2_oreb", 0),
                row.get("home_q2_oreb", 0),
                row.get("away_q2_tov", 0),
                row.get("home_q2_tov", 0),
                row.get("away_q2_fta", 0),
                row.get("home_q2_fta", 0),
            ),
            (
                "Q3",
                row["away_q3"],
                row["home_q3"],
                row.get("away_q3_oreb", 0),
                row.get("home_q3_oreb", 0),
                row.get("away_q3_tov", 0),
                row.get("home_q3_tov", 0),
                row.get("away_q3_fta", 0),
                row.get("home_q3_fta", 0),
            ),
            (
                "Q4",
                row["away_q4"],
                row["home_q4"],
                row.get("away_q4_oreb", 0),
                row.get("home_q4_oreb", 0),
                row.get("away_q4_tov", 0),
                row.get("home_q4_tov", 0),
                row.get("away_q4_fta", 0),
                row.get("home_q4_fta", 0),
            ),
        ]

        q_rows_html = []
        for q_label, a_pts, h_pts, a_oreb, h_oreb, a_tov, h_tov, a_fta, h_fta in quarters:
            q_tot = a_pts + h_pts
            q_diff = a_pts - h_pts
            q_rows_html.append(
                f"""
                <tr>
                  <td>{q_label}</td>
                  <td>{a_pts}</td>
                  <td>{h_pts}</td>
                  <td>{q_tot}</td>
                  <td class="{diff_class(q_diff)}">{fmt_signed(q_diff)}</td>
                  <td><span class="oreb-pill">{a_oreb}-{h_oreb}</span></td>
                  <td><span class="tov-pill">{a_tov}-{h_tov}</span></td>
                  <td><span class="fta-pill">{a_fta}-{h_fta}</span></td>
                </tr>
                """
            )

        summary_label = "FINAL" if (row["status"] or "").upper() == "FINAL" else "TOTAL"

        final_row_html = f"""
        <tr class="final-row">
          <td>{summary_label}</td>
          <td>{away_tot}</td>
          <td>{home_tot}</td>
          <td>{game_tot}</td>
          <td class="{diff_class(final_diff)}">{fmt_signed(final_diff)}</td>
          <td><span class="oreb-pill final-pill">{away_oreb_tot}-{home_oreb_tot}</span></td>
          <td><span class="tov-pill final-tov-pill">{away_tov_tot}-{home_tov_tot}</span></td>
          <td><span class="fta-pill final-fta-pill">{away_fta_tot}-{home_fta_tot}</span></td>
        </tr>
        """

        away_cls = "winner" if away_tot > home_tot else "loser"
        home_cls = "winner" if home_tot > away_tot else "loser"
        tipoff_label = format_tipoff(row["start_time_mst"])
        away_tag = team_abbrev(row["away_team"])
        home_tag = team_abbrev(row["home_team"])

        cards_html.append(f"""
        <div class="game-card">
          <div class="card-top">
            <span class="league-tag">{row["league_tag"]}</span>
            <span class="status-badge">{row["status"]}</span>
          </div>
          <div class="datetime-row">{tipoff_label}</div>
          <div>
            <div class="team-row {away_cls}"><span>{row["away_team"]}</span><span class="score">{away_tot}</span></div>
            <div class="team-row {home_cls}"><span>{row["home_team"]}</span><span class="score">{home_tot}</span></div>
          </div>
          <table class="quarter-table" aria-label="Each quarter breakdown">
            <thead>
              <tr>
                <th>Qtr</th>
                <th>{away_tag}</th>
                <th>{home_tag}</th>
                <th>TOT</th>
                <th>DIFF</th>
                <th><span class="oreb-pill header-pill">OREB</span></th>
                <th><span class="tov-pill header-pill">TOV</span></th>
                <th><span class="fta-pill header-pill">FTA</span></th>
              </tr>
            </thead>
            <tbody>
              {"".join(q_rows_html)}
              {final_row_html}
            </tbody>
          </table>
          <div class="scorers-grid">
            <div class="scorers-col">
              <div class="scorers-header">{away_tag} TOP 5</div>
              {render_scorer_list(away_scorers)}
            </div>
            <div class="scorers-col">
              <div class="scorers-header">{home_tag} TOP 5</div>
              {render_scorer_list(home_scorers)}
            </div>
          </div>
          <div class="card-footer">
            <span>
              Grand Total: {game_tot} |
              <span class="oreb-pill footer-pill">OREB {away_oreb_tot}-{home_oreb_tot}</span> |
              <span class="tov-pill footer-pill">TOV {away_tov_tot}-{home_tov_tot}</span> |
              <span class="fta-pill footer-pill">FTA {away_fta_tot}-{home_fta_tot}</span> |
              <span class="efg-pill footer-pill">1H eFG {away_1h_efg:.1f}%-{home_1h_efg:.1f}% | Tot eFG {away_efg:.1f}%-{home_efg:.1f}%</span>
            </span>
            <span>{row["arena"]}</span>
          </div>
        </div>
        """)

    return "".join(cards_html)


@app.get("/api/games", response_model=list[GameOut])
def list_games(
    date: str | None = None,
    db: sqlite3.Connection = Depends(get_db),
) -> list[dict]:
    rows = query_games(db, date)
    return [dict(row) for row in rows]


@app.get("/cards", response_class=HTMLResponse)
def cards_partial(
    date: str | None = None,
    db: sqlite3.Connection = Depends(get_db),
) -> str:
    games = query_games(db, date)
    return render_cards_html(games)


@app.get("/", response_class=HTMLResponse)
def dashboard(
    date: str | None = None,
    db: sqlite3.Connection = Depends(get_db),
) -> str:
    games = query_games(db, date)
    game_count_label = f"{len(games)} Game" if len(games) == 1 else f"{len(games)} Games"
    hx_url = f"/cards?date={date}" if date else "/cards"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>NBA Tracker</title>
  <script src="https://unpkg.com/htmx.org@2.0.4"></script>
  <style>
    :root {{
      --bg: #0f172a; --card-bg: #1e293b; --border: #334155;
      --text: #f8fafc; --muted: #94a3b8; --accent: #38bdf8;
      --win: #22c55e; --loss: #f87171; --badge-bg: rgba(56, 189, 248, 0.15);
      --oreb-bg: rgba(251, 191, 36, 0.16); --oreb-fg: #fbbf24;
      --tov-bg: rgba(244, 114, 182, 0.16); --tov-fg: #f472b6;
      --fta-bg: rgba(52, 211, 153, 0.16); --fta-fg: #34d399;
      --efg-bg: rgba(167, 139, 250, 0.16); --efg-fg: #a78bfa;
      --table-bg: #162032; --final-bg: #24344d;
    }}
    body {{
      margin: 0; padding: 1.5rem; background: var(--bg); color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }}
    .header {{
      max-width: 600px; margin: 0 auto 1.25rem; display: flex;
      justify-content: space-between; align-items: center;
      border-bottom: 1px solid var(--border); padding-bottom: 0.75rem;
    }}
    .header h1 {{ font-size: 1.25rem; margin: 0; }}
    .header span {{ color: var(--muted); font-size: 0.875rem; }}
    .grid {{
      max-width: 600px; margin: 0 auto; display: grid;
      grid-template-columns: minmax(340px, 600px); justify-content: center;
      gap: 1rem;
    }}
    .game-card {{
      background: var(--card-bg); border: 1px solid var(--border);
      border-radius: 10px; padding: 1rem; display: flex; flex-direction: column; gap: 0.65rem;
    }}
    .card-top {{ display: flex; justify-content: space-between; align-items: center; font-size: 0.75rem; }}
    .league-tag {{ color: var(--muted); text-transform: uppercase; letter-spacing: 0.05em; font-weight: 600; }}
    .status-badge {{ background: var(--badge-bg); color: var(--accent); padding: 0.2rem 0.5rem; border-radius: 4px; font-weight: 700; font-size: 0.7rem; }}
    .datetime-row {{ font-size: 0.78rem; color: var(--accent); font-weight: 500; }}
    .team-row {{ display: flex; justify-content: space-between; align-items: center; font-size: 1rem; padding: 0.2rem 0; }}
    .team-row.winner {{ font-weight: 700; color: var(--text); }}
    .team-row.loser {{ color: var(--muted); }}
    .score {{ font-variant-numeric: tabular-nums; font-size: 1.15rem; }}
    .winner .score {{ color: var(--win); }}
    .quarter-table {{
      width: 100%; border-collapse: collapse; background: var(--table-bg);
      border-radius: 6px; overflow: hidden; font-size: 0.75rem; font-variant-numeric: tabular-nums;
    }}
    .quarter-table th, .quarter-table td {{
      padding: 0.28rem 0.36rem; text-align: center; border-bottom: 1px solid var(--border);
    }}
    .quarter-table th:first-child, .quarter-table td:first-child {{ text-align: left; padding-left: 0.55rem; font-weight: 700; color: var(--accent); }}
    .quarter-table th {{ color: var(--muted); font-size: 0.68rem; text-transform: uppercase; }}
    .quarter-table tr:last-child td {{ border-bottom: none; }}
    .quarter-table tr.final-row {{
      background: var(--final-bg); font-weight: 700; border-top: 1px solid var(--accent);
    }}
    .quarter-table tr.final-row td:first-child {{ color: var(--text); }}
    .scorers-grid {{
      display: grid; grid-template-columns: 1fr 1fr; gap: 0.6rem;
      background: var(--table-bg); border-radius: 6px; padding: 0.5rem 0.65rem;
      font-size: 0.74rem; font-variant-numeric: tabular-nums;
    }}
    .scorers-col {{ display: flex; flex-direction: column; gap: 0.2rem; }}
    .scorers-col:first-child {{ border-right: 1px solid var(--border); padding-right: 0.6rem; }}
    .scorers-header {{ color: var(--accent); font-weight: 700; font-size: 0.66rem; letter-spacing: 0.04em; margin-bottom: 0.1rem; }}
    .scorer-row {{ display: flex; justify-content: space-between; color: var(--text); }}
    .scorer-pts {{ font-weight: 700; color: var(--muted); }}
    .scorer-empty {{ color: var(--muted); font-style: italic; }}
    .oreb-pill, .tov-pill, .fta-pill, .efg-pill {{
      display: inline-block; border-radius: 999px; padding: 0.12rem 0.42rem;
      font-weight: 700; font-size: 0.68rem;
    }}
    .oreb-pill {{ background: var(--oreb-bg); color: var(--oreb-fg); }}
    .oreb-pill.final-pill {{ background: rgba(251, 191, 36, 0.24); }}
    .tov-pill {{ background: var(--tov-bg); color: var(--tov-fg); }}
    .tov-pill.final-tov-pill {{ background: rgba(244, 114, 182, 0.24); }}
    .fta-pill {{ background: var(--fta-bg); color: var(--fta-fg); }}
    .fta-pill.final-fta-pill {{ background: rgba(52, 211, 153, 0.24); }}
    .efg-pill {{ background: var(--efg-bg); color: var(--efg-fg); }}
    .header-pill {{ padding: 0.08rem 0.38rem; font-size: 0.64rem; }}
    .footer-pill {{ padding: 0.08rem 0.42rem; font-size: 0.68rem; vertical-align: middle; }}
    .pos {{ color: var(--win); font-weight: 700; }}
    .neg {{ color: var(--loss); font-weight: 700; }}
    .even {{ color: var(--muted); font-weight: 600; }}
    .card-footer {{
      border-top: 1px solid var(--border); padding-top: 0.6rem; display: flex;
      flex-wrap: wrap; gap: 0.4rem; justify-content: space-between;
      font-size: 0.75rem; color: var(--muted);
    }}
  </style>
</head>
<body>
  <div class="header">
    <h1>NBA Tracker — Live & Final Slate</h1>
    <span>WAL Mode Active • Auto-Refresh 15s • {game_count_label}</span>
  </div>
  <div class="grid" hx-get="{hx_url}" hx-trigger="every 15s" hx-swap="innerHTML">
    {render_cards_html(games)}
  </div>
</body>
</html>"""

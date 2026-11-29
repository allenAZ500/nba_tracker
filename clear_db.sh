#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/home/allen/nba_tracker"
DB_PATH="$PROJECT_DIR/nba_tracker.db"

cd "$PROJECT_DIR"

if [[ ! -f "$DB_PATH" ]]; then
    echo "Database not found at $DB_PATH"
    exit 1
fi

if pgrep -f "poller\.py" >/dev/null 2>&1; then
    echo "Warning: poller.py is currently running. Stop it first so it doesn't write back right after clearing."
    exit 1
fi

echo "Emptying tables in $DB_PATH while preserving schema..."

uv run python - <<'PY'
import sqlite3
from pathlib import Path

db_path = Path("nba_tracker.db")
conn = sqlite3.connect(db_path, timeout=10)
conn.execute("PRAGMA journal_mode=WAL;")
conn.execute("PRAGMA busy_timeout=5000;")

tables = [
    row[0]
    for row in conn.execute(
        """
        SELECT name FROM sqlite_master
        WHERE type = 'table'
          AND name NOT LIKE 'sqlite_%'
        """
    ).fetchall()
]

with conn:
    for table in tables:
        conn.execute(f'DELETE FROM "{table}";')
        # Reset AUTOINCREMENT counter if sqlite_sequence tracks this table
        has_seq = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sqlite_sequence'"
        ).fetchone()
        if has_seq:
            conn.execute("DELETE FROM sqlite_sequence WHERE name = ?;", (table,))

# Flush WAL changes into the main DB file and shrink free pages
conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
conn.execute("VACUUM;")
conn.close()

print(f"Cleared {len(tables)} table(s): {', '.join(tables) if tables else 'none'}")
PY

#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
cd "$SCRIPT_DIR"

if [ -f "nba_tracker.db" ]; then
    STALE_IDS=$(sqlite3 nba_tracker.db "SELECT game_id FROM games WHERE status != 'FINAL';" | tr '\n' ' ')
    if [ -n "${STALE_IDS// }" ]; then
        echo "Catching up unfinished games from DB: $STALE_IDS"
        uv run python poller.py $STALE_IDS --once
    fi
fi

echo "Starting background poller..."
uv run python poller.py > poller.log 2>&1 &
POLLER_PID=$!

cleanup() {
    echo ""
    echo "Stopping poller (PID: $POLLER_PID)..."
    kill "$POLLER_PID" 2>/dev/null || true
    wait "$POLLER_PID" 2>/dev/null || true
    echo "Shutdown complete."
}
trap cleanup EXIT INT TERM

echo "Starting FastAPI server..."
uv run uvicorn app:app --host 0.0.0.0 --port 8001 --reload

#!/usr/bin/env bash
set -e

# Ensure we are in the project directory regardless of where the script is called from
# # Replace this line in start.sh:
cd "$(dirname "${BASH_SOURCE[0]}")"

# With this:
SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
cd "$SCRIPT_DIR"

echo "Seeding today's games..."
# uv run python seed_games.py

echo "Starting background poller..."
uv run python poller.py > poller.log 2>&1 &
POLLER_PID=$!

# Clean up the background poller when the script exits (e.g., Ctrl+C)
cleanup() {
    echo ""
    echo "Stopping poller (PID: $POLLER_PID)..."
    kill "$POLLER_PID" 2>/dev/null || true
    wait "$POLLER_PID" 2>/dev/null || true
    echo "Shutdown complete."
}
trap cleanup EXIT INT TERM

echo "Starting FastAPI server (tailing poller.log in background)..."
uv run uvicorn app:app --host 0.0.0.0 --port 8001 --reload

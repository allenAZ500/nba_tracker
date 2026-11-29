#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/home/allen/nba_tracker"
cd "$PROJECT_DIR"

# Today's MM-DD in Arizona MST (year-round)
TODAY_MMDD="$(TZ=America/Phoenix date +%m-%d)"
LOCK_FILE="/tmp/nba_tracker_poller.lock"
LOG_FILE="$PROJECT_DIR/poller.log"

echo "[$(TZ=America/Phoenix date '+%Y-%m-%d %H:%M:%S MST')] Fetching slate for ${TODAY_MMDD}..."
uv run python get_ids.py "$TODAY_MMDD"

# Start FastAPI server on :8001 if not already listening
if ! pgrep -f "uvicorn app:app.*8001" >/dev/null 2>&1; then
    echo "Starting FastAPI dashboard on http://0.0.0.0:8001 ..."
    nohup uv run uvicorn app:app --host 0.0.0.0 --port 8001 --reload \
        >"$PROJECT_DIR/uvicorn.log" 2>&1 &
fi

# Pass "--once" to do a single snapshot pass (great for finished late-night slates),
# or omit "--once" to poll every 15s until all games are FINAL.
POLL_ARGS=("--date" "$TODAY_MMDD")
if [[ "${1:-}" == "--once" ]]; then
    POLL_ARGS+=("--once")
fi

# Prevent overlapping poller runs using flock
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
    echo "Poller is already running; skipping duplicate launch."
    exit 0
fi

echo "Running poller (${POLL_ARGS[*]}) -> $LOG_FILE"
uv run python poller.py "${POLL_ARGS[@]}" >>"$LOG_FILE" 2>&1
echo "Done."

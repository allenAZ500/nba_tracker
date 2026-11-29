#!/usr/bin/env bash
set -e

cd "$(dirname "${BASH_SOURCE[0]}")"

echo "Stopping Uvicorn (app:app)..."
pkill -f "uvicorn app:app" 2>/dev/null || true

echo "Stopping poller.py..."
pkill -f "python.*poller.py" 2>/dev/null || true

sleep 1

# Verify nothing is still listening on port 8001 or running poller.py
if pgrep -f "uvicorn app:app|poller.py" > /dev/null; then
    echo "Force-killing remaining processes..."
    pkill -9 -f "uvicorn app:app|poller.py" 2>/dev/null || true
fi

echo "nba_tracker stopped."

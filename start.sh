#!/bin/bash
# Start GAMSAT Prep (Node.js) and Study Tracker (FastAPI) together.
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
GAMSAT_DIR="$(dirname "$SCRIPT_DIR")/gamsat-prep"

cleanup() {
  kill "$GAMSAT_PID" "$UVICORN_PID" 2>/dev/null
  exit 0
}
trap cleanup SIGINT SIGTERM

echo "Starting GAMSAT Prep on port 3000..."
node "$GAMSAT_DIR/server.js" &
GAMSAT_PID=$!

echo "Starting Study Tracker on port 8000..."
source "$SCRIPT_DIR/venv/bin/activate"
uvicorn app:app --host 0.0.0.0 --port 8000 --app-dir "$SCRIPT_DIR" &
UVICORN_PID=$!

echo ""
echo "  Study Tracker → http://localhost:8000"
echo "  GAMSAT Prep   → http://localhost:8000/gamsat/"
echo ""
echo "Press Ctrl+C to stop both servers."
wait

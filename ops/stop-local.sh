#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PID_FILE="$ROOT_DIR/backend/data/antiy_ocean.pid"

if [[ -f "$PID_FILE" ]]; then
  PID="$(cat "$PID_FILE")"
  if [[ -n "$PID" ]] && kill -0 "$PID" 2>/dev/null; then
    kill "$PID"
    for _ in $(seq 1 20); do
      if ! kill -0 "$PID" 2>/dev/null; then
        break
      fi
      sleep 0.25
    done
    if kill -0 "$PID" 2>/dev/null; then
      kill -9 "$PID" || true
    fi
    echo "[OK] Stopped antiyOceanBI (PID $PID)"
  fi
  rm -f "$PID_FILE"
else
  if pkill -f "backend/serve.py" 2>/dev/null; then
    echo "[OK] Stopped antiyOceanBI process via pattern match."
  else
    echo "[INFO] No running antiyOceanBI process found."
  fi
fi

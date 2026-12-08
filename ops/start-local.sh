#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"
VENV_PY="$BACKEND_DIR/.venv/bin/python"
VENV_ALEMBIC="$BACKEND_DIR/.venv/bin/alembic"
PORT="${PORT:-8002}"
HOST="${HOST:-0.0.0.0}"
PID_FILE="$BACKEND_DIR/data/antiy_ocean.pid"
LOG_FILE="$BACKEND_DIR/data/server.log"

if [[ ! -x "$VENV_PY" ]]; then
  echo "[ERROR] Python venv missing at $VENV_PY. Run uv venv & pip install first." >&2
  exit 1
fi

mkdir -p "$BACKEND_DIR/data"

if [[ ! -f "$BACKEND_DIR/.env" ]]; then
  cp "$BACKEND_DIR/.env.example" "$BACKEND_DIR/.env"
  RAND_KEY="$("$VENV_PY" -c "import secrets; print(secrets.token_urlsafe(36))")"
  "$VENV_PY" - "$BACKEND_DIR/.env" "$RAND_KEY" <<'PY'
import sys
from pathlib import Path
env_path = Path(sys.argv[1])
key = sys.argv[2]
lines = []
has_db = has_role = has_sec = False
for raw in env_path.read_text(encoding="utf-8").splitlines():
    if raw.startswith("SECRET_KEY="):
        lines.append(f"SECRET_KEY={key}")
        has_sec = True
    elif raw.startswith("DATABASE_URL="):
        lines.append("DATABASE_URL=sqlite:///./data/antiy_ocean.db")
        has_db = True
    elif raw.startswith("BI_ROLE="):
        lines.append("BI_ROLE=standalone")
        has_role = True
    else:
        lines.append(raw)
if not has_sec:
    lines.append(f"SECRET_KEY={key}")
if not has_db:
    lines.append("DATABASE_URL=sqlite:///./data/antiy_ocean.db")
if not has_role:
    lines.append("BI_ROLE=standalone")
env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
PY
  echo "[INFO] Initialized gitignored backend/.env for standalone SQLite deployment."
fi

if [[ ! -f "$BACKEND_DIR/app/static/index.html" ]]; then
  echo "[INFO] Building frontend and syncing static assets..."
  (cd "$FRONTEND_DIR" && npm run build)
  "$VENV_PY" "$ROOT_DIR/ops/sync-static.py"
fi

echo "[INFO] Running Alembic migrations..."
(cd "$BACKEND_DIR" && "$VENV_ALEMBIC" upgrade head)

echo "[INFO] Ensuring demo dataset is seeded (idempotent)..."
(cd "$BACKEND_DIR" && "$VENV_PY" scripts/seed_demo.py)

if [[ -f "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "[INFO] antiyOceanBI already running (PID $(cat "$PID_FILE")). Run ops/stop-local.sh first to restart."
  exit 0
fi

echo "[INFO] Starting antiyOceanBI on ${HOST}:${PORT}..."
cd "$BACKEND_DIR"
HOST="$HOST" PORT="$PORT" nohup "$VENV_PY" "$BACKEND_DIR/serve.py" > "$LOG_FILE" 2>&1 &
NEW_PID=$!
echo "$NEW_PID" > "$PID_FILE"

for _ in $(seq 1 40); do
  if curl -fsS "http://127.0.0.1:${PORT}/api/v1/health" >/dev/null 2>&1; then
    echo "[OK] antiyOceanBI is healthy at http://127.0.0.1:${PORT} (PID $NEW_PID)"
    exit 0
  fi
  sleep 0.5
done

echo "[ERROR] Server failed healthcheck within 20s; check $LOG_FILE" >&2
tail -n 30 "$LOG_FILE" >&2 || true
exit 1

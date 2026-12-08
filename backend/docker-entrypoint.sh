#!/usr/bin/env sh
set -eu

cd /app/backend
mkdir -p /app/backend/data

echo "[antiyOceanBI] Running Alembic migrations..."
alembic upgrade head

if [ "${AUTO_SEED_DEMO:-false}" = "true" ]; then
  echo "[antiyOceanBI] Checking demo seed (idempotent)..."
  python scripts/seed_demo.py
fi

echo "[antiyOceanBI] Starting server on 0.0.0.0:${PORT:-8002}..."
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8002}"

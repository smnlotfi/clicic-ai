#!/bin/sh
set -e

echo "Running database migrations..."
python -m alembic upgrade head

if [ "${RUN_SEED:-false}" = "true" ]; then
    echo "Running idempotent seed..."
    python -m scripts.seed
fi

WORKERS="${UVICORN_WORKERS:-2}"
echo "Starting Uvicorn with ${WORKERS} workers..."
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers "$WORKERS"

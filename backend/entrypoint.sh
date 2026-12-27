#!/bin/sh
set -eu

# The same image runs the API and all background workers. SERVICE_ROLE lets
# single-container platforms (Railway/Render) select a worker via environment
# variable; Compose overrides entrypoint directly for workers.
case "${SERVICE_ROLE:-api}" in
  api)
    echo "Running database migrations..."
    alembic upgrade head
    exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers --forwarded-allow-ips='*'
    ;;
  simulator)
    exec python -m app.workers.simulator_worker
    ;;
  outbox)
    exec python -m app.workers.outbox_worker
    ;;
  ai-worker)
    exec python -m app.workers.ai_worker
    ;;
  *)
    echo "Unknown SERVICE_ROLE: ${SERVICE_ROLE}" >&2
    exit 64
    ;;
esac

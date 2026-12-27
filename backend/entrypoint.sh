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
  workers)
    # Combined worker role for managed plans that limit service count. All three
    # workers are isolated processes; exit if any dies so the platform restarts.
    python -m app.workers.simulator_worker & sim_pid=$!
    python -m app.workers.outbox_worker & outbox_pid=$!
    python -m app.workers.ai_worker & ai_pid=$!
    trap 'kill "$sim_pid" "$outbox_pid" "$ai_pid" 2>/dev/null || true; wait || true' TERM INT
    while kill -0 "$sim_pid" 2>/dev/null && kill -0 "$outbox_pid" 2>/dev/null && kill -0 "$ai_pid" 2>/dev/null; do
      sleep 2
    done
    echo "A worker process exited; stopping remaining workers." >&2
    kill "$sim_pid" "$outbox_pid" "$ai_pid" 2>/dev/null || true
    wait || true
    exit 1
    ;;
  *)
    echo "Unknown SERVICE_ROLE: ${SERVICE_ROLE}" >&2
    exit 64
    ;;
esac

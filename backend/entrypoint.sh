#!/bin/sh
set -eu

# Apply committed migrations before serving. Workers use a different command but
# share this image; only the API service runs the entrypoint.
echo "Running database migrations..."
alembic upgrade head

exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'

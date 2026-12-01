#!/bin/sh
# Container entrypoint.
# - With arguments: execute them (used by the compose `migrate` service).
# - Without arguments: optionally migrate, then serve on $PORT.
set -e

if [ "$#" -gt 0 ]; then
  exec "$@"
fi

if [ "${RUN_MIGRATIONS:-0}" = "1" ]; then
  alembic -c alembic.ini upgrade heads
fi

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}" --proxy-headers

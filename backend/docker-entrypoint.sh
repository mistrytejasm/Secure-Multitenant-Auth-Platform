#!/bin/sh
set -e

# Apply database migrations on start-up when explicitly enabled (single-instance setups).
# In multi-replica deployments run `alembic upgrade head` as a separate release step instead.
if [ "${RUN_MIGRATIONS:-false}" = "true" ]; then
  echo "Applying database migrations..."
  alembic upgrade head
fi

exec "$@"

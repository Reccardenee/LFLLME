#!/bin/sh
set -e

echo "[entrypoint] Waiting for DB..."
# If DATABASE_URL is sqlite, no need to wait
case "$DATABASE_URL" in
  *sqlite*|*":memory:"*)
    echo "[entrypoint] Using sqlite, skipping pg_isready"
    ;;
  *)
    echo "[entrypoint] Waiting for postgres at db:5432..."
    until python -c "import psycopg2, os; psycopg2.connect(host='db', user='lfllme', password=os.environ['POSTGRES_PASSWORD'], dbname='lfllme')" 2>/dev/null; do
      echo "[entrypoint] DB not ready, waiting 2s..."
      sleep 2
    done
    echo "[entrypoint] DB ready"
    ;;
esac

echo "[entrypoint] Running migrations..."
# Phase 10: migration fallback only in development; production fails hard
if [ "${ENV:-${env:-development}}" = "production" ] || [ "${ENVIRONMENT:-}" = "production" ]; then
  echo "[entrypoint] ENV=production — migration failure will abort"
  alembic upgrade head
else
  alembic upgrade head || python -c "from app.db.session import Base, get_engine; import app.models; Base.metadata.create_all(bind=get_engine()); print('fallback create_all done (development)')"
fi

echo "[entrypoint] Starting backend..."
exec uvicorn app.main:app --host 0.0.0.0 --port 8000

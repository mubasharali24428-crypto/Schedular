#!/usr/bin/env bash
# A5 P71 — one-command deploy (encodes docs/deploy_staging.md P64 recipe).
# Single box, SQLite, no Docker, no new services. Boring, fail-fast.
set -euo pipefail

cd "$(dirname "$0")/.."

SEED_MOCK=0
CHECK_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --seed-mock) SEED_MOCK=1 ;;
    --check) CHECK_ONLY=1 ;;
    *) echo "usage: deploy.sh [--check] [--seed-mock]"; exit 2 ;;
  esac
done

echo "== preflight =="
[ -f .env ] || { echo "FAIL: .env missing (see docs/deploy_staging.md section 1)"; exit 1; }
# Load .env into the environment. Without this every DJANGO_* var was absent at
# deploy time even though docker-compose.yml passes the same file via env_file
# — settings.py then ran on its DEBUG-safe defaults instead of the deploy
# profile. `set -a` exports each var as it is read; `set +a` restores the
# previous behaviour for the rest of the script.
set -a; source .env; set +a
echo "loaded .env (DJANGO_SECRET_KEY present: $([ -n "${DJANGO_SECRET_KEY:-}" ] && echo yes || echo NO))"
# manage.py defaults to the dev settings (DEBUG on), so export the production value for every
# command below, and refuse outright when .env switches DEBUG on: it would deploy with the
# access gate off.
export DJANGO_DEBUG="${DJANGO_DEBUG:-0}"
case "$(printf '%s' "$DJANGO_DEBUG" | tr '[:upper:]' '[:lower:]')" in
  1|true|yes|on) echo "FAIL: DJANGO_DEBUG is on in .env — a deploy must run with DJANGO_DEBUG=0"; exit 1 ;;
esac
# The new code only serves traffic once the app restarts, so the restart is a required step
# (e.g. APP_RESTART_CMD="sudo systemctl restart scheduler"). Without it the smoke below would
# probe the OLD process and pass.
[ -n "${APP_RESTART_CMD:-}" ] || { echo "FAIL: APP_RESTART_CMD is not set (the command that restarts the app, see docs/runbook.md)"; exit 1; }
# The interpreter is resolved rather than assumed: `python` is trusted when present (as
# it always was here), otherwise a repo venv or a python3 that can import Django. Either
# way this script never runs manage.py on an interpreter that cannot import it.
SCHED_PY_HELPER="$(dirname "$0")/sched_python.sh"
[ -f "$SCHED_PY_HELPER" ] || { echo "FAIL: scripts/sched_python.sh is missing (incomplete checkout)"; exit 1; }
. "$SCHED_PY_HELPER"
sched_resolve_python || { echo "FAIL: no Python with Django (set SCHED_PYTHON=/path/to/python)"; exit 1; }
"$SCHED_PY" -c "import django" >/dev/null 2>&1 || { echo "FAIL: django not installed (pip install -r requirements.txt)"; exit 1; }
echo "== preflight: deployability =="
# Read-only deep checks; every failure names its category:
#   (config) = a value only the operator can supply, (repo) = the checkout,
#   (db) = the database. --check stops after these (diagnostic mode).
DJANGO_SECRET_KEY="${DJANGO_SECRET_KEY:-}"
if [ "${#DJANGO_SECRET_KEY}" -lt 32 ]; then
  echo "FAIL (config): DJANGO_SECRET_KEY missing or shorter than 32 chars in .env (generate: openssl rand -hex 32)"
  exit 1
fi
echo "PASS: DJANGO_SECRET_KEY (>=32 chars)"
if ! CHECK_OUT="$("$SCHED_PY" manage.py check 2>&1)"; then
  echo "$CHECK_OUT"
  echo "FAIL (config): 'manage.py check' failed under the deploy environment"
  exit 1
fi
echo "PASS: manage.py check"
if ! DRIFT_OUT="$("$SCHED_PY" manage.py makemigrations --check --dry-run 2>&1)"; then
  echo "$DRIFT_OUT"
  echo "FAIL (repo): model changes without migrations (see above) — commit the migration first"
  exit 1
fi
echo "PASS: no pending model changes"
if [ ! -f db.sqlite3 ] && [ -z "${DATABASE_URL:-}" ]; then
  echo "note: db.sqlite3 missing — the migrate step will create it"
else
  if ! MIG_PLAN="$("$SCHED_PY" manage.py showmigrations --plan 2>&1)"; then
    echo "$MIG_PLAN"
    echo "FAIL (db): database unreachable (manage.py showmigrations failed, see above)"
    exit 1
  fi
  PENDING="$(printf '%s\n' "$MIG_PLAN" | grep -c '^\[ \]' || true)"
  echo "PASS: database reachable (${PENDING} migration(s) pending — the migrate step applies them)"
fi
if [ "$CHECK_ONLY" -eq 1 ]; then
  echo "== check complete: deployable (nothing was changed) =="
  exit 0
fi

# WAL-safe, integrity-verified backup — scripts/backup.sh on SQLite, and on
# Postgres the same stages via scripts/backup_pg.sh (pg_dump -Fc + restore-
# verify). The old `cp db.sqlite3` here was a plain file copy of a live
# database: with a writer running it copies the main file only and leaves
# committed-but-uncheckpointed WAL pages behind, so the "backup" can be
# missing the last transactions or fail to open. Both scripts verify the
# result and print the off-box-copy status (docs/backups.md).
echo "== backup current DB (engine-appropriate backup script — verified) =="
if [ -n "${DATABASE_URL:-}" ]; then
  BACKUP_LABEL="pre-deploy $(git rev-parse --short HEAD 2>/dev/null || echo unknown)" \
    bash scripts/backup_pg.sh
else
  BACKUP_LABEL="pre-deploy $(git rev-parse --short HEAD 2>/dev/null || echo unknown)" \
    bash scripts/backup.sh
fi

echo "== update code =="
git pull

echo "== migrate =="
"$SCHED_PY" manage.py migrate

echo "== collectstatic =="
if grep -q '^STATIC_ROOT' config/settings.py; then
  "$SCHED_PY" manage.py collectstatic --noinput
else
  echo "STATIC_ROOT not set in config/settings.py — skipping collectstatic"
fi

echo "== seed (only with --seed-mock, and only into an empty DB — MOCK data is not for a real prod DB) =="
if [ "$SEED_MOCK" -eq 1 ]; then
  if [ -f db.sqlite3 ]; then
    COUNT=$("$SCHED_PY" -c 'import sqlite3; print(sqlite3.connect("db.sqlite3").execute("SELECT COUNT(*) FROM scheduler_session").fetchone()[0])')
  else
    COUNT=0
  fi
  if [ "$COUNT" -eq 0 ]; then
    "$SCHED_PY" manage.py seed_mock
    "$SCHED_PY" manage.py seed_faculty_rooms
  else
    echo "scheduler_session has ${COUNT} rows — not re-seeding"
  fi
else
  echo "skipped (pass --seed-mock for a demo/staging DB)"
fi

echo "== restart =="
bash -c "$APP_RESTART_CMD"
sleep "${APP_RESTART_WAIT:-3}"

echo "== smoke (probes answer, and the access gate is ON) =="
EXPECT_COMMIT="$(git rev-parse --short HEAD)" bash scripts/smoke.sh

echo "== done =="
echo "deploy complete — probe URLs:"
echo "  http://127.0.0.1:8001/healthz/"
echo "  http://127.0.0.1:8001/readyz/"

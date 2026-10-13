#!/usr/bin/env bash
# A5 P71 — one-command deploy (encodes docs/deploy_staging.md P64 recipe).
# Single box, SQLite, no Docker, no new services. Boring, fail-fast.
set -euo pipefail

cd "$(dirname "$0")/.."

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
command -v python >/dev/null 2>&1 || { echo "FAIL: python not found"; exit 1; }
python -c "import django" >/dev/null 2>&1 || { echo "FAIL: django not installed (pip install -r requirements.txt)"; exit 1; }
if [ ! -f db.sqlite3 ]; then
  echo "note: db.sqlite3 missing — migrate will create it"
fi

# WAL-safe, integrity-verified backup via the SQLite online backup API —
# scripts/backup.sh. The old `cp db.sqlite3` here was a plain file copy of a
# live database: with a writer running it copies the main file only and leaves
# committed-but-uncheckpointed WAL pages behind, so the "backup" can be missing
# the last transactions or fail to open. scripts/backup.sh also verifies the
# result and prints the off-box-copy status (docs/backups.md).
echo "== backup current DB (scripts/backup.sh — WAL-safe, verified) =="
BACKUP_LABEL="pre-deploy $(git rev-parse --short HEAD 2>/dev/null || echo unknown)" \
  bash scripts/backup.sh

echo "== update code =="
git pull

echo "== migrate =="
python manage.py migrate

echo "== collectstatic =="
if grep -q '^STATIC_ROOT' config/settings.py; then
  python manage.py collectstatic --noinput
else
  echo "STATIC_ROOT not set in config/settings.py — skipping collectstatic"
fi

echo "== seed (only if DB empty — never re-seed over data) =="
if [ -f db.sqlite3 ]; then
  COUNT=$(python -c 'import sqlite3; print(sqlite3.connect("db.sqlite3").execute("SELECT COUNT(*) FROM scheduler_session").fetchone()[0])')
else
  COUNT=0
fi
if [ "$COUNT" -eq 0 ]; then
  python manage.py seed_mock
else
  echo "scheduler_session has ${COUNT} rows — not re-seeding"
fi

echo "== smoke (probes answer, and the access gate is ON) =="
bash scripts/smoke.sh

echo "== done =="
echo "deploy complete — probe URLs:"
echo "  http://127.0.0.1:8001/healthz/"
echo "  http://127.0.0.1:8001/readyz/"

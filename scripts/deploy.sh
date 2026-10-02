#!/usr/bin/env bash
# A5 P71 — one-command deploy (encodes docs/deploy_staging.md P64 recipe).
# Single box, SQLite, no Docker, no new services. Boring, fail-fast.
set -euo pipefail

cd "$(dirname "$0")/.."

echo "== preflight =="
[ -f .env ] || { echo "FAIL: .env missing (see docs/deploy_staging.md section 1)"; exit 1; }
command -v python >/dev/null 2>&1 || { echo "FAIL: python not found"; exit 1; }
python -c "import django" >/dev/null 2>&1 || { echo "FAIL: django not installed (pip install -r requirements.txt)"; exit 1; }
if [ ! -f db.sqlite3 ]; then
  echo "note: db.sqlite3 missing — migrate will create it"
fi

echo "== backup current DB (hot-copy, docs/backups.md) =="
mkdir -p backups
STAMP=$(date +%F-%H%M%S)
if [ -f db.sqlite3 ]; then
  cp db.sqlite3 "backups/db.${STAMP}.sqlite3"
  echo "backed up to backups/db.${STAMP}.sqlite3"
else
  echo "no db.sqlite3 to backup (fresh checkout)"
fi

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

echo "== smoke =="
probe() {
  url="$1"
  if command -v curl >/dev/null 2>&1; then
    code=$(curl -s -o /dev/null -w '%{http_code}' "$url")
  else
    code=$(python -c 'import urllib.request, sys
try:
    print(urllib.request.urlopen(sys.argv[1], timeout=5).status)
except Exception:
    print(000)' "$url")
  fi
  echo "${code} ${url}"
  [ "$code" = "200" ] || { echo "FAIL: ${url} returned ${code}"; exit 1; }
}
probe http://127.0.0.1:8001/healthz/
probe http://127.0.0.1:8001/readyz/

echo "== done =="
echo "deploy complete — probe URLs:"
echo "  http://127.0.0.1:8001/healthz/"
echo "  http://127.0.0.1:8001/readyz/"

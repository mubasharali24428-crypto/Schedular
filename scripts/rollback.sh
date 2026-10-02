#!/usr/bin/env bash
# A5 P71 — one-command rollback: restore the latest backups/*.sqlite3 over db.sqlite3.
# Boring, fail-fast. Never destroys the only copy: backs up current state first.
set -euo pipefail

cd "$(dirname "$0")/.."

echo "== find latest backup =="
LATEST=$(ls -t backups/*.sqlite3 2>/dev/null | head -n 1 || true)
if [ -z "$LATEST" ]; then
  echo "FAIL: no backup in backups/ — nothing to roll back to"
  exit 1
fi
echo "latest backup: ${LATEST}"

echo "== backup current state first (never destroy the only copy) =="
mkdir -p backups
STAMP=$(date +%F-%H%M%S)
if [ -f db.sqlite3 ]; then
  cp db.sqlite3 "backups/db.${STAMP}.sqlite3"
  echo "current state backed up to backups/db.${STAMP}.sqlite3"
else
  echo "no db.sqlite3 present — nothing to preserve"
fi

echo "== restore =="
echo "note: on a live box, stop the server first (docs/backups.md — quiescent DB)"
cp "${LATEST}" db.sqlite3
echo "restored ${LATEST} over db.sqlite3"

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
echo "rolled back to ${LATEST} — probe URLs:"
echo "  http://127.0.0.1:8001/healthz"
echo "  http://127.0.0.1:8001/readyz"

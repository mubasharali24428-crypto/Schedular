#!/usr/bin/env bash
# A5 P71 — one-command rollback: restore the latest backups/*.sqlite3 over db.sqlite3.
# Boring, fail-fast. Never destroys the only copy: backs up current state first.
set -euo pipefail

cd "$(dirname "$0")/.."

# Single port for the whole project — README "Ports", Dockerfile CMD,
# docker-compose.yml, scripts/deploy.sh. Override for a different box.
APP_URL=${APP_URL:-http://127.0.0.1:8001}

echo "== find latest backup =="
LATEST=$(ls -t backups/*.sqlite3 2>/dev/null | head -n 1 || true)
if [ -z "${LATEST}" ]; then
  echo "FAIL: no backup in backups/ — nothing to roll back to"
  exit 1
fi
echo "latest backup: ${LATEST} ($(wc -c < "${LATEST}" | tr -d ' ') bytes, taken $(date -u -r "${LATEST}" +%FT%TZ 2>/dev/null || echo unknown))"

# --- Verify the backup BEFORE it can overwrite a working database -----------
# A rollback to a corrupt file is worse than no rollback: it converts a bad
# deploy into data loss. PRAGMA integrity_check reads every page.
#
# The check opens ${LATEST} mode=rw, not mode=ro -- same fix, same reason, as
# scripts/backup.sh:129. A backup of a WAL-mode source is itself WAL-mode
# (.backup copies page 1 verbatim, so the write/read version bytes are 2), and
# once the -wal is checkpointed away the file has no frames left to fall back
# on. A bare read-only connection then has no WAL index to build and the refusal
# is not portable: stock macOS sqlite3 (/usr/bin/sqlite3, 3.51.0) answers such a
# byte-perfect 301-row backup with
#     Error: in prepare, unable to open database file (14)
# while /Users/user/1/bin/sqlite3 (3.51.2) answers `ok`. Read-only on a *good*
# backup, the gate would therefore refuse to restore at all on any box whose
# sqlite3 is the system one -- the DR tool refusing to restore, exactly when it
# is needed. Read-write on the COPY is safe: it builds the WAL index, applies
# whatever frames .backup left behind, and closes by checkpointing, leaving the
# backup as one self-contained file that needs no sidecars at all. It writes only
# inside backups/; db.sqlite3 is never opened by this gate (the restore below is
# a plain `cp`), and scripts/backup.sh opens the source mode=ro, so the live
# database is not opened read-write anywhere on this path.
#
# The emptiness guard is the same hole backup.sh had, and it matters MORE here:
# a vanished or truncated backup is what an interrupted copy or a full disk
# leaves behind -- precisely the situation that sends you to the DR tool. Zero
# bytes verifies `ok` on every binary and both modes, because SQLite treats an
# empty file as a valid empty database. Without the guard a bare path would let
# the CLI *create* the missing file and verify that nothing as `ok`, and
# rollback.sh would report success having restored nothing.
if [ ! -s "${LATEST}" ]; then
  echo "FAIL: ${LATEST} is missing or empty — there is nothing to verify"
  echo "      refusing to overwrite db.sqlite3 with it — pick an older backup:"
  echo "      ls -t backups/*.sqlite3"
  exit 1
fi
echo "== verify backup integrity (PRAGMA integrity_check) =="
if command -v sqlite3 >/dev/null 2>&1; then
  INTEGRITY=$(sqlite3 "file:${LATEST}?mode=rw" "PRAGMA integrity_check;" 2>&1) || true
else
  INTEGRITY=$(python3 - "${LATEST}" <<'PY' 2>&1 || true
import sqlite3
import sys

con = sqlite3.connect(f"file:{sys.argv[1]}?mode=rw", uri=True)
try:
    print(con.execute("PRAGMA integrity_check;").fetchone()[0])
finally:
    con.close()
PY
  )
fi
if [ "${INTEGRITY}" != "ok" ]; then
  echo "FAIL: ${LATEST} failed integrity_check: ${INTEGRITY}"
  echo "      refusing to overwrite db.sqlite3 with it — pick an older backup:"
  echo "      ls -t backups/*.sqlite3"
  exit 1
fi
echo "integrity_check: ok"

# --- Loud, unconditional warning about the running server -------------------
# This matters: SQLite keeps the open file handle, so a server that is still up
# keeps serving the PRE-rollback database even though db.sqlite3 on disk has
# changed. The restore below does NOT take effect until the server restarts.
echo
echo "  ############################################################"
echo "  #  THE SERVER IS STILL RUNNING — RESTORE NOT YET VISIBLE  #"
echo "  #  db.sqlite3 is overwritten below, but a live server keeps #"
echo "  #  the OLD file handle open and will serve the PRE-rollback #"
echo "  #  database until it restarts. Restart it right after:      #"
echo "  #      docker compose restart web                            #"
echo "  #      systemctl restart scheduler   # bare-metal           #"
echo "  ############################################################"
echo
if curl -s -o /dev/null --max-time 2 "${APP_URL}/" 2>/dev/null; then
  echo "WARNING: something IS answering on ${APP_URL} — restart it or this rollback does nothing."
fi

# --- Preserve current state first (never destroy the only copy) ------------
# WAL-safe + verified, via scripts/backup.sh. NOT `cp db.sqlite3`: a plain file
# copy of a live database can miss WAL-resident commits (docs/backups.md).
echo "== preserve current state first (scripts/backup.sh — never a plain cp db.sqlite3 on a live box) =="
if [ -f db.sqlite3 ]; then
  BACKUP_LABEL="pre-rollback preserve" bash scripts/backup.sh
else
  echo "no db.sqlite3 present — nothing to preserve"
fi

echo "== restore =="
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
probe "${APP_URL}/healthz/"
probe "${APP_URL}/readyz/"

echo "== done =="
echo "rolled back to ${LATEST} — probe URLs:"
echo "  ${APP_URL}/healthz"
echo "  ${APP_URL}/readyz"
echo "RESTART THE SERVER to serve the restored database."

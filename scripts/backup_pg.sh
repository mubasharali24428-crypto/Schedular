#!/usr/bin/env bash
# Postgres counterpart to scripts/backup.sh: dumped, RESTORE-VERIFIED,
# retained, optionally off-box backup — the drill the pg_verify_backup
# command exists for.
#
# Why a separate script: backup.sh's SQLite machinery (WAL sidecars,
# integrity PRAGMA, .backup API) does not map onto Postgres, and grafting
# per-engine conditionals into it would put a carefully tuned path at risk.
# Same env names, same exit codes, same manifest keys as backup.sh so cron
# and docs treat the two uniformly.
#
# Method: pg_dump --format=custom (compressed, restore-checkable), then
# `manage.py verify_backup --backup <file>`, which pg_restores the dump into
# a throwaway scratch database on the same server (createdb → restore
# exit-on-error → migrate-parity → probe COUNTs → dropdb). A dump that does
# not restore is deleted here, not kept: an unverified backup is not a backup.
#
# Env (all optional except DATABASE_URL):
#   DATABASE_URL           postgres connection string — REQUIRED, this script
#                          refuses to run without one (set DATABASE_URL="" to
#                          make an accidental SQLite run loud)
#   BACKUP_DIR             destination dir      (default backups/)
#   BACKUP_KEEP_DAILY      keep newest N days   (default 7)
#   BACKUP_KEEP_WEEKLY     keep newest N weeks  (default 4)
#   BACKUP_PRUNE           0 disables pruning   (default 1)
#   BACKUP_REMOTE          rsync/scp destination; unset = loud warning and
#                          exit 3 when BACKUP_REQUIRE_REMOTE=1
#   BACKUP_REQUIRE_REMOTE  1 = fail when no off-box copy happened (default 0)
#   BACKUP_LABEL           free-text tag printed in the manifest (default none)
#
# Exit codes (mirror backup.sh): 0 ok · 1 backup/verify failed ·
# 2 usage/config error · 3 off-box copy required but not done
set -euo pipefail

cd "$(dirname "$0")/.."

# Backups hold every student/teacher record: owner-only (0600 files, 0700 dir).
umask 077

if [ -z "${DATABASE_URL:-}" ]; then
  echo "FAIL: DATABASE_URL is not set — backup_pg.sh backs up the Postgres server only; use scripts/backup.sh for SQLite"
  exit 2
fi

for tool in pg_dump pg_restore createdb dropdb python3; do
  command -v "${tool}" >/dev/null 2>&1 || {
    echo "FAIL: ${tool} not found on PATH — Postgres client tools are required"
    exit 2
  }
done

BACKUP_DIR=${BACKUP_DIR:-backups}
KEEP_DAILY=${BACKUP_KEEP_DAILY:-7}
KEEP_WEEKLY=${BACKUP_KEEP_WEEKLY:-4}
PRUNE=${BACKUP_PRUNE:-1}
REMOTE=${BACKUP_REMOTE:-}
REQUIRE_REMOTE=${BACKUP_REQUIRE_REMOTE:-0}
LABEL=${BACKUP_LABEL:-}

for pair in "BACKUP_KEEP_DAILY:$KEEP_DAILY" "BACKUP_KEEP_WEEKLY:$KEEP_WEEKLY"; do
  case "${pair#*:}" in
    ''|*[!0-9]*) echo "FAIL: ${pair%%:*} must be a non-negative integer"; exit 2 ;;
  esac
done

STAMP=$(date -u +%F-%H%M%SZ)
NOW_ISO=$(date -u +%FT%TZ)
DEST="${BACKUP_DIR}/db.${STAMP}.pgdump"
MANIFEST="${BACKUP_DIR}/LAST_BACKUP.txt"

mkdir -p "${BACKUP_DIR}"  # 0700 when created, via the umask above
# Refuse to overwrite: a stale file at this path means the clock moved backwards.
[ ! -e "${DEST}" ] || { echo "FAIL: ${DEST} already exists — refusing to overwrite"; exit 1; }

echo "== backup =="
echo "source: ${DATABASE_URL%%\?*} (credentials elided)"
echo "dest:   ${DEST}"

# --- 1. Consistent dump (pg_dump -Fc) ---------------------------------------
# A pg_dump runs inside a single MVCC snapshot: consistent with concurrent
# writers by construction, read-only against the server. Credentials go in
# via PG* env parsed from DATABASE_URL so the password is never in argv
# (visible in `ps` to every local user). Each line exports: plain eval
# assignments would be shell variables the pg_* child processes never see.
eval "$(DATABASE_URL="${DATABASE_URL}" python3 - <<'PY'
import os
import urllib.parse as up

u = up.urlparse(os.environ["DATABASE_URL"])
q = lambda v: (v or "").replace("'", "'\\''")
print(f"export PGHOST='{q(u.hostname)}'")
print(f"export PGPORT='{q(u.port)}'")
print(f"export PGUSER='{q(u.username)}'")
print(f"export PGPASSWORD='{q(u.password)}'")
print(f"export PGDATABASE='{q((u.path or '').lstrip('/'))}'")
PY
)"
if ! pg_dump --format=custom --file="${DEST}"; then
  echo "FAIL: pg_dump failed (server unreachable or credentials rejected)"
  rm -f "${DEST}"
  exit 1
fi

# --- 2. Verify by restoring (7.3) --------------------------------------------
# The strongest check available on Postgres: pg_restore the dump into a
# scratch database, run the migration-parity + probe checks, drop the scratch.
# verify_backup audits success/failure to the audit chain and exits non-zero
# on any finding; the dump file is only kept when the restore succeeded.
if ! python3 manage.py verify_backup --backup "${DEST}"; then
  echo "FAIL: restore verification failed — deleting the dump (keep nothing that does not restore)"
  rm -f "${DEST}"
  exit 1
fi
echo "verified: pg_restore into scratch + probes = ok (see audit chain)"

# --- 3. Retention: keep N newest daily + M newest weekly ---------------------
PRUNED=0
TOUCHED=0
if [ "${PRUNE}" != "0" ]; then
  day_seen=""
  week_seen=""
  day_n=0
  week_n=0
  # Same rules as backup.sh: only this script's own naming scheme is eligible,
  # unclassifiable dates are kept, and deletion is bounded by retention.
  while IFS= read -r f; do
    [ -n "${f}" ] || continue
    base=${f##*/}
    day=${base:3:10}
    doy=$(date -u -d "${day}" +%j 2>/dev/null || date -u -j -f "%Y-%m-%d" "${day}" +%j 2>/dev/null || true)
    case "${doy}" in
      ''|*[!0-9]*)
        echo "  kept (unclassifiable date): ${base}"
        continue
        ;;
    esac
    wkey="${day:0:4}-$(( (doy + 6) / 7 ))"
    if [ -z "${day_seen}" ] || ! printf '%s\n' "${day_seen}" | grep -qx "${day}"; then
      if [ "${day_n}" -lt "${KEEP_DAILY}" ]; then
        day_n=$((day_n + 1))
        day_seen="${day_seen}${day}
"
        TOUCHED=$((TOUCHED + 1))
        continue
      fi
    fi
    if [ -z "${week_seen}" ] || ! printf '%s\n' "${week_seen}" | grep -qx "${wkey}"; then
      if [ "${week_n}" -lt "${KEEP_WEEKLY}" ]; then
        week_n=$((week_n + 1))
        week_seen="${week_seen}${wkey}
"
        TOUCHED=$((TOUCHED + 1))
        continue
      fi
    fi
    echo "  pruned: ${base}"
    rm -f "${f}"
    PRUNED=$((PRUNED + 1))
  done <<EOF
$(ls -t "${BACKUP_DIR}"/db.[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9]Z.pgdump 2>/dev/null || true)
EOF
  echo "retention: keep ${KEEP_DAILY} daily + ${KEEP_WEEKLY} weekly · ${TOUCHED} kept · ${PRUNED} pruned"
else
  echo "retention: pruning disabled (BACKUP_PRUNE=0)"
fi

# --- 4. Off-box push (optional, but never silent) — same contract as backup.sh
OFFBOX="SKIPPED — BACKUP_REMOTE is unset"
PUSHED=0
if [ -n "${REMOTE}" ]; then
  if command -v rsync >/dev/null 2>&1; then
    rsync -az -- "${DEST}" "${REMOTE}/" >/dev/null
    DRIFT=$(rsync -aznci -- "${DEST}" "${REMOTE}/" 2>/dev/null | wc -l | tr -d ' ')
    if [ "${DRIFT}" != "0" ]; then
      echo "FAIL: off-box copy at ${REMOTE} differs from ${DEST} after push"
      exit 1
    fi
    OFFBOX="PUSHED + checksum-verified (rsync) → ${REMOTE}"
    PUSHED=1
  elif command -v scp >/dev/null 2>&1; then
    scp -q "${DEST}" "${REMOTE}/"
    OFFBOX="PUSHED (scp, no checksum verification available) → ${REMOTE}"
    PUSHED=1
  else
    echo "FAIL: BACKUP_REMOTE=${REMOTE} but neither rsync nor scp is installed"
    exit 1
  fi
  echo "off-box: ${OFFBOX}"
else
  echo
  echo "  ############################################################"
  echo "  #  WARNING — NO OFF-BOX COPY WAS MADE                      #"
  echo "  #  This backup exists ONLY on this box. If this box dies,  #"
  echo "  #  so does the backup (fix #58). Set BACKUP_REMOTE to an   #"
  echo "  #  rsync/scp destination to close this gap.                #"
  echo "  ############################################################"
fi

# --- 5. Manifest ------------------------------------------------------------
SIZE=$(wc -c < "${DEST}" | tr -d ' ')
{
  echo "timestamp    : ${NOW_ISO}"
  echo "source       : ${DATABASE_URL%%\?*} (credentials elided)"
  echo "destination  : ${DEST}"
  echo "size_bytes   : ${SIZE}"
  echo "method       : pg_dump -Fc + restore-verify (manage.py verify_backup)"
  echo "integrity    : ok (pg_restore into scratch, probes answered)"
  echo "off_box_copy : ${OFFBOX}"
  echo "label        : ${LABEL:-none}"
} > "${MANIFEST}"

echo
echo "== manifest (also saved to ${MANIFEST}) =="
sed 's/^/  /' "${MANIFEST}"

if [ "${PUSHED}" -eq 0 ] && [ "${REQUIRE_REMOTE}" = "1" ]; then
  echo
  echo "FAIL: BACKUP_REQUIRE_REMOTE=1 and no off-box copy was made"
  exit 3
fi
echo "== done =="

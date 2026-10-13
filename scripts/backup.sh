#!/usr/bin/env bash
# WAL-safe, verified, retained, optionally off-box SQLite backup.
#
# Fix #58 (docs/security_checklist_v2.md "Off-box backup copy" = outstanding
# human action) and fix #59 (scripts/deploy.sh used `cp db.sqlite3`, which is
# NOT safe while the server has the database open — it copies the main file and
# leaves committed-but-uncheckpointed WAL pages behind).
#
# Method: SQLite's online backup API (the `.backup` command / the Python
# sqlite3.Connection.backup() wrapper). It copies page-by-page through the
# pager, so it is consistent even with a writer running, and it reads the source
# read-only — a backup never mutates the database it is protecting.
#
# Env (all optional):
#   DB_PATH                source db            (default db.sqlite3)
#   BACKUP_DIR             destination dir      (default backups/)
#   BACKUP_KEEP_DAILY      keep newest N days   (default 7)
#   BACKUP_KEEP_WEEKLY     keep newest N weeks  (default 4)
#   BACKUP_PRUNE           0 disables pruning   (default 1)
#   BACKUP_REMOTE          rsync/scp destination, e.g. ops@offsite:/srv/sched-backups/
#                          unset = no off-box copy, loud warning + exit 3 when
#                          BACKUP_REQUIRE_REMOTE=1
#   BACKUP_REQUIRE_REMOTE  1 = fail when no off-box copy happened (default 0)
#   BACKUP_LABEL           free-text tag printed in the manifest (default none)
#
# Exit codes: 0 ok (or skipped: no source db) · 1 backup/verify failed ·
#             2 usage/config error · 3 off-box copy required but not done,
#             or DATABASE_URL is set (SQLite-only script).
set -euo pipefail

cd "$(dirname "$0")/.."

# Backups hold every student/teacher record: owner-only (0600 files, 0700 dir).
umask 077

# This script backs up SQLite only. With DATABASE_URL set the app is not using db.sqlite3, so a
# "backup" of it (or a SKIPPED exit 0) would silently protect nothing. Fail loudly until a
# pg_dump path exists (docs/postgres_trigger.md: Postgres is trigger-gated).
if [ -n "${DATABASE_URL:-}" ]; then
  echo "FAIL: DATABASE_URL is set — backup.sh covers SQLite only; back up the database server instead"
  exit 3
fi

DB_PATH=${DB_PATH:-db.sqlite3}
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
DEST="${BACKUP_DIR}/db.${STAMP}.sqlite3"
MANIFEST="${BACKUP_DIR}/LAST_BACKUP.txt"

if [ ! -f "${DB_PATH}" ]; then
  echo "SKIPPED: no database at ${DB_PATH} (fresh checkout — nothing to protect yet)"
  exit 0
fi

mkdir -p "${BACKUP_DIR}"  # 0700 when created, via the umask above
# Refuse to overwrite: a stale file at this path means the clock moved backwards.
[ ! -e "${DEST}" ] || { echo "FAIL: ${DEST} already exists — refusing to overwrite"; exit 1; }

echo "== backup =="
echo "source: ${DB_PATH} ($(wc -c < "${DB_PATH}" | tr -d ' ') bytes)"
echo "dest:   ${DEST}"

# --- 1. WAL-safe copy via the SQLite online backup API ---------------------
# The source is opened mode=ro first — read-only, so this script cannot
# mutate what it protects, and WAL-resident commits are read whenever a
# -wal exists. If, and only if, that open was refused AND the source is a
# WAL-mode database with no -wal and no -journal sidecar — the state a
# stopped server leaves, every committed transaction already checkpointed
# into the main file — the copy is retried mode=ro&immutable=1.
#
# Why the retry exists: stock macOS /usr/bin/sqlite3 (3.51.0) refuses a
# read-only open of exactly that state — `Error: unable to open database
# file (14)` — because it will not build the WAL index for a sidecar-less
# WAL database itself, while newer builds (3.51.2+) and every non-WAL
# source open fine. immutable=1 makes SQLite read the main file directly
# and build no WAL index (and no sidecar) at all.
#
# Why the retry is safe, and gated so narrowly:
# * No -wal means no WAL-resident commits exist — they were checkpointed
#   into the main file — so the immutable read cannot miss a row.
#   immutable=1 must never be the first attempt: with a -wal present it
#   silently ignores the WAL's frames, and 301 rows back up as 1.
# * No -wal and no -shm also mean no writer is running: an active WAL
#   writer holds its -wal and -shm open. So the immutable assumption
#   "nothing can change this file" holds for the duration of the copy.
# * A -journal sidecar means a writer died mid-transaction and the main
#   file may be torn; only journal recovery can fix that, and a read-only
#   connection cannot run it. Such a source — like a locked database or a
#   file that is not a database at all — fails both attempts and still
#   reaches the FAIL below: nothing that previously failed loudly now
#   succeeds silently.
# * Both URIs are mode=ro. A read-write open was ruled out — it could
#   checkpoint the WAL and rewrite the very file this script exists to
#   protect.
BACKUP_OK=1
if command -v sqlite3 >/dev/null 2>&1; then
  METHOD="sqlite3 CLI .backup (online backup API)"
  COPIED=0
  if sqlite3 "file:${DB_PATH}?mode=ro" ".backup '${DEST}'"; then
    COPIED=1
  elif [ "$(od -An -tx1 -j 18 -N 2 "${DB_PATH}" 2>/dev/null | tr -d ' \n')" = "0202" ] \
       && [ ! -e "${DB_PATH}-wal" ] && [ ! -e "${DB_PATH}-journal" ]; then
    # The refused attempt may have created ${DEST} empty before failing
    # on the source; start the retry from a clean path.
    rm -f "${DEST}"
    if sqlite3 "file:${DB_PATH}?mode=ro&immutable=1" ".backup '${DEST}'"; then
      COPIED=1
    fi
  fi
  if [ "${COPIED}" -ne 1 ]; then
    echo "FAIL: sqlite3 .backup failed (source unreadable or not a database)"
    BACKUP_OK=0
  fi
else
  METHOD="python3 sqlite3.Connection.backup() (online backup API)"
  echo "note: sqlite3 CLI not found — falling back to the stdlib python3 path"
  if ! python3 - "${DB_PATH}" "${DEST}" <<'PYEOF'
import os
import sqlite3
import sys

# The same two-step open as the sqlite3 CLI branch above, for hosts whose
# python3 links a sqlite that refuses a read-only open of a sidecar-less
# WAL database (the macOS system python links 3.51.0). mode=ro runs first
# and reads WAL-resident commits whenever a -wal exists; mode=ro&immutable=1
# runs only for a sidecar-less WAL source, where every committed row is
# already in the main file, so the immutable read is complete and no WAL
# index — and no sidecar — is ever built. The source stays read-only
# throughout; a read-write open was ruled out because it could checkpoint
# the WAL and rewrite the file this script exists to protect.
def sidecar_less_wal(path):
    try:
        with open(path, "rb") as fh:
            header = fh.read(20)
    except OSError:
        return False
    if len(header) < 20 or header[18:20] != b"\x02\x02":
        return False
    return not (os.path.exists(path + "-wal") or os.path.exists(path + "-journal"))

uris = [f"file:{sys.argv[1]}?mode=ro"]
if sidecar_less_wal(sys.argv[1]):
    uris.append(f"file:{sys.argv[1]}?mode=ro&immutable=1")

for uri in uris:
    try:
        src = sqlite3.connect(uri, uri=True)
        dst = sqlite3.connect(sys.argv[2])
        try:
            with dst:
                src.backup(dst)
        finally:
            dst.close()
            src.close()
        break
    except sqlite3.OperationalError:
        # A refused attempt can leave a partial destination behind; the
        # next attempt must not back up into it.
        try:
            os.remove(sys.argv[2])
        except FileNotFoundError:
            pass
else:
    sys.exit("unable to open database file (source unreadable or not a database)")
PYEOF
  then
    echo "FAIL: python3 sqlite3 backup failed (source unreadable or not a database)"
    BACKUP_OK=0
  fi
fi
if [ "${BACKUP_OK}" -ne 1 ]; then
  echo "      discarding partial ${DEST} — a half-written file is not a backup"
  rm -f "${DEST}"
  exit 1
fi

# --- 2. Verify: an unverified backup is not a backup ----------------------
# `|| true` on both branches, the same idiom scripts/rollback.sh:25 already
# uses. A corrupt page makes PRAGMA integrity_check exit non-zero (11,
# SQLITE_CORRUPT), which under `set -e` kills the script at this assignment --
# before the comparison below, before the FAIL: diagnostic, and before the rm --
# so the corrupt copy is left in backups/ as the "latest" backup rollback.sh
# would pick. The check's exit code is data here, not a shell error: a non-zero
# integrity result has to REACH the gate below, which is what deletes the file
# and returns the documented exit 1.
#
# The check opens ${DEST} mode=rw, not mode=ro. A backup of a WAL-mode source
# is itself WAL-mode: .backup copies page 1 verbatim, so its write/read version
# bytes are 2, and the file cannot be read at all without a -shm WAL index. A
# bare read-only connection refuses to build one, and that refusal is not
# portable: stock macOS sqlite3 (/usr/bin/sqlite3, 3.51.0) answers such a file
# with `Error: in prepare, unable to open database file (14)`. This gate would
# then call a byte-perfect 301-row backup corrupt, delete it and exit 1 -- a
# total backup outage on any box whose sqlite3 is the system one. Read-write on
# the COPY is safe: it builds the WAL index, applies whatever frames .backup
# left in it, and closes by checkpointing, leaving the backup as one
# self-contained file that needs no sidecars at all. The SOURCE is still only
# ever opened mode=ro, above.
#
# `mode=rw` rather than a bare path, because a bare path lets the sqlite3 CLI
# create the database: a ${DEST} that had vanished would be re-created as an
# empty file that verifies "ok" forever after. Hence the non-empty guard.
if [ ! -s "${DEST}" ]; then
  echo "FAIL: ${DEST} is missing or empty - the copy produced nothing to verify"
  rm -f "${DEST}" "${DEST}-wal" "${DEST}-shm"
  exit 1
fi
if command -v sqlite3 >/dev/null 2>&1; then
  INTEGRITY=$(sqlite3 "file:${DEST}?mode=rw" "PRAGMA integrity_check;" 2>&1) || true
else
  INTEGRITY=$(python3 - "${DEST}" <<'PY' 2>&1 || true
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
  echo "FAIL: PRAGMA integrity_check on ${DEST} returned: ${INTEGRITY}"
  echo "      deleting the bad file — keeping a corrupt 'backup' is worse than none"
  rm -f "${DEST}"
  exit 1
fi
echo "verified: PRAGMA integrity_check = ok"

# --- 3. Retention: keep N newest daily + M newest weekly --------------------
PRUNED=0
TOUCHED=0
if [ "${PRUNE}" != "0" ]; then
  day_seen=""
  week_seen=""
  day_n=0
  week_n=0
  # Only files this script's own naming scheme are eligible for deletion.
  # Anything else in backups/ (hand-copies, drill fixtures like db.good.sqlite3)
  # is left alone. A WAL-mode source makes `.backup` leave a 32 KB -shm and an
  # empty -wal beside each backup (the header's write/read version bytes are
  # 2, so the copy is itself a WAL-mode database). Those belong to the backup
  # they sit next to and are removed with it when it is pruned; the sidecars of
  # a KEPT backup are left in place, because `rm <db>-wal` is precisely the
  # operation that turns a recoverable file into a data-losing one, and nothing
  # here needs them gone. Bounded either way: retention caps the set.
  while IFS= read -r f; do
    [ -n "${f}" ] || continue
    base=${f##*/}
    day=${base:3:10}
    # day-of-year via GNU date, then BSD date (macOS); both are coreutils/BSD,
    # no extra dependency. If neither can parse, we keep the file: never delete
    # something we cannot classify.
    doy=$(date -u -d "${day}" +%j 2>/dev/null || date -u -j -f "%Y-%m-%d" "${day}" +%j 2>/dev/null || true)
    case "${doy}" in
      ''|*[!0-9]*)
        echo "  kept (unclassifiable date): ${base}"
        continue
        ;;
    esac
    # 7-day bucket per calendar year. Deliberately NOT ISO week: `date`'s %V/%G
    # are GNU-only and this must work on macOS too. Retention granularity of
    # one week is unaffected; only the bucket boundary differs by up to a day.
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
    # ${base}'s -wal/-shm sidecars go with it. Neither matches the
    # db.<STAMP>.sqlite3 glob above, so without this they outlive every pruned
    # backup forever and grow by one 32 KB -shm per run. Only ${f} itself is
    # still reachable: the glob is unchanged, so a foreign file (a hand-copy,
    # a .bak, an unparseable date) never reaches this branch, and the sidecar
    # names are derived from a file this loop has just decided to delete.
    # The sidecars of a KEPT backup are deliberately left alone -- see above.
    rm -f "${f}" "${f}-wal" "${f}-shm"
    PRUNED=$((PRUNED + 1))
  done <<EOF
$(ls -t "${BACKUP_DIR}"/db.[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]-[0-9][0-9][0-9][0-9][0-9][0-9]Z.sqlite3 2>/dev/null || true)
EOF
  echo "retention: keep ${KEEP_DAILY} daily + ${KEEP_WEEKLY} weekly · ${TOUCHED} kept · ${PRUNED} pruned"
else
  echo "retention: pruning disabled (BACKUP_PRUNE=0)"
fi

# --- 4. Off-box push (optional, but never silent) -------------------------
OFFBOX="SKIPPED — BACKUP_REMOTE is unset"
PUSHED=0
if [ -n "${REMOTE}" ]; then
  if command -v rsync >/dev/null 2>&1; then
    rsync -az -- "${DEST}" "${REMOTE}/" >/dev/null
    # Prove the remote copy is byte-identical rather than trusting the exit code.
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

# --- 5. Manifest ----------------------------------------------------------
SIZE=$(wc -c < "${DEST}" | tr -d ' ')
{
  echo "timestamp    : ${NOW_ISO}"
  echo "source       : ${DB_PATH}"
  echo "destination  : ${DEST}"
  echo "size_bytes   : ${SIZE}"
  echo "method       : ${METHOD}"
  echo "integrity    : ok (PRAGMA integrity_check)"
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

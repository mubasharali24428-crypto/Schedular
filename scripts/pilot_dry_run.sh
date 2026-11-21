#!/usr/bin/env bash
# Batch 2 — pilot rehearsal: dry-run the bundled OFFICIAL-shaped CSVs (fixtures/pilot_rehearsal/)
# and smoke export.shadow.compare. No DB writes. Human CSVs: pass paths as args or see docs/pilot_data_request.md.
set -euo pipefail
cd "$(dirname "$0")/.."
. "$(dirname "$0")/sched_python.sh"
sched_resolve_python || { echo "FAIL: no Python with Django (set SCHED_PYTHON=…)"; exit 1; }

ROOMS="${1:-fixtures/pilot_rehearsal/rooms.csv}"
SESSIONS="${2:-fixtures/pilot_rehearsal/sessions.csv}"
for f in "$ROOMS" "$SESSIONS"; do
  [ -f "$f" ] || { echo "FAIL: missing $f"; exit 2; }
done

echo "== pilot dry-run: rooms ($ROOMS) =="
# Capture, then ALWAYS show: a crashed import must not die silently under set -e
# with its traceback locked inside a dead variable (that is how a CI-only
# failure becomes undiagnosable — seen 2026-11-21, SQLite job).
ROOM_OUT="$("$SCHED_PY" manage.py import_rooms "$ROOMS" 2>&1)" || {
  echo "$ROOM_OUT"; echo "FAIL: rooms import exited non-zero"; exit 1; }
echo "$ROOM_OUT"
echo "$ROOM_OUT" | grep -qE '^[0-9]+ ok, 0 rejected of [1-9][0-9]* rows$' \
  || { echo "FAIL: rooms import dry-run did not report 0 rejected"; exit 1; }

echo "== pilot dry-run: sessions ($SESSIONS) =="
SESS_OUT="$("$SCHED_PY" manage.py import_sessions "$SESSIONS" 2>&1)" || {
  echo "$SESS_OUT"; echo "FAIL: sessions import exited non-zero"; exit 1; }
echo "$SESS_OUT"
echo "$SESS_OUT" | grep -qE '^[0-9]+ ok, 0 rejected of [1-9][0-9]* rows$' \
  || { echo "FAIL: sessions import dry-run did not report 0 rejected"; exit 1; }

echo "== shadow harness (export/shadow.py) =="
"$SCHED_PY" -c "
from export.shadow import compare
out = compare([], [], [])
assert out['matched'] == [] and out['notes']
print('shadow compare module OK')
"

echo "== pilot_dry_run.sh: PASS (zero REJECTs on bundled samples) =="
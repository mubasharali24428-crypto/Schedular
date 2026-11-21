#!/usr/bin/env bash
# Fast verification gate: excludes the 100 `slow` solver matrix/determinism tests.
# Measured ~2.5 min on the dev box; the 300s watchdog turns a hang into exit 124.
# The full suite (slow included) runs in CI on the nightly or a `full_suite=true`
# dispatch — see docs/runbook.md. The interpreter is resolved, not assumed:
# SCHED_PYTHON=/path/to/python overrides it (scripts/sched_python.sh).
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/sched_python.sh
sched_resolve_python

"$SCHED_PY" - <<'PY'
import subprocess
import sys

cmd = [sys.executable, "-m", "pytest", "-q", "-m", "not slow", "--disable-warnings"]
try:
    raise SystemExit(subprocess.call(cmd, timeout=300))
except subprocess.TimeoutExpired:
    print("test_fast: exceeded the 300s budget — treat as a hang, not a pass", file=sys.stderr)
    raise SystemExit(124)
PY

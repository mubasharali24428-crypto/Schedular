#!/usr/bin/env bash
# Fast verification gate: excludes the 100 `slow` solver matrix/determinism tests.
# Measured ~2.5 min on the dev box; the 300s watchdog turns a hang into exit 124.
# The full suite (slow included) is the nightly CI job and takes ~8 min.
set -euo pipefail
cd "$(dirname "$0")/.."

python3 - <<'PY'
import subprocess
import sys

cmd = [sys.executable, "-m", "pytest", "-q", "-m", "not slow", "--disable-warnings"]
try:
    raise SystemExit(subprocess.call(cmd, timeout=300))
except subprocess.TimeoutExpired:
    print("test_fast: exceeded the 300s budget — treat as a hang, not a pass", file=sys.stderr)
    raise SystemExit(124)
PY

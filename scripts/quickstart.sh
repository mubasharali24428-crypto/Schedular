#!/usr/bin/env bash
# A5 P94 — first-run quickstart: install -> migrate -> seed -> check -> smoke.
# Idempotent and safe to re-run (seed_mock leaves existing rows alone).
# Short GIFs declined (no screen recorder on the box); see docs/assets/*.png.
# The interpreter is resolved, not assumed (scripts/sched_python.sh); override with
# SCHED_PYTHON=/path/to/python when `python` is not the one with Django installed.
set -euo pipefail

cd "$(dirname "$0")/.."
. scripts/sched_python.sh
sched_resolve_python

echo "== install =="
"$SCHED_PY" -m pip install -q -r requirements-dev.txt

echo "== migrate + seed =="
"$SCHED_PY" manage.py migrate --noinput
"$SCHED_PY" manage.py seed_mock
"$SCHED_PY" manage.py seed_faculty_rooms

echo "== check =="
"$SCHED_PY" manage.py check

echo "== smoke (fast suites) =="
"$SCHED_PY" -m pytest solver/test_s11_gen.py scheduler/test_api_docs.py -q

echo "== done =="
echo "dev server: $SCHED_PY manage.py runserver 127.0.0.1:8001"
echo "prod server: gunicorn config.wsgi -b 0.0.0.0:8001 --worker-class gthread \\
  --threads 4 --timeout 120 --graceful-timeout 30 --max-requests 1000 \\
  --max-requests-jitter 100 --access-logfile - --error-logfile - --capture-output"
echo "           (workers from WEB_CONCURRENCY, default 3 — see README Ports)"
echo "backup: scripts/backup.sh   (deploy calls it for you)"
echo "then open: / (dashboard) /publish/ /export/ /reschedule/"

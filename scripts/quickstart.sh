#!/usr/bin/env bash
# A5 P94 — first-run quickstart: install -> migrate -> seed -> check -> smoke.
# Idempotent and safe to re-run (seed_mock leaves existing rows alone).
# Short GIFs declined (no screen recorder on the box); see docs/assets/*.png.
set -euo pipefail

cd "$(dirname "$0")/.."

echo "== install =="
python -m pip install -q -r requirements-dev.txt

echo "== migrate + seed =="
python manage.py migrate --noinput
python manage.py seed_mock
python manage.py seed_faculty_rooms

echo "== check =="
python manage.py check

echo "== smoke (fast suites) =="
python -m pytest solver/test_s11_gen.py scheduler/test_api_docs.py -q

echo "== done =="
echo "dev server: python manage.py runserver 127.0.0.1:8001"
echo "prod server: gunicorn config.wsgi -b 0.0.0.0:8001 --worker-class gthread \\
  --threads 4 --timeout 120 --graceful-timeout 30 --max-requests 1000 \\
  --max-requests-jitter 100 --access-logfile - --error-logfile - --capture-output"
echo "           (workers from WEB_CONCURRENCY, default 3 — see README Ports)"
echo "backup: scripts/backup.sh   (deploy calls it for you)"
echo "then open: / (dashboard) /publish/ /export/ /reschedule/"

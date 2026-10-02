#!/usr/bin/env bash
# A5 P94 — first-run quickstart: install -> migrate -> seed -> check -> smoke.
# Idempotent and safe to re-run (seed_mock leaves existing rows alone).
# Short GIFs declined (no screen recorder on the box); see docs/assets/*.png.
set -euo pipefail

cd "$(dirname "$0")/.."

echo "== install =="
python -m pip install -q -r requirements.txt

echo "== migrate + seed =="
python manage.py migrate --noinput
python manage.py seed_mock

echo "== check =="
python manage.py check

echo "== smoke (fast suites) =="
python -m pytest solver/test_s11_gen.py scheduler/test_api_docs.py -q

echo "== done =="
echo "start the server: python manage.py runserver 127.0.0.1:8001"
echo "then open: / (dashboard) /publish/ /export/ /reschedule/"

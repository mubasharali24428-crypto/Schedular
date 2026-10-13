"""R0.4 -- the production posture is the default; development opts in.

Before: DJANGO_DEBUG defaulted to ON, which switched the login gate off and accepted the
insecure scaffold secret key, so a deploy that forgot one variable served everything
unauthenticated. Now `config.settings` (what `gunicorn config.wsgi` loads) is production-safe
by default and `config.settings_dev` (manage.py, pytest) is the opt-in development posture.

Each case runs in a subprocess with a scrubbed environment: this test process itself runs with
DJANGO_DEBUG=1, which config.settings_dev sets.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROBE = (
    "import django, json; django.setup(); "
    "from django.conf import settings as s; "
    "print(json.dumps({'debug': s.DEBUG, 'gate': s.SCHED_REQUIRE_LOGIN, "
    "'storage': s.STORAGES['staticfiles']['BACKEND'].rsplit('.', 1)[-1]}))"
)
KEY = "k" * 40


def _boot(module, **env):
    clean = {"PATH": os.environ["PATH"], "DJANGO_SETTINGS_MODULE": module, **env}
    return subprocess.run([sys.executable, "-c", PROBE], cwd=ROOT, env=clean,
                          capture_output=True, text=True, timeout=120)


def test_production_settings_refuse_to_boot_without_a_secret_key():
    proc = _boot("config.settings")
    assert proc.returncode != 0
    assert "DJANGO_SECRET_KEY must be set" in proc.stderr


def test_production_settings_are_safe_by_default_once_a_key_is_set():
    proc = _boot("config.settings", DJANGO_SECRET_KEY=KEY)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == {
        "debug": False, "gate": True, "storage": "CompressedManifestStaticFilesStorage"}


def test_dev_settings_keep_the_zero_config_loop():
    proc = _boot("config.settings_dev")
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == {
        "debug": True, "gate": False, "storage": "StaticFilesStorage"}


def test_an_explicit_debug_off_beats_the_dev_default():
    assert _boot("config.settings_dev", DJANGO_DEBUG="0").returncode != 0  # no key -> refuses
    proc = _boot("config.settings_dev", DJANGO_DEBUG="0", DJANGO_SECRET_KEY=KEY)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["debug"] is False


def test_entry_points_load_the_intended_settings():
    assert 'setdefault("DJANGO_SETTINGS_MODULE", "config.settings")' in (ROOT / "config/wsgi.py").read_text()
    assert 'setdefault("DJANGO_SETTINGS_MODULE", "config.settings_dev")' in (ROOT / "manage.py").read_text()
    assert 'DJANGO_SETTINGS_MODULE = "config.settings_dev"' in (ROOT / "pyproject.toml").read_text()
    assert re.search(r"DJANGO_SETTINGS_MODULE=config\.settings\b(?!_)", (ROOT / "Dockerfile").read_text())


def test_env_example_ships_debug_off():
    lines = [ln.strip() for ln in (ROOT / ".env.example").read_text().splitlines()]
    assert "DJANGO_DEBUG=0" in lines
    assert "DJANGO_DEBUG=1" not in lines

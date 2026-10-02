"""A5 P85 — prod-posture pins (checklist item 12).

HSTS/TLS flags exist only when DEBUG=0 (module-level branch), so the honest
pin is `check --deploy` under prod env (P63 precedent) plus the always-on
flags. Settings import needs the repo django.setup() header.
"""

from __future__ import annotations

import os
import subprocess
import sys

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.conf import settings  # noqa: E402


def test_always_on_hardening_flags():
    assert settings.SESSION_COOKIE_HTTPONLY is True
    assert settings.CSRF_COOKIE_HTTPONLY is True
    assert settings.X_FRAME_OPTIONS == "DENY"
    assert settings.SECURE_CONTENT_TYPE_NOSNIFF is True
    assert settings.SESSION_COOKIE_AGE == 1209600


def test_deploy_check_clean_under_prod_env():
    env = dict(os.environ, DJANGO_DEBUG="0",
               DJANGO_SECRET_KEY="0123456789abcdef" * 4,  # test-only, >=32 chars
               DJANGO_ALLOWED_HOSTS="example.com")
    proc = subprocess.run(
        [sys.executable, "manage.py", "check", "--deploy"],
        capture_output=True, text=True, env=env, timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert "System check identified no issues" in proc.stdout + proc.stderr

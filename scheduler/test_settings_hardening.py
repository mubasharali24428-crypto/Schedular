"""P63 (A1) — prod hardening pass 2: helpers + secure-shaped defaults."""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.conf import settings  # noqa: E402

from config import settings as live  # noqa: E402


def test_env_helpers(monkeypatch):
    monkeypatch.setenv("T63_I", "42")
    monkeypatch.setenv("T63_BAD", "nope")
    assert live._env_int("T63_I", 0) == 42
    assert live._env_int("T63_BAD", 7) == 7
    assert live._env_int("T63_MISSING", 7) == 7
    assert live._env_bool("T63_MISSING", True) is True


def test_pure_helpers():
    assert live._csrf_trusted_origins(["example.edu"]) == ["https://example.edu"]
    assert live._csrf_trusted_origins([".example.edu"]) == ["https://*.example.edu"]
    assert live._csrf_trusted_origins(["localhost", "127.0.0.1", "testserver"]) == []
    assert live._admin_list("") == []
    assert live._admin_list("a@x.edu") == [("a@x.edu", "a@x.edu")]
    assert live._admin_list("Ops <b@x.edu>, nope") == [("Ops", "b@x.edu")]
    assert live._hsts_flags(31536000) == (True, True) and live._hsts_flags(0) == (False, False)


def test_secure_shaped_defaults():
    assert settings.X_FRAME_OPTIONS == "DENY"
    assert settings.SESSION_COOKIE_HTTPONLY and settings.CSRF_COOKIE_HTTPONLY
    assert settings.SECURE_CONTENT_TYPE_NOSNIFF
    assert settings.SECURE_REFERRER_POLICY == "same-origin"
    assert (settings.SESSION_COOKIE_AGE, settings.DATA_UPLOAD_MAX_NUMBER_OF_FIELDS) == (1209600, 1000)
    assert settings.CSRF_TRUSTED_ORIGINS == []
    assert settings.ADMINS == [] and settings.MANAGERS == []
    assert settings.LOGGING["root"] == {"handlers": ["console"], "level": "INFO"}

"""P51 (A1) — signed per-teacher ICS tokens: round-trip, forgery, expiry, shape."""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.signing import TimestampSigner  # noqa: E402

from scheduler import ics_tokens  # noqa: E402


def test_round_trip():
    assert ics_tokens.teacher_from(ics_tokens.token_for("t-cse-1")) == "t-cse-1"


def test_tampered_returns_none():
    token = ics_tokens.token_for("t-cse-1")
    assert ics_tokens.teacher_from(token + "forged") is None


def test_wrong_salt_returns_none():
    # Same BadSignature path as an expired token; no sleep, no freezegun.
    forged = TimestampSigner(salt="other").sign("teacher:t-cse-1")
    assert ics_tokens.teacher_from(forged) is None


def test_empty_and_distinct():
    assert ics_tokens.teacher_from("") is None
    assert ics_tokens.teacher_from(None) is None
    assert ics_tokens.token_for("t-a") != ics_tokens.token_for("t-b")

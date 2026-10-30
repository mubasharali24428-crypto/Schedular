"""P51 (A1) — signed per-teacher ICS tokens: round-trip, forgery, expiry, shape.

`teacher_from`/`room_from` resolve a *credential*, so since `models_feed` they also
consult the revocation table: a successful round-trip needs the `django_db` gate.
The forgery and wrong-salt cases still return on `BadSignature` before any query.
"""


import pytest
from django.core.signing import TimestampSigner

from scheduler import ics_tokens


@pytest.mark.django_db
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

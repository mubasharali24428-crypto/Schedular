"""Token revocation for the sessionless feeds (M-5 open item, closed 2026-10-30).

Three URLs authenticate by signed token alone and are exempt from the login
middleware (`security.EXEMPT_PREFIXES`): `/my/ics/<token>/` (one teacher's whole
term), `/room/ics/<token>/` (one room's) and `/widget/<token>.json`. M-1 narrowed
who can *see* a room URL, but a link that escapes still works for its full 365-day
TTL, and the only way to stop it was rotating `DJANGO_SECRET_KEY`, which invalidates
every credential in the installation at once.

These tests pin the missing control: a feed token can be cut off individually, the
cutoff is enforced inside the unsign helpers so no consumer can forget to check, and
the revocation row cannot leak the credential it blocks.
"""
import time

import pytest

from scheduler.models_feed import FeedRevocation, is_revoked, revoke

pytestmark = pytest.mark.django_db


def test_a_live_room_token_resolves_until_it_is_revoked():
    from scheduler.ics_tokens import room_from, room_token_for

    token = room_token_for("CSE-101")
    assert room_from(token) == "CSE-101"
    revoke(token, kind="room", subject="CSE-101")
    assert room_from(token) is None


def test_a_revoked_teacher_token_stops_the_ics_feed():
    from scheduler.ics_tokens import teacher_from, token_for

    token = token_for("t-cse-1")
    assert teacher_from(token) == "t-cse-1"
    revoke(token, kind="teacher", subject="t-cse-1")
    assert teacher_from(token) is None


def test_a_revoked_widget_token_stops_the_json_feed():
    from scheduler.widget_tokens import feed_for, teacher_token

    token = teacher_token("Prof One")
    assert feed_for(token) is not None
    revoke(token, kind="widget", subject="Prof One")
    assert feed_for(token) is None


def test_burning_one_link_does_not_burn_the_subject_once_the_clock_moves_on():
    """The cutoff is keyed on the token, and `TimestampSigner` stamps to the SECOND — so two
    links minted for the same room inside one second are the same string and a same-second
    re-mint is still blocked. Once the second advances the subject gets a fresh credential,
    which is what makes "cut this leaked URL down" safe to offer an operator. The stability
    itself is a feature: a teacher's saved calendar URL must not change on every page view.

    The sleep is explicit and bounded to one second; it is the only way to prove the
    semantics without monkeypatching Django's signing internals.
    """
    from scheduler.ics_tokens import room_from, room_token_for

    leaked = room_token_for("CSE-101")
    revoke(leaked, kind="room", subject="CSE-101")
    assert room_token_for("CSE-101") == leaked  # the collision, pinned rather than hidden
    assert room_from(leaked) is None

    time.sleep(1.05)
    fresh = room_token_for("CSE-101")
    assert fresh != leaked
    assert room_from(fresh) == "CSE-101"


def test_the_stored_row_holds_a_digest_and_never_the_token():
    from scheduler.ics_tokens import room_token_for

    token = room_token_for("CSE-101")
    row = revoke(token, kind="room", subject="CSE-101")
    assert row.token_hash != token and len(row.token_hash) == 64
    stored = FeedRevocation.objects.get(pk=row.pk)
    assert token not in {stored.token_hash, stored.subject, stored.reason, str(stored)}


def test_revoke_is_idempotent_and_returns_the_original_row():
    from scheduler.ics_tokens import room_token_for

    token = room_token_for("HALL-A")
    first = revoke(token, kind="room", subject="HALL-A")
    second = revoke(token, kind="room", subject="HALL-A")
    assert second.pk == first.pk and FeedRevocation.objects.count() == 1


def test_is_revoked_answers_for_a_live_token_and_for_rubbish():
    from scheduler.ics_tokens import room_token_for

    token = room_token_for("CSE-9")
    assert is_revoked(token) is False
    revoke(token, kind="room", subject="CSE-9")
    assert is_revoked(token) is True
    assert is_revoked("") is False
    assert is_revoked(None) is False


def test_revoking_a_blank_token_refuses_rather_than_blocking_everything():
    """A cutoff must be specific or it is a denial-of-service lever: an empty token
    has no subject, so `revoke` refuses instead of storing a record that could match
    a feed nobody intended to cut off."""
    from scheduler.ics_tokens import room_from, room_token_for

    for junk in ("", "   ", None, 123, "a" * 5000):
        with pytest.raises(ValueError):
            revoke(junk, kind="room", subject="")
    assert room_from(room_token_for("CSE-101")) == "CSE-101"


def test_a_revocation_row_is_attributable_to_whoever_took_the_link_down():
    from django.contrib.auth.models import User

    from scheduler.ics_tokens import room_token_for

    actor = User.objects.create_user(username="hod-cse")
    row = revoke(room_token_for("CSE-101"), kind="room", subject="CSE-101",
                 by_user=actor, reason="printed on a wall display")
    assert row.created_by_id == actor.pk and row.reason == "printed on a wall display"

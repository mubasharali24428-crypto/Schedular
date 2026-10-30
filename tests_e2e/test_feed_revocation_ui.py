"""The operator half of feed revocation: a pasted link can be cut off in the app.

`scheduler/test_feed_revocation.py` proves the resolver refuses a revoked token.
These tests prove an operator can actually pull that lever without a shell, because
when a room link escapes onto a wall display the thing you have is the URL, not a
button — so `/settings/feeds/` takes a pasted token or URL, and `/rooms/` offers a
revoke control beside the link it displays.

Posture follows `/settings/tokens/` (M-1: these are credentials): superuser reads
the registry, superuser writes the cutoff. A department HOD who believes a room
link leaked says so and the admin cuts it — the refusal is audited like every other
authorisation decision.
"""
import pytest
from django.contrib.auth.models import User
from django.test import Client

from scheduler.ics_tokens import room_token_for
from scheduler.models import AuditLog, Room
from scheduler.models_assignments import Assignment
from scheduler.models_feed import FeedRevocation
from scheduler.models_version import AppUser, TimetableVersion

pytestmark = pytest.mark.django_db


@pytest.fixture
def published_room():
    """One room with one published block, so `/room/ics/<token>/` answers 200 before
    the cutoff and 404 after it. Nothing else is published, so the snapshot is small."""
    room = Room.objects.create(code="CSE-101", capacity=40, type="theory", home_dept="CSE")
    version = TimetableVersion.objects.create(semester="2026-FALL", department="CSE", state="draft")
    # D2: published rows never mutate — create the snapshot as a draft, then publish it.
    Assignment.objects.create(version=version, session_id="S1", day=0,
                              start="09:00", end="10:00", room_id=room.code)
    version.state = "published"
    version.save(update_fields=["state"])
    return room


def _user(username, *, superuser=False, role="teacher", department="CSE"):
    user = User.objects.create_superuser(username, password="Feed-Test-2026!") if superuser \
        else User.objects.create_user(username, password="Feed-Test-2026!")
    AppUser.objects.create(user=user, name=username, role=role, department=department)
    return user


# --- the registry surface -----------------------------------------------------------------------

def test_the_feed_registry_is_superuser_only(published_room):
    admin = Client()
    admin.force_login(_user("feeds-admin", superuser=True))
    assert admin.get("/settings/feeds/").status_code == 200

    teacher = Client()
    teacher.force_login(_user("feeds-teacher"))
    assert teacher.get("/settings/feeds/").status_code == 403

    assert Client().get("/settings/feeds/").status_code in (302, 403)


def test_a_pasted_room_token_is_cut_off_and_the_feed_then_404s(published_room):
    token = room_token_for(published_room.code)
    admin = Client()
    admin.force_login(_user("feeds-admin2", superuser=True))
    assert admin.get(f"/room/ics/{token}/").status_code == 200  # live before

    response = admin.post("/settings/feeds/", {"action": "revoke", "token": token})
    assert response.status_code == 302
    assert admin.get(f"/room/ics/{token}/").status_code == 404

    row = FeedRevocation.objects.get()
    assert row.kind == "room" and row.subject == published_room.code
    assert token not in row.token_hash


def test_the_whole_url_works_as_well_as_the_bare_token(published_room):
    """What leaks is a URL — `https://host/room/ics/<token>/` in a browser bar or a
    screenshot — so the form must accept the paste as it was copied."""
    token = room_token_for(published_room.code)
    admin = Client()
    admin.force_login(_user("feeds-admin3", superuser=True))
    response = admin.post("/settings/feeds/",
                          {"action": "revoke", "token": f"http://localhost/room/ics/{token}/"})
    assert response.status_code == 302
    assert FeedRevocation.objects.count() == 1
    assert admin.get(f"/room/ics/{token}/").status_code == 404


def test_an_unrecognisable_paste_revokes_nothing(published_room):
    """Silence would be the wrong answer: the operator must learn the token was not a
    feed credential at all, rather than believing something is now cut off."""
    admin = Client()
    admin.force_login(_user("feeds-admin4", superuser=True))
    admin.post("/settings/feeds/", {"action": "revoke", "token": "not-a-feed-token"})
    assert FeedRevocation.objects.count() == 0
    assert admin.get("/settings/feeds/").content.count(b"not a recognised") == 1


def test_a_revocation_is_audited_with_the_subject_not_the_credential(published_room):
    token = room_token_for(published_room.code)
    admin = Client()
    admin.force_login(_user("feeds-admin5", superuser=True))
    admin.post("/settings/feeds/", {"action": "revoke", "token": token})
    row = AuditLog.objects.filter(action="feed_revoked").get()
    assert row.entity == "FeedRevocation" and published_room.code in row.note
    assert token not in row.note and token not in str(row.__dict__)


def test_a_second_revoke_of_the_same_link_does_not_stack_rows(published_room):
    token = room_token_for(published_room.code)
    admin = Client()
    admin.force_login(_user("feeds-admin6", superuser=True))
    for _ in range(2):
        admin.post("/settings/feeds/", {"action": "revoke", "token": token})
    assert FeedRevocation.objects.count() == 1


def test_a_non_writer_cannot_revoke_from_the_rooms_page(published_room):
    teacher = Client()
    teacher.force_login(_user("feeds-teacher2"))
    response = teacher.post(f"/rooms/{published_room.pk}/ics-revoke/",
                            {"token": room_token_for(published_room.code)})
    assert response.status_code == 403
    assert FeedRevocation.objects.count() == 0


def test_a_writer_revokes_the_exact_link_the_rooms_page_handed_out(published_room):
    """M-1 made the room feed URL writer-only because it is a 365-day bearer
    credential; this closes the other half — the same role that was shown the link can
    take it down, and only that link (the room's next mint still works)."""
    admin = Client()
    admin.force_login(_user("feeds-admin7", superuser=True))
    partial = admin.get("/rooms/partial/")
    assert published_room.code in partial.content.decode()
    token = room_token_for(published_room.code)

    response = admin.post(f"/rooms/{published_room.pk}/ics-revoke/", {"token": token})
    assert response.status_code in (200, 302)
    assert admin.get(f"/room/ics/{token}/").status_code == 404
    assert FeedRevocation.objects.count() == 1


def test_revoking_a_rooms_link_leaves_the_other_rooms_alone(published_room):
    Room.objects.create(code="CSE-102", capacity=40, type="theory", home_dept="CSE")
    admin = Client()
    admin.force_login(_user("feeds-admin8", superuser=True))
    leaked, other = room_token_for("CSE-101"), room_token_for("CSE-102")
    admin.post(f"/rooms/{published_room.pk}/ics-revoke/", {"token": leaked})
    assert admin.get(f"/room/ics/{other}/").status_code == 200


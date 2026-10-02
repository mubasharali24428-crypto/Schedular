"""P44 (A3) — teacher "my timetable": own published blocks only + per-teacher ICS."""
import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth.models import User  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

from scheduler.models import Room, Session  # noqa: E402
from scheduler.models_assignments import Assignment  # noqa: E402
from scheduler.models_version import AppUser, TimetableVersion  # noqa: E402
from scheduler.reschedule_api import apply  # noqa: E402


@pytest.fixture(scope="module")
def setup():
    call_command("migrate", verbosity=0)
    Room.objects.create(code="MT-R1", capacity=40, type="theory", home_dept="MT")
    Session.objects.create(code="MT-S1", course="MT-Algebra", duration_min=60, section_ids=["MT-A"], combined_strength=20, teacher="t-cse-1")
    Session.objects.create(code="MT-S2", course="MT-Calculus", duration_min=60, section_ids=["MT-A"], combined_strength=20, teacher="t-cse-2")
    version = TimetableVersion.objects.create(semester="MT-TERM", department="MT", state="published")
    Assignment.objects.create(version=version, session_id="MT-S1", day=0, start="11:00", end="12:00", room_id="MT-R1")
    Assignment.objects.create(version=version, session_id="MT-S2", day=1, start="11:00", end="12:00", room_id="MT-R1")
    linked = User.objects.create_user("MT-auth1")  # P42 branch 1: linked AppUser.name
    AppUser.objects.create(user=linked, name="t-cse-1", department="MT")
    User.objects.create_user("t-cse-2")  # P42 branch 2: auth username (lazy profile)
    c1, c2 = Client(), Client()
    c1.force_login(linked)
    c2.force_login(User.objects.get(username="t-cse-2"))
    yield c1, c2
    TimetableVersion.objects.filter(semester__startswith="MT-").delete()
    Session.objects.filter(code__startswith="MT-").delete()
    Room.objects.filter(code__startswith="MT-").delete()
    AppUser.objects.filter(user__username__in=("MT-auth1", "t-cse-2")).delete()
    User.objects.filter(username__in=("MT-auth1", "t-cse-2")).delete()


def _my(client, semester="MT-TERM"):
    response = client.get(reverse("ui:my_timetable") + f"?semester={semester}")
    assert response.status_code == 200
    return response.content.decode()


def test_teacher_sees_only_own_blocks(setup):
    body1, body2 = _my(setup[0]), _my(setup[1])
    assert "MT-Algebra" in body1 and "MT-Calculus" not in body1
    assert "Mon" in body1 and "11:00" in body1 and "MT-R1" in body1
    assert "MT-Calculus" in body2 and "MT-Algebra" not in body2


def test_repair_draft_never_shown(setup):
    draft, _ = apply([{"kind": "instructor_absent", "teacher": "t-cse-2", "day": 1, "allow_day_move": False}])
    try:
        assert draft.state == "draft" and draft.assignments.count() == 1  # repair dropped MT-S2
        assert "MT-Calculus" in _my(setup[1])  # view still serves the published block
    finally:
        TimetableVersion.objects.filter(pk=draft.pk).delete()


def test_no_published_card_for_fresh_term(setup):
    body = Client().get(reverse("ui:my_timetable") + "?semester=MT-NOTHING").content.decode()
    assert "no published timetable yet" in body


def test_ics_link_filters_to_teacher(setup):
    body = _my(setup[0])
    assert "export/ics" in body and "teacher=t-cse-1" in body
    ics = setup[0].get(reverse("ui:export_ics") + "?teacher=t-cse-1")
    assert ics.status_code == 200 and "text/calendar" in ics["Content-Type"]
    text = ics.content.decode()
    assert "MT-S1" in text and "MT-S2" not in text

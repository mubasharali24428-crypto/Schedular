"""P50 (A3) — section timelines: published blocks per section only."""
import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

from scheduler.models import Room, Session  # noqa: E402
from scheduler.models_assignments import Assignment  # noqa: E402
from scheduler.models_section import Section  # noqa: E402
from scheduler.models_version import TimetableVersion  # noqa: E402


@pytest.fixture(scope="module")
def setup():
    call_command("migrate", verbosity=0)
    Section.objects.create(code="SV-A", semester="SV-TERM", department="SV")
    Section.objects.create(code="SV-B", semester="SV-TERM", department="SV")
    Room.objects.create(code="SV-R1", capacity=40, type="theory", home_dept="SV")
    Session.objects.create(code="SV-S1", course="SV-Algebra", duration_min=60, section_ids=["SV-A"], combined_strength=20)
    Session.objects.create(code="SV-S2", course="SV-Calculus", duration_min=60, section_ids=["SV-B"], combined_strength=20)
    Session.objects.create(code="SV-S3", course="SV-DraftOnly", duration_min=60, section_ids=["SV-A"], combined_strength=20)
    pub = TimetableVersion.objects.create(semester="SV-TERM", department="SV", state="published")
    Assignment.objects.create(version=pub, session_id="SV-S1", day=0, start="09:00", end="10:00", room_id="SV-R1")
    Assignment.objects.create(version=pub, session_id="SV-S2", day=1, start="09:00", end="10:00", room_id="SV-R1")
    draft = TimetableVersion.objects.create(semester="SV-TERM", department="SV", state="draft")
    Assignment.objects.create(version=draft, session_id="SV-S3", day=3, start="09:00", end="10:00", room_id="SV-R1")
    yield Client()
    TimetableVersion.objects.filter(semester="SV-TERM").delete()
    Session.objects.filter(code__startswith="SV-").delete()
    Room.objects.filter(code__startswith="SV-").delete()
    Section.objects.filter(code__startswith="SV-").delete()


def _timeline(client, code, query=""):
    response = client.get(reverse("ui:section_timeline", args=[code]) + query)
    return response.status_code, response.content.decode()


def test_list_renders_sections_with_published_counts(setup):
    body = setup.get(reverse("ui:sections")).content.decode()
    assert "SV-A" in body and "SV-B" in body and "SV" in body


def test_timeline_excludes_other_section(setup):
    _, body_a = _timeline(setup, "SV-A", "?semester=SV-TERM")
    _, body_b = _timeline(setup, "SV-B", "?semester=SV-TERM")
    assert "SV-Algebra" in body_a and "SV-Calculus" not in body_a and "Mon" in body_a
    assert "SV-Calculus" in body_b and "SV-Algebra" not in body_b


def test_draft_only_never_appears(setup):
    _, body = _timeline(setup, "SV-A", "?semester=SV-TERM")
    assert "SV-DraftOnly" not in body


def test_unknown_code_404(setup):
    status, _ = _timeline(setup, "SV-NOPE")
    assert status == 404


def test_no_published_semester_card(setup):
    status, body = _timeline(setup, "SV-A", "?semester=SV-NOTHING")
    assert status == 200 and "no classes published" in body

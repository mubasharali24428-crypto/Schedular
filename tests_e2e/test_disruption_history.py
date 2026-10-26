"""P36 A3 — /ui/disruptions/ page smoke tests (UI e2e, A3 lane exception)."""

from __future__ import annotations

import pytest

from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from scheduler.models_assignments import DisruptionEvent
from scheduler.models_version import TimetableVersion

pytestmark = pytest.mark.django_db


@pytest.fixture()
def client():
    """seed_mock writes DATA, then an admin signs in: the page is
    department-scoped (H-3), so an anonymous caller has no department to read
    and is refused. The `db` fixture rolls everything back."""
    from django.contrib.auth.models import User

    call_command("seed_mock", verbosity=0)
    User.objects.filter(username="hist-admin").delete()
    user = User.objects.create_superuser("hist-admin", password="Hist-Admin-2026!")
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def published_version():
    """Ensure a published version exists (seed_mock creates one)."""
    return TimetableVersion.objects.filter(state="published").first()


def _make_event(version, event_type, scope, affected_sessions, substitute_map, created_by):
    return DisruptionEvent.objects.create(
        version=version,
        event_type=event_type,
        scope=scope,
        affected_sessions=affected_sessions,
        substitute_map=substitute_map,
        created_by=created_by,
    )


def test_page_loads_with_published_version(client, published_version):
    response = client.get(reverse("ui:disruptions_page"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "Disruption History" in body
    assert published_version.semester in body
    assert published_version.department in body


def test_page_shows_events_when_they_exist(client, published_version):
    _make_event(
        published_version,
        "room_closed",
        {"room_ids": ["R101"]},
        ["S1", "S2"],
        {"S1": "R102", "S2": "R103"},
        "admin",
    )
    response = client.get(reverse("ui:disruptions_page"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "Room Closed" in body
    assert "R101" in body
    assert "S1" in body
    assert "S2" in body
    assert "admin" in body


def test_expand_reveals_full_json(client, published_version):
    _make_event(
        published_version,
        "teacher_absent",
        {"teacher_ids": ["t-rao"]},
        ["S3"],
        {"S3": "t-sub"},
        "admin",
    )
    response = client.get(reverse("ui:disruptions_page"))
    assert response.status_code == 200
    body = response.content.decode()
    # The detail row is hidden initially but the JSON data is in the template
    assert "teacher_ids" in body
    assert "t-rao" in body
    assert "t-sub" in body
    assert "S3" in body


def test_page_handles_no_versions_gracefully(client):
    # Delete all versions to test empty state
    TimetableVersion.objects.filter(state="published").update(state="draft")
    TimetableVersion.objects.all().delete()
    DisruptionEvent.objects.all().delete()

    response = client.get(reverse("ui:disruptions_page"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "No timetable versions exist yet" in body
    assert "Go to Publish" in body


def test_falls_back_to_latest_draft_when_no_published(client):
    # Unpublish first: the D2 model guard refuses deleting published snapshots.
    TimetableVersion.objects.filter(state="published").update(state="draft")
    TimetableVersion.objects.filter(state="published").delete()
    # Create a draft version for this test
    draft = TimetableVersion.objects.create(semester="FALL2026", department="TEST", state="draft")

    _make_event(
        draft,
        "room_closed_bulk",
        {"room_ids": ["R201", "R202"]},
        ["S4", "S5"],
        {},
        "admin",
    )
    response = client.get(reverse("ui:disruptions_page"))
    assert response.status_code == 200
    body = response.content.decode()
    assert draft.semester in body
    assert draft.department in body
    assert "Room Closed Bulk" in body
    assert "R201" in body

"""P36 A3 — /ui/disruptions/ page smoke tests (UI e2e, A3 lane exception)."""

from __future__ import annotations

import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

from scheduler.models_assignments import Assignment, DisruptionEvent  # noqa: E402
from scheduler.models_version import TimetableVersion  # noqa: E402


def _snapshot_tables():
    """Full row dicts (explicit pks) for the three version-scoped tables."""
    return {
        TimetableVersion: list(TimetableVersion.objects.values()),
        DisruptionEvent: list(DisruptionEvent.objects.values()),
        Assignment: list(Assignment.objects.values()),
    }


def _restore_tables(snapshot):
    TimetableVersion.objects.all().delete()  # cascades events + assignments
    for version in snapshot[TimetableVersion]:
        TimetableVersion.objects.create(**version)
    for event in snapshot[DisruptionEvent]:
        DisruptionEvent.objects.create(**event)
    for row in snapshot[Assignment]:
        Assignment.objects.create(**row)


@pytest.fixture()
def destructive_guard():
    """These empty-state tests delete rows to arrange their world; restore after."""
    snapshot = _snapshot_tables()
    yield
    _restore_tables(snapshot)


@pytest.fixture(scope="module")
def client():
    call_command("migrate", verbosity=0)
    call_command("seed_mock")
    return Client()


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


def test_page_handles_no_versions_gracefully(client, destructive_guard):
    # Delete all versions to test empty state
    TimetableVersion.objects.all().delete()
    DisruptionEvent.objects.all().delete()

    response = client.get(reverse("ui:disruptions_page"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "No timetable versions exist yet" in body
    assert "Go to Publish" in body


def test_falls_back_to_latest_draft_when_no_published(client, destructive_guard):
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
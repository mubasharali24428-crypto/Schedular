"""A3 S11-R4 — /reschedule/ route + action smoke (A0/A3 written; A5 adopts in R5)."""

from __future__ import annotations

import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth.models import User  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

from scheduler.models_assignments import DisruptionEvent  # noqa: E402
from scheduler.models_version import TimetableVersion  # noqa: E402
from scheduler.reschedule_api import published_version  # noqa: E402


@pytest.fixture(scope="module")
def client():
    call_command("migrate", verbosity=0)
    call_command("seed_mock")
    drafts_before = set(TimetableVersion.objects.filter(state="draft").values_list("id", flat=True))
    yield Client()
    TimetableVersion.objects.filter(state="draft").exclude(id__in=drafts_before).delete()


def _snapshot_room_day():
    row = published_version().assignments.order_by("day", "start").first()
    return row.room_id, row.day


@pytest.fixture()
def admin_user(client):
    """P43 A0 unblock: write controls render for writers only — log in as admin."""
    User.objects.filter(username="rsv-admin").delete()
    user = User.objects.create_superuser("rsv-admin", password="Rsv-Admin-2026!")
    client.force_login(user)
    yield user
    client.logout()
    user.delete()


def test_page_renders_with_published_snapshot(client, admin_user):
    response = client.get(reverse("ui:reschedule_page"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "Disruption Repair" in body
    assert "Preview changes" in body
    assert "reschedule-result" in body


def test_preview_post_returns_kpi_partial(client):
    room, day = _snapshot_room_day()
    response = client.post(
        reverse("ui:reschedule_preview"), {"kind": "room_unavailable", "room": room, "day": day}
    )
    assert response.status_code == 200
    body = response.content.decode()
    assert "reschedule-kpi" in body
    assert "blocks changed" in body


def test_preview_shows_before_after_grids(client):
    room, day = _snapshot_room_day()
    body = client.post(
        reverse("ui:reschedule_preview"), {"kind": "room_unavailable", "room": room, "day": day}
    ).content.decode()
    assert "Before" in body and "After" in body
    assert body.count("wg-block") >= 2
    assert "wg-changed" in body


def test_preview_with_unknown_room_shows_error_not_500(client):
    response = client.post(
        reverse("ui:reschedule_preview"), {"kind": "room_unavailable", "room": "GHOST", "day": 0}
    )
    assert response.status_code == 200
    assert "unknown room" in response.content.decode()


def test_unknown_kind_is_a_clean_error(client):
    response = client.post(reverse("ui:reschedule_preview"), {"kind": "earthquake", "day": 0})
    assert response.status_code == 200
    assert "unknown disruption kind" in response.content.decode()


def test_apply_post_creates_draft_and_redirects_to_publish(client):
    room, day = _snapshot_room_day()
    drafts_before = set(TimetableVersion.objects.filter(state="draft").values_list("id", flat=True))
    response = client.post(
        reverse("ui:reschedule_apply"), {"kind": "room_unavailable", "room": room, "day": day}
    )
    assert response.status_code == 302
    assert response["Location"].endswith(reverse("ui:publish_page"))
    created = set(TimetableVersion.objects.filter(state="draft").values_list("id", flat=True)) - drafts_before
    assert len(created) == 1


def test_get_on_apply_is_405(client):
    assert client.get(reverse("ui:reschedule_apply")).status_code == 405


def test_week_closure_preview_apply_escalates_and_records_days(client):
    lab = published_version().assignments.filter(room_id="L201").order_by("day", "start").first()
    assert lab is not None, "seeded snapshot must hold a lab block"
    form = {"kind": "room_unavailable", "room": "L201", "whole_week": "on"}
    preview = client.post(reverse("ui:reschedule_preview"), form)
    assert preview.status_code == 200
    assert "escalated" in preview.content.decode()
    drafts_before = set(TimetableVersion.objects.filter(state="draft").values_list("id", flat=True))
    response = client.post(reverse("ui:reschedule_apply"), form)
    assert response.status_code == 302
    created = set(TimetableVersion.objects.filter(state="draft").values_list("id", flat=True)) - drafts_before
    assert len(created) == 1
    event = DisruptionEvent.objects.filter(version_id=created.pop()).get()
    assert event.scope == {"room_ids": ["L201"], "days": [0, 1, 2, 3, 4]}
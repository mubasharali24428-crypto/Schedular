"""A3 S11-R4 — /reschedule/ route + action smoke (A0/A3 written; A5 adopts in R5)."""

from __future__ import annotations

import pytest

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from scheduler.models_assignments import DisruptionEvent
from scheduler.models_version import TimetableVersion
from scheduler.reschedule_api import published_version


pytestmark = pytest.mark.django_db


@pytest.fixture()
def client():
    """seed_mock writes DATA; the `db` fixture rolls it back, so the drafts the
    apply tests create need no teardown."""
    call_command("seed_mock", verbosity=0)
    return Client()


def _snapshot_room_day():
    row = published_version().assignments.order_by("day", "start").first()
    return row.room_id, row.day


@pytest.fixture()
def admin_user(client):
    """P43 A0 unblock: write controls render for writers only — log in as admin."""
    User.objects.filter(username="rsv-admin").delete()
    user = User.objects.create_superuser("rsv-admin", password="Rsv-Admin-2026!")
    client.force_login(user)
    return user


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


_EXTRA = {"kind": "extra_class", "x_code": "XTRA-1", "x_course": "Makeup", "x_duration": "60",
          "x_strength": "20", "x_sections": "", "x_room_type": "theory"}


def test_extra_class_preview_carries_form_to_apply_and_creates_session(client, admin_user):
    from scheduler.models import Session
    response = client.post(reverse("ui:reschedule_preview"), _EXTRA)
    body = response.content.decode()
    assert response.status_code == 200 and 'name="x_code" value="XTRA-1"' in body
    assert not Session.objects.filter(code="XTRA-1").exists(), "preview must not write"

    assert client.post(reverse("ui:reschedule_apply"), _EXTRA).status_code == 302
    assert Session.objects.filter(code="XTRA-1", duration_min=60).exists()
    drafts = TimetableVersion.objects.filter(state="draft")
    assert any(d.assignments.filter(session_id="XTRA-1").exists() for d in drafts)


@pytest.mark.parametrize("patch,needle", [
    ({"x_code": ""}, "session code"),
    ({"x_duration": "abc"}, "whole numbers"),
    ({"x_duration": "30"}, ""),  # solver gate rejects out-of-range, still a clean 200
])
def test_extra_class_bad_input_is_a_clean_error(client, patch, needle):
    response = client.post(reverse("ui:reschedule_preview"), {**_EXTRA, **patch})
    assert response.status_code == 200 and needle in response.content.decode()


def test_extra_class_existing_code_is_refused(client):
    from scheduler.models import Session
    code = Session.objects.first().code
    response = client.post(reverse("ui:reschedule_preview"), {**_EXTRA, "x_code": code})
    assert response.status_code == 200 and "already exists" in response.content.decode()

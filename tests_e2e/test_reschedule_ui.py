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


def test_preview_post_returns_kpi_partial(client, admin_user):
    room, day = _snapshot_room_day()
    response = client.post(
        reverse("ui:reschedule_preview"), {"kind": "room_unavailable", "room": room, "day": day}
    )
    assert response.status_code == 200
    body = response.content.decode()
    assert "reschedule-kpi" in body
    assert "blocks changed" in body


def test_preview_shows_before_after_grids(client, admin_user):
    room, day = _snapshot_room_day()
    body = client.post(
        reverse("ui:reschedule_preview"), {"kind": "room_unavailable", "room": room, "day": day}
    ).content.decode()
    assert "Before" in body and "After" in body
    assert body.count("wg-block") >= 2
    assert "wg-changed" in body


def test_preview_with_unknown_room_shows_error_not_500(client, admin_user):
    response = client.post(
        reverse("ui:reschedule_preview"), {"kind": "room_unavailable", "room": "GHOST", "day": 0}
    )
    assert response.status_code == 200
    assert "unknown room" in response.content.decode()


def test_unknown_kind_is_a_clean_error(client, admin_user):
    response = client.post(reverse("ui:reschedule_preview"), {"kind": "earthquake", "day": 0})
    assert response.status_code == 200
    assert "unknown disruption kind" in response.content.decode()


def test_apply_post_creates_draft_and_redirects_to_publish(client, admin_user):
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


def test_week_closure_preview_apply_escalates_and_records_days(client, admin_user):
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


# --- H-3: the repair flow must follow the caller's department ---------------

def test_unresolvable_department_cannot_preview_or_apply(client):
    """An account with no department has no "its own" snapshot to repair.

    Preview used to run against whichever faculty published last, and apply
    minted a draft from it; both now refuse before a plan exists.
    """
    User.objects.filter(username="rsv-no-dept").delete()
    user = User.objects.create_user("rsv-no-dept", password="Rsv-NoDept-2026!")
    client.force_login(user)
    room, day = _snapshot_room_day()
    form = {"kind": "room_unavailable", "room": room, "day": day}
    drafts_before = set(TimetableVersion.objects.filter(state="draft").values_list("id", flat=True))
    assert client.post(reverse("ui:reschedule_preview"), form).status_code == 403
    assert client.post(reverse("ui:reschedule_apply"), form).status_code == 403
    assert set(TimetableVersion.objects.filter(state="draft").values_list("id", flat=True)) == drafts_before


def test_repair_header_names_the_callers_department(client):
    """Another faculty publishing later must not retitle this HOD's repair form."""
    from django.contrib.auth.models import Group

    from scheduler.models_version import AppUser

    other = TimetableVersion.objects.create(semester="ZZ-MECH-TERM", department="MECH",
                                            state="published")
    try:
        group, _ = Group.objects.get_or_create(name="hod")
        User.objects.filter(username="rsv-cse-hod").delete()
        user = User.objects.create_user("rsv-cse-hod", password="Rsv-Cse-2026!")
        user.groups.add(group)
        AppUser.objects.create(user=user, name="rsv-cse-hod", role="hod", department="CSE")
        client.force_login(user)
        body = client.get(reverse("ui:reschedule_page")).content.decode()
        assert "CSE" in body
        assert "ZZ-MECH-TERM" not in body
    finally:
        other.state = "archived"  # D2: a published snapshot is never deleted
        other.save(update_fields=["state"])
        other.delete()

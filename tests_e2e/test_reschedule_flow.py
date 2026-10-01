"""A5 S11-R5 — full repair flow: published -> room_unavailable -> draft -> supersede publish.

Adopts the R3/R4 suites instead of duplicating them: `test_reschedule_api.py` owns
preview no-write, determinism/order-independence and ContractError cases;
`test_reschedule_ui.py` owns page render, preview KPI partial and error cards.
This file proves only the missing end-to-end links: the published snapshot stays
byte-identical through repair AND through the superseding publish, the change count
matches the preview expectation, and the apply route stays POST-only + login-gated.
"""

from __future__ import annotations

import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth.models import User  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client, override_settings  # noqa: E402
from django.urls import reverse  # noqa: E402

from scheduler.models_version import TimetableVersion  # noqa: E402
from scheduler.reschedule_api import apply, preview, published_version  # noqa: E402


@pytest.fixture(scope="module")
def client():
    call_command("migrate", verbosity=0)
    call_command("seed_mock")
    yield Client()


def _snapshot(version):
    return sorted(
        (row.session_id, row.day, row.start, row.end, row.room_id, row.part_index)
        for row in version.assignments.all()
    )


def _event():
    room, day = sorted({(row.room_id, row.day) for row in published_version().assignments.all()})[0]
    return {"kind": "room_unavailable", "room": room, "day": day}


def test_repair_then_supersede_publish_keeps_everything_byte_identical(client):
    original = published_version()
    published_before = _snapshot(original)
    assert published_before, "the seeded published version must carry a snapshot"

    plan = preview([_event()])
    assert plan["stats"]["total"] == len(published_before)
    assert plan["stats"]["changed"] == len(plan["changes"]) >= 1

    draft, stats = apply([_event()])
    try:
        assert stats == plan["stats"], "apply must replay the previewed plan exactly"
        assert _snapshot(original) == published_before, "published rows are immutable (D2)"
        unplaced = sum(1 for change in plan["changes"] if change["action"] == "unplaced")
        assert draft.assignments.count() == len(published_before) - unplaced
        draft_before = _snapshot(draft)

        assert client.post(reverse("ui:publish", args=[draft.pk])).status_code == 204
        original.refresh_from_db()
        draft.refresh_from_db()
        assert (original.state, draft.state) == ("archived", "published")
        assert _snapshot(draft) == draft_before, "publish must keep the repaired snapshot (D2)"
    finally:
        TimetableVersion.objects.filter(id=draft.id).delete()
        TimetableVersion.objects.filter(id=original.id).update(state="published")


def test_get_on_apply_is_405(client):
    assert client.get(reverse("ui:reschedule_apply")).status_code == 405


@override_settings(SCHED_REQUIRE_LOGIN=True)
def test_login_gate_redirects_anonymous_repair_calls(client):
    assert client.get(reverse("ui:reschedule_page")).status_code == 302
    response = client.post(reverse("ui:reschedule_apply"), _event())
    assert response.status_code == 302
    assert reverse("login") in response["Location"]


@override_settings(SCHED_REQUIRE_LOGIN=True)
def test_teacher_role_cannot_apply_a_repair(client):
    User.objects.filter(username="r5-teacher").delete()
    teacher = User.objects.create_user("r5-teacher", password="Repair-Teacher-2026!")
    client.force_login(teacher)
    try:
        assert client.post(reverse("ui:reschedule_apply"), _event()).status_code == 403
    finally:
        client.logout()
        teacher.delete()

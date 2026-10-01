"""P23 — per-department grids: dept resolution without new columns + solver seam."""
from __future__ import annotations

import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import IntegrityError, transaction  # noqa: E402

from scheduler.assignments_api import solver_request_from_db  # noqa: E402
from scheduler.models import Room, Session  # noqa: E402
from scheduler.models_dept import rooms_for, sessions_for  # noqa: E402
from scheduler.models_version import TimetableVersion  # noqa: E402

SEM = "2026-ODD"


@pytest.fixture(scope="module")
def seeded():
    call_command("migrate", verbosity=0)
    call_command("seed_mock")
    yield


def test_sessions_resolve_via_section_department(seeded):
    cse = {s.code for s in sessions_for("CSE")}
    mech = {s.code for s in sessions_for("MECH")}
    assert {"S1", "S2"} <= cse and {"MECH-S1"} <= mech
    assert not (cse & mech), "no session may resolve into two departments"


def test_rooms_resolve_via_home_dept(seeded):
    assert {"R101", "L201"} <= {r.code for r in rooms_for("CSE")}
    assert {"MECH-R101"} <= {r.code for r in rooms_for("MECH")}


def test_unscoped_default_covers_whole_db(seeded):
    assert solver_request_from_db() == solver_request_from_db(None)
    payload = solver_request_from_db()
    assert {s["id"] for s in payload["sessions"]} == set(Session.objects.values_list("code", flat=True))
    assert {r["id"] for r in payload["rooms"]} == set(Room.objects.values_list("code", flat=True))


def test_versions_coexist_per_department_with_single_published(seeded):
    cse = TimetableVersion.objects.get(semester=SEM, department="CSE", state="published")
    mech = TimetableVersion.objects.get(semester=SEM, department="MECH", state="draft")
    assert cse.id != mech.id
    assert TimetableVersion.objects.filter(semester=SEM, state="published").count() == 1
    with transaction.atomic(), pytest.raises(IntegrityError):
        TimetableVersion.objects.create(semester=SEM, department="CSE", state="published")


def test_scoped_solver_request_carries_only_that_dept_sessions(seeded):
    all_rooms = {r["id"] for r in solver_request_from_db()["rooms"]}
    cse = solver_request_from_db("CSE")
    assert {s["id"] for s in cse["sessions"]} == {s.code for s in sessions_for("CSE")}
    assert "MECH-S1" not in {s["id"] for s in cse["sessions"]}
    assert {r["id"] for r in cse["rooms"]} == all_rooms, "rooms stay shared cross-faculty"
    mech = solver_request_from_db("MECH")
    assert {s["id"] for s in mech["sessions"]} == {s.code for s in sessions_for("MECH")}

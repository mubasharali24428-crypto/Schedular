"""Wave 0 fix #16 — Session.dept reaches the solver (home weighting live).

The audit's missing coverage: nothing proved the solver session
contract's optional "dept" key ever survives the DB -> solver-request
seam (assignments_api.solver_request_from_db), so solver.soft.home_cost
returned 0 on every production solve and the whole home-strength
machinery (TimetableVersion.weights, set_home_strength) was inert.
"""
from __future__ import annotations

import importlib
import pytest
from django.apps import apps as django_apps
from django.db import transaction
from django.db.migrations import RunPython

from scheduler.assignments_api import solver_request_from_db
from scheduler.models import Room, Session
from scheduler.models_section import Section
from solver.engine import solve_current
from solver.score import WEIGHTS, breakdown
from solver.soft import HOME_MISMATCH, home_cost
from solver.types import normalize_request

PREFIX = "W16-"
MIGRATION = "scheduler.migrations.0014_session_dept"


@pytest.fixture
def rows(db):
    Section.objects.create(code=PREFIX + "A", semester="2026-ODD", department="CSE")
    Section.objects.create(code=PREFIX + "M", semester="2026-ODD", department="MECH")
    home = Room.objects.create(code=PREFIX + "HOME", capacity=100, type="theory", home_dept="CSE")
    foreign = Room.objects.create(code=PREFIX + "FOREIGN", capacity=100, type="theory", home_dept="MECH")
    cse = Session.objects.create(
        code=PREFIX + "S1", course="W16-CS101", duration_min=90,
        section_ids=[PREFIX + "A"], combined_strength=30, dept="CSE")
    mixed = Session.objects.create(
        code=PREFIX + "S2", course="W16-CS102", duration_min=90,
        section_ids=[PREFIX + "A", PREFIX + "M"], combined_strength=30)
    yield {"cse": cse, "mixed": mixed, "home": home, "foreign": foreign}


def _payload_rows(payload, key):
    return {row[key]: row for row in payload["sessions"]}


def test_dept_reaches_solver_from_db_path(rows):
    payload = solver_request_from_db()
    mine = _payload_rows(payload, "id")[rows["cse"].code]
    assert mine["dept"] == "CSE"
    # The solver's own contract gate (solver/types.normalize_session)
    # keeps the key, so the pure solver sees what the DB carries.
    normalized = normalize_request(payload)
    assert _payload_rows(normalized, "id")[rows["cse"].code]["dept"] == "CSE"
    # Mixed-department sessions emit null (no guessed department).
    assert _payload_rows(payload, "id")[rows["mixed"].code]["dept"] is None


def test_home_mismatch_term_live_from_db_rows(rows):
    payload = solver_request_from_db()
    session = _payload_rows(payload, "id")[rows["cse"].code]
    home = {r["id"]: r for r in payload["rooms"]}[rows["home"].code]
    foreign = {r["id"]: r for r in payload["rooms"]}[rows["foreign"].code]
    # home_cost is the single application point both engines rank through.
    assert home_cost(session, home) == 0
    assert home_cost(session, foreign) == HOME_MISMATCH  # non-zero: machinery live
    # End-to-end: only the foreign room is offered, so the solver must
    # seat the session there and the score term fires.
    request = {"sessions": [session], "rooms": [foreign], "change_requests": []}
    result = solve_current(request)
    assert result["conflicts"] == []
    assert result["assignments"][0]["room_id"] == foreign["id"]
    components = breakdown(request, result)
    assert components["home_mismatch"] == 1
    assert components["penalty"] == WEIGHTS["home_mismatch"]


def test_migration_backfill_rules(db):
    migration = importlib.import_module(MIGRATION)
    Section.objects.create(code=PREFIX + "X", semester="2026-ODD", department="CSE")
    Section.objects.create(code=PREFIX + "Y", semester="2026-ODD", department="MECH")
    unanimous = Session.objects.create(
        code=PREFIX + "B1", course="W16-B1", duration_min=60,
        section_ids=[PREFIX + "X", PREFIX + "A"], combined_strength=10)
    mixed = Session.objects.create(
        code=PREFIX + "B2", course="W16-B2", duration_min=60,
        section_ids=[PREFIX + "X", PREFIX + "Y"], combined_strength=10)
    unknown = Session.objects.create(
        code=PREFIX + "B3", course="W16-B3", duration_min=60,
        section_ids=["NO-SUCH-SECTION"], combined_strength=10)
    assert unanimous.dept is None and mixed.dept is None and unknown.dept is None
    # Rollback keeps the shared dev DB untouched (the suite's known defect).
    with transaction.atomic():
        migration.backfill_session_dept(django_apps, None)
        unanimous.refresh_from_db()
        mixed.refresh_from_db()
        unknown.refresh_from_db()
        assert unanimous.dept == "CSE"  # known sections agree on one department
        assert mixed.dept is None  # mixed departments: never guessed
        assert unknown.dept is None  # no known section: no evidence
        transaction.set_rollback(True)


def test_migration_reverse_supplied_and_clears_dept(db):
    migration = importlib.import_module(MIGRATION)
    backfill = migration.Migration.operations[1]
    assert isinstance(backfill, RunPython) and backfill.reverse_code is not None
    mine = Session.objects.create(
        code=PREFIX + "R1", course="W16-R1", duration_min=60,
        section_ids=[], combined_strength=10, dept="CSE")
    with transaction.atomic():
        migration.clear_session_dept(django_apps, None)
        assert Session.objects.get(pk=mine.pk).dept is None
        transaction.set_rollback(True)
    assert Session.objects.get(pk=mine.pk).dept == "CSE"  # rollback restored it

"""P33 — D1 phase 2: nullable Assignment.substitute_teacher (P34 wires the writer)."""
from __future__ import annotations

import pytest
from django.core.management import call_command
from django.db import models

from scheduler.assignments_api import store_assignments
from scheduler.models_assignments import Assignment
from scheduler.models_version import TimetableVersion

SEM = "P33-TEST"


@pytest.fixture
def version(db):
    """Create a draft TimetableVersion for each test."""
    v = TimetableVersion.objects.create(semester=SEM, department="CSE", state="draft")
    yield v
    # Cleanup happens automatically via transaction rollback


def test_migration_applied_and_matches_model(db):
    call_command("makemigrations", "--check", "--dry-run", verbosity=0)
    field = Assignment._meta.get_field("substitute_teacher")
    assert isinstance(field, models.CharField)
    assert field.max_length == 128
    assert field.null and field.blank


def test_store_assignments_writes_none(version):
    store_assignments(version, [
        {"session_id": "S1", "day": 0, "start": "08:00", "end": "09:00", "room_id": "R1"},
        {"session_id": "S2", "day": 1, "start": "09:00", "end": "10:00", "room_id": "R2", "part_index": 0},
    ])
    rows = list(Assignment.objects.filter(version=version).order_by("session_id"))
    assert len(rows) == 2
    assert all(r.substitute_teacher is None for r in rows)


def test_row_with_substitute_roundtrips(version):
    Assignment.objects.create(
        version=version, session_id="S1", day=0, start="08:00", end="09:00",
        room_id="R1", substitute_teacher="T9",
    )
    assert Assignment.objects.get(version=version, session_id="S1").substitute_teacher == "T9"


def test_existing_rows_unaffected(db):
    seed_rows = Assignment.objects.exclude(version__semester=SEM)
    assert seed_rows.filter(substitute_teacher__isnull=False).count() == 0

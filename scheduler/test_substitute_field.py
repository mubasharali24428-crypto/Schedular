"""P33 — D1 phase 2: nullable Assignment.substitute_teacher (P34 wires the writer)."""
from __future__ import annotations

import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import models  # noqa: E402

from scheduler.assignments_api import store_assignments  # noqa: E402
from scheduler.models_assignments import Assignment  # noqa: E402
from scheduler.models_version import TimetableVersion  # noqa: E402

SEM = "P33-TEST"


@pytest.fixture(scope="module")
def seeded():
    call_command("migrate", verbosity=0)
    call_command("seed_mock")
    yield
    TimetableVersion.objects.filter(semester=SEM).delete()


def _mk():
    return TimetableVersion.objects.create(semester=SEM, department="CSE", state="draft")


def test_migration_applied_and_matches_model(seeded):
    call_command("makemigrations", "--check", "--dry-run", verbosity=0)  # SystemExit(1) on drift
    field = Assignment._meta.get_field("substitute_teacher")
    assert isinstance(field, models.CharField)
    assert field.max_length == 128
    assert field.null and field.blank


def test_store_assignments_writes_none(seeded):
    version = _mk()
    store_assignments(version, [
        {"session_id": "S1", "day": 0, "start": "08:00", "end": "09:00", "room_id": "R1"},
        {"session_id": "S2", "day": 1, "start": "09:00", "end": "10:00", "room_id": "R2", "part_index": 0},
    ])
    rows = list(Assignment.objects.filter(version=version).order_by("session_id"))
    assert len(rows) == 2
    assert all(r.substitute_teacher is None for r in rows)


def test_row_with_substitute_roundtrips(seeded):
    version = _mk()
    Assignment.objects.create(
        version=version, session_id="S1", day=0, start="08:00", end="09:00",
        room_id="R1", substitute_teacher="T9",
    )
    assert Assignment.objects.get(version=version, session_id="S1").substitute_teacher == "T9"


def test_existing_rows_unaffected(seeded):
    seed_rows = Assignment.objects.exclude(version__semester=SEM)
    assert seed_rows.filter(substitute_teacher__isnull=False).count() == 0

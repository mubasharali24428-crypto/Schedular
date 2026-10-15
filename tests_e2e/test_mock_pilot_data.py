"""The 3-department MOCK pilot dataset (CSE + ECE + MECH) loads, stays MOCK-labelled, and solves clean."""
import pytest
from django.core.management import call_command

from scheduler.assignments_api import solve_and_store
from scheduler.dept_seed import teacher_department_map
from scheduler.dept_seed_more import DATASETS
from scheduler.models import Room, Session
from scheduler.models_version import TimetableVersion
from scheduler.models_windows import RoomWindow

pytestmark = pytest.mark.django_db


def test_all_three_departments_load_idempotently_and_stay_mock():
    call_command("seed_department", dept="all")
    assert (Room.objects.count(), Session.objects.count()) == (18, 105)
    assert not RoomWindow.objects.exclude(applies_to__startswith="MOCK:").exists()  # never mistaken for official
    call_command("seed_department", dept="all")  # re-run: nothing duplicated
    assert (Room.objects.count(), Session.objects.count()) == (18, 105)


def test_each_department_solves_with_zero_conflicts_and_teachers_map_to_it():
    call_command("seed_department", dept="all")
    for name, ds in DATASETS.items():
        version = TimetableVersion.objects.create(semester="2026-ODD", department=name, state="draft")
        placed, conflicts = solve_and_store(version, name)
        assert (placed, conflicts) == (35, 0), name
        if name != "CSE":  # CSE's fixture keeps one idle teacher (t-joshi) that maps to ""
            mapping = teacher_department_map(None, ds["courses"], ds["sections"], ds["teachers"])
            assert set(mapping.values()) == {name}, name

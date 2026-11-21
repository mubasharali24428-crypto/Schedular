"""A6 — the plan_exams command against real registry rows.

Dry-run default (no ExamSitting rows), --confirm writing through the validated
service (capacity/clash gates hold), existing sittings reserved, and the
conflict path refusing --confirm.
"""
from __future__ import annotations

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from scheduler.models import Room, Session
from scheduler.models_section import Section
from scheduler.models_surface import ExamSitting

pytestmark = pytest.mark.django_db

PREFIX = "A6-"
DEPT = PREFIX + "DEPT"


@pytest.fixture
def world():
    Section.objects.get_or_create(code=PREFIX + "A", semester=PREFIX + "SEM",
                                  defaults={"department": DEPT})
    Section.objects.get_or_create(code=PREFIX + "B", semester=PREFIX + "SEM",
                                  defaults={"department": DEPT})
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT})
    Room.objects.get_or_create(code=PREFIX + "LAB", defaults={
        "capacity": 40, "type": "lab", "home_dept": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": PREFIX + "Algebra", "duration_min": 60, "combined_strength": 30,
        "section_ids": [PREFIX + "A"], "teacher": "Prof One", "dept": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S2", defaults={
        "course": PREFIX + "Physics", "duration_min": 60, "combined_strength": 30,
        "section_ids": [PREFIX + "B"], "teacher": "Prof Two", "dept": DEPT})


def test_dry_run_prints_the_plan_and_writes_nothing(world, capsys):
    call_command("plan_exams", department=DEPT)
    out = capsys.readouterr().out
    assert f"{PREFIX}S1: day" in out and "score" in out and "dry-run" in out
    assert ExamSitting.objects.count() == 0


def test_confirm_writes_through_the_validated_service(world):
    call_command("plan_exams", department=DEPT, confirm=True)
    sittings = ExamSitting.objects.exclude(code__startswith="EX-")
    assert sittings.count() == 2
    for sitting in sittings:
        assert sitting.status == "planned"
        assert sitting.invigilator  # the session's teacher


def test_existing_sittings_are_reserved(world, capsys):
    sitting = ExamSitting.objects.create(
        code=PREFIX + "EX0", title="manual", day=0, start="09:00", end="11:00",
        room=Room.objects.get(code=PREFIX + "HALL"), invigilator="Prof Zero",
        expected_strength=30, created_by="test")
    sitting.session = Session.objects.get(code=PREFIX + "S1")
    sitting.save()
    call_command("plan_exams", department=DEPT)
    out = capsys.readouterr().out
    # S1's exam must not land on the reserved 09:00-11:00 HALL slot.
    line = next(line for line in out.splitlines() if f"{PREFIX}S1: day" in line)
    assert "day 0 09:00" not in line


def test_no_sessions_refuses():
    with pytest.raises(CommandError):
        call_command("plan_exams", department="NOWHERE")


def test_confirm_refuses_when_the_plan_has_conflicts(world):
    lab = Room.objects.get(code=PREFIX + "LAB")
    for day in range(5):  # the LAB is reserved all week — S1 (lab-only) has nowhere
        ExamSitting.objects.create(
            code=f"{PREFIX}EXHOG{day}", title="hog", day=day, start="08:00",
            end="18:00", room=lab, expected_strength=1, created_by="test")
    Session.objects.filter(code=PREFIX + "S1").update(required_room_type="lab")
    with pytest.raises(CommandError):
        call_command("plan_exams", department=DEPT, confirm=True)
    # The dry-run still reports the plan for the placeable exam.
    assert ExamSitting.objects.filter(code=PREFIX + "S2").count() == 0

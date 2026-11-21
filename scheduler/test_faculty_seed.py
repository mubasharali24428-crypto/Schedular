"""Test faculty inventory seed: 7 rooms + 5 labs, idempotent and MOCK-labelled."""
from __future__ import annotations

import io

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from scheduler import faculty_seed
from scheduler.models import Room
from scheduler.models_windows import RoomWindow

pytestmark = pytest.mark.django_db


def _seed(**options):
    out = io.StringIO()
    call_command("seed_faculty_rooms", stdout=out, **options)
    return out.getvalue()


def test_seed_creates_seven_rooms_and_five_labs():
    _seed(dept="CSE", semester="2026-ODD")
    theory = Room.objects.filter(code__startswith="F1-R")
    labs = Room.objects.filter(code__startswith="F1-L")
    assert theory.count() == 7 and labs.count() == 5
    assert set(theory.values_list("type", flat=True)) == {"theory"}
    assert set(labs.values_list("type", flat=True)) == {"lab"}
    assert set(theory.values_list("home_dept", flat=True)) == {"CSE"}


def test_labs_are_limited_to_11_00_17_30_every_weekday():
    _seed()
    windows = RoomWindow.objects.filter(room__code__startswith="F1-L")
    assert windows.count() == 10  # 5 labs x the two seeded lab groups
    for window in windows:
        assert window.days == faculty_seed.DAYS
        assert (window.start, window.end) == ("11:00", "17:30")
        assert window.applies_to.startswith("MOCK:")
        assert window.source == "MOCK"
        assert window.is_official is False
        assert window.department == "CSE" and window.semester == "2026-ODD"


def test_theory_rooms_are_open_all_week_and_have_no_window_rows():
    _seed()
    for room in Room.objects.filter(code__startswith="F1-R"):
        assert not room.window_rows.exists()


def test_lab_windows_match_both_seeded_lab_groups():
    from solver.grid import to_minutes
    from solver.windows import allows, is_mock

    lab = next(room for room in faculty_seed.ROOMS if room["type"] == "lab")
    windows = faculty_seed.windows_for(lab)
    assert all(is_mock(window) for window in windows)
    for group in faculty_seed.LAB_GROUPS:
        assert allows(windows, 0, to_minutes("11:00"), to_minutes("13:00"), group)
        assert not allows(windows, 0, to_minutes("10:30"), to_minutes("12:00"), group)
        assert not allows(windows, 5, to_minutes("11:00"), to_minutes("13:00"), group)


def test_seed_is_idempotent():
    first = _seed()
    assert "12 rooms created" in first
    second = _seed()
    assert "0 rooms created" in second and "12 left alone" in second
    assert Room.objects.filter(code__startswith="F1-").count() == 12
    assert RoomWindow.objects.filter(room__code__startswith="F1-L").count() == 10


def test_update_refreshes_placeholder_metadata():
    _seed()
    room = Room.objects.get(code="F1-R01")
    room.name = "Renamed by hand"
    room.capacity = 999
    room.save(update_fields=["name", "capacity"])

    _seed()
    room.refresh_from_db()
    assert room.name == "Renamed by hand", "a plain re-seed must not overwrite edits"

    _seed(update=True)
    room.refresh_from_db()
    assert room.name == "First-floor room 1"
    assert room.capacity == 60


def test_existing_room_in_another_department_is_not_rehomed():
    Room.objects.create(code="F1-R01", capacity=60, type="theory", home_dept="ECE")
    output = _seed(dept="CSE")
    room = Room.objects.get(code="F1-R01")
    assert room.home_dept == "ECE"
    assert "skipped (different department)" in output
    assert not RoomWindow.objects.filter(room=room).exists()


def test_blank_department_is_refused():
    with pytest.raises(CommandError, match="non-empty department"):
        _seed(dept="  ")

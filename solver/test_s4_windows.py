"""A2 S4 verify — hard windows (runtime data, MOCK-labelled). Run: pytest solver/"""

from __future__ import annotations

from solver.fixtures import assignments_of, room, run, session, window
from solver.grid import to_minutes
from solver.windows import allows, group_of, is_mock

LAB_MOCK = window(days=(0, 1, 2, 3, 4), start="11:00", end="14:00", applies_to="MOCK:freshers")
SENIOR_MOCK = window(days=(0, 1, 2, 3, 4), start="14:30", end="17:30", applies_to="MOCK:seniors")


def test_placement_lands_inside_the_mock_lab_window():
    sessions = [session("lab1", duration_min=180, required_room_type="lab", windows_group="freshers")]
    result, _ = run(sessions, [room("L1", room_type="lab", windows=[LAB_MOCK])])
    placed = assignments_of(result)["lab1"]
    assert placed["start"] == "11:00" and placed["end"] == "14:00"


def test_group_mismatch_is_window_violation_with_mock_note():
    sessions = [session("lab1", duration_min=90, required_room_type="lab", windows_group="seniors")]
    result, _ = run(sessions, [room("L1", room_type="lab", windows=[LAB_MOCK])])
    assert result["assignments"] == []
    detail = result["conflicts"][0]["detail"]
    assert "window_violation" in detail and "MOCK" in detail


def test_senior_group_uses_the_senior_window():
    sessions = [session("lab1", duration_min=120, required_room_type="lab", windows_group="seniors")]
    result, _ = run(sessions, [room("L1", room_type="lab", windows=[LAB_MOCK, SENIOR_MOCK])])
    placed = assignments_of(result)["lab1"]
    assert to_minutes(placed["start"]) >= to_minutes("14:30")
    assert to_minutes(placed["end"]) <= to_minutes("17:30")


def test_room_without_windows_is_open_all_week():
    result, _ = run([session("s1", duration_min=90)], [room("open")])
    assert assignments_of(result)["s1"]["start"] == "08:00"


def test_block_longer_than_the_window_cannot_be_placed():
    narrow = window(start="11:00", end="12:00", applies_to="MOCK:freshers")
    sessions = [session("lab1", duration_min=90, required_room_type="lab", windows_group="freshers")]
    result, _ = run(sessions, [room("L1", room_type="lab", windows=[narrow])])
    assert result["assignments"] == []
    assert "window_violation" in result["conflicts"][0]["detail"]


def test_session_without_group_may_use_any_window():
    sessions = [session("lab1", duration_min=90, required_room_type="lab")]
    result, _ = run(sessions, [room("L1", room_type="lab", windows=[SENIOR_MOCK])])
    placed = assignments_of(result)["lab1"]
    assert to_minutes(placed["start"]) >= to_minutes("14:30")


def test_official_prefix_ignored_for_group_identity():
    assert group_of(window(applies_to="OFFICIAL:freshers")) == group_of(window(applies_to="MOCK:freshers")) == "freshers"
    assert is_mock(window(applies_to="MOCK:freshers")) and not is_mock(window(applies_to="OFFICIAL:freshers"))
    assert allows([window(applies_to="OFFICIAL:freshers")], 0, to_minutes("11:00"), to_minutes("12:00"), "freshers")


def test_prefixed_session_group_matches_prefixed_window():
    # import_sessions stores windows_group verbatim ("MOCK:x"/"OFFICIAL:x" enforced);
    # matching must strip provenance on the session side too or imported rows never place.
    prefixed = session("lab1", duration_min=120, required_room_type="lab", windows_group="OFFICIAL:freshers")
    result, _ = run([prefixed], [room("L1", room_type="lab", windows=[LAB_MOCK])])
    placed = assignments_of(result)["lab1"]
    assert to_minutes(placed["start"]) >= to_minutes("11:00")
    assert allows([SENIOR_MOCK], 0, to_minutes("14:30"), to_minutes("15:30"), "MOCK:seniors")
    assert allows([window(applies_to="OFFICIAL:freshers")], 0, to_minutes("11:00"), to_minutes("12:00"), "MOCK:freshers")

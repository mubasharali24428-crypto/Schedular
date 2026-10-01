"""A2 S6 verify — splits (2+1 across days): Admin decides, solver places. Run: pytest solver/"""

from __future__ import annotations

import pytest

from solver.fixtures import assignments_of, double_bookings, room, run, sections_of, session
from solver.grid import to_minutes
from solver.types import ContractError

SPLIT_2_1 = [{"duration_min": 120}, {"duration_min": 60}]


def durations(assignments):
    return [to_minutes(a["end"]) - to_minutes(a["start"]) for a in assignments]


def test_three_hour_session_splits_two_plus_one_across_days():
    sessions = [session("s1", duration_min=180, parts=SPLIT_2_1)]
    result, _ = run(sessions, [room("r1")])
    assert result["conflicts"] == []
    assert [a["part_index"] for a in result["assignments"]] == [0, 1]
    assert durations(result["assignments"]) == [120, 60]
    days = {a["day"] for a in result["assignments"]}
    assert len(days) == 2, "2+1 must land on two different days"
    assert double_bookings(result["assignments"], sessions, lambda s: [("room", "r1")]) == []


def test_admin_fixed_day_is_hard():
    parts = [{"duration_min": 120, "day": 2}, {"duration_min": 60}]
    result, _ = run([session("s1", duration_min=180, parts=parts)], [room("r1")])
    placed = {a["part_index"]: a for a in result["assignments"]}
    assert placed[0]["day"] == 2
    assert placed[1]["day"] != 2


def test_two_parts_on_one_fixed_day_is_rejected_without_leaking_space():
    parts = [{"duration_min": 90, "day": 0}, {"duration_min": 90, "day": 0}]
    sessions = [session("s1", duration_min=180, parts=parts), session("follower", section_ids=("B",))]
    result, _ = run(sessions, [room("r1")])
    placed = assignments_of(result)
    assert "s1" not in placed
    assert "parts_need_distinct_days" in result["conflicts"][0]["detail"]
    assert (placed["follower"]["day"], placed["follower"]["start"]) == (0, "08:00")


def test_parts_stay_inside_the_room_and_section_calendar():
    sessions = [session("s1", duration_min=180, parts=SPLIT_2_1), session("s2", section_ids=("A",))]
    result, _ = run(sessions, [room("r1")])
    assert result["conflicts"] == []
    assert double_bookings(result["assignments"], sessions, sections_of) == []
    assert double_bookings(result["assignments"], sessions, lambda s: [("room", "r1")]) == []


def test_bad_split_specs_are_contract_drift():
    for parts in ([{"duration_min": 120}], [{"duration_min": 120}, {"duration_min": 90}], [{"duration_min": 15}, {"duration_min": 165}]):
        with pytest.raises(ContractError):
            run([session("s1", duration_min=180, parts=parts)], [room("r1")])

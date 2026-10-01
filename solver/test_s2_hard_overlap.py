"""A2 S2 verify — hard overlap: teacher, section, room. Run: pytest solver/"""

from __future__ import annotations

from solver.fixtures import (
    assert_grid_sane,
    double_bookings,
    room,
    run,
    sections_of,
    session,
)
from solver.grid import overlaps


def test_touching_blocks_do_not_overlap():
    assert overlaps(540, 630, 630, 720) is False
    assert overlaps(540, 640, 630, 720) is True


def test_one_section_never_double_booked():
    sessions = [session("s1", duration_min=90), session("s2", duration_min=90), session("s3", duration_min=120)]
    result, _ = run(sessions, [room("r1"), room("r2")])
    assert result["conflicts"] == []
    assert_grid_sane(result["assignments"])
    assert double_bookings(result["assignments"], sessions, sections_of) == []


def test_one_teacher_never_double_booked():
    sessions = [
        session("s1", teacher_id="t1"),
        session("s2", teacher_id="t1", section_ids=("B",)),
        session("s3", teacher_id="t2", section_ids=("C",)),
    ]
    result, _ = run(sessions, [room("r1"), room("r2")])
    assert result["conflicts"] == []
    assert double_bookings(result["assignments"], sessions, lambda s: [("teacher", s["teacher_id"])]) == []


def test_one_room_never_double_booked_and_sequential_when_scarce():
    sessions = [session("s1", duration_min=180), session("s2", duration_min=180, section_ids=("B",))]
    result, _ = run(sessions, [room("only")])
    assert result["conflicts"] == []
    assert double_bookings(result["assignments"], sessions, lambda s: [("room", "only")]) == []
    assert len(result["assignments"]) == 2


def test_no_rooms_means_unplaced_not_silent_success():
    result, _ = run([session("s1")], [])
    assert result["assignments"] == []
    assert [c["session_id"] for c in result["conflicts"]] == ["s1"]


def test_longest_and_largest_placed_first_keeps_order_stable():
    sessions = [session("small", combined_strength=30, duration_min=60), session("big", combined_strength=120, duration_min=180)]
    result, _ = run(sessions, [room("r1", capacity=200)])
    first = result["assignments"][0]
    assert first["session_id"] == "big"
    assert first["start"] == "08:00" and first["room_id"] == "r1"

"""A2 S9 verify — penalty score + explain. Run: pytest solver/"""

from __future__ import annotations

from solver import explain
from solver.fixtures import room, run, session, window
from solver.score import WEIGHTS, breakdown


def test_a_perfect_week_scores_zero():
    result, request = run([session("s1")], [room("r1", home_dept="CSE")])
    assert result["score"] == 0
    assert breakdown(request, result)["penalty"] == 0


def test_unplaced_sessions_dominate_the_penalty():
    result, request = run([session("s1")], [])
    assert result["score"] == WEIGHTS["unplaced_session"]
    assert breakdown(request, result)["unplaced_session"] == 1


def test_unavoidable_gap_is_counted_per_half_hour():
    rooms = [
        room("T1", windows=[window(days=(0,), start="08:00", end="09:30", applies_to="MOCK:freshers")]),
        room("L1", room_type="lab", windows=[window(days=(0,), start="11:00", end="14:00", applies_to="MOCK:freshers")]),
    ]
    sessions = [
        session("theory1"),
        session("lab1", duration_min=180, required_room_type="lab", windows_group="freshers"),
    ]
    result, request = run(sessions, rooms)
    # Mon: 08:00-09:30 then 11:00-14:00 -> three idle half-hours, nothing else possible.
    assert breakdown(request, result)["gap_slot"] == 3
    assert result["score"] == 3 * WEIGHTS["gap_slot"]


def test_seat_outside_home_department_is_a_small_penalty():
    result, request = run([session("s1", dept="CSE")], [room("foreign", home_dept="ECE")])
    assert breakdown(request, result)["home_mismatch"] == 1
    assert result["score"] == WEIGHTS["home_mismatch"]


def test_score_is_recomputable_from_the_public_result():
    result, request = run([session("s1", dept="CSE")], [room("foreign", home_dept="ECE")])
    assert breakdown(request, result)["penalty"] == result["score"]


def test_explain_covers_score_placements_and_conflicts():
    result, request = run([session("s1")], [])
    lines = explain(request, result)
    assert lines[0].startswith("score 1000 (0 is a perfect week)")
    assert any(line.startswith("unplaced_session on s1") for line in lines)

    result, request = run(
        [session("lab1", required_room_type="lab", windows_group="seniors")],
        [room("L1", room_type="lab", windows=[window(applies_to="MOCK:freshers")])],
    )
    lines = explain(request, result)
    assert any("window_violation" in line and "MOCK" in line for line in lines)


def test_explain_names_parts_and_rooms():
    result, request = run(
        [session("s1", duration_min=180, parts=[{"duration_min": 120}, {"duration_min": 60}])],
        [room("r1", home_dept="CSE")],
    )
    lines = explain(request, result)
    assert len([line for line in lines if line.startswith("placed s1 part")]) == 2
    assert "in r1 [theory, home dept CSE]" in lines[1]

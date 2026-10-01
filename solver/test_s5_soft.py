"""A2 S5 verify — soft home-dept preference + gap minimisation. Run: pytest solver/"""

from __future__ import annotations

from solver.fixtures import assignments_of, room, run, session, window
from solver.grid import idle_slots, to_minutes
from solver.soft import HOME_MISMATCH, home_cost

LAB_MOCK = window(days=(0,), start="11:00", end="14:00", applies_to="MOCK:freshers")


def test_home_department_preference_beats_room_order():
    sessions = [session("s1", dept="CSE")]
    rooms = [room("foreign", home_dept="ECE"), room("home", home_dept="CSE")]
    result, _ = run(sessions, rooms)
    assert assignments_of(result)["s1"]["room_id"] == "home"
    assert home_cost(sessions[0], rooms[1]) == 0
    assert home_cost(sessions[0], rooms[0]) == HOME_MISMATCH


def test_sessions_of_one_section_are_packed_without_holes():
    sessions = [session("a"), session("b"), session("c")]
    result, _ = run(sessions, [room("r1")])
    placed = assignments_of(result)
    assert [placed[s]["start"] for s in ("a", "b", "c")] == ["08:00", "09:30", "11:00"]
    blocks = [(to_minutes(placed[s]["start"]), to_minutes(placed[s]["end"])) for s in ("a", "b", "c")]
    assert idle_slots(blocks) == 0


def test_fixed_lab_window_pulls_the_rest_of_the_section_adjacent_to_it():
    sessions = [
        session("lab1", duration_min=180, required_room_type="lab", windows_group="freshers"),
        session("theory1", course="CS101"),
    ]
    rooms = [room("L1", room_type="lab", windows=[LAB_MOCK]), room("T1")]
    result, _ = run(sessions, rooms)
    placed = assignments_of(result)
    assert (placed["lab1"]["day"], placed["lab1"]["start"], placed["lab1"]["end"]) == (0, "11:00", "14:00")
    assert (placed["theory1"]["day"], placed["theory1"]["start"], placed["theory1"]["end"]) == (0, "09:30", "11:00")


def test_soft_preferences_never_block_a_placement():
    sessions = [session("lonely", dept="MECH")]
    result, _ = run(sessions, [room("foreign", home_dept="ECE")])
    assert result["conflicts"] == []
    assert assignments_of(result)["lonely"]["room_id"] == "foreign"


def test_result_is_deterministic_across_runs():
    sessions = [session(f"s{i}", duration_min=120, section_ids=("A", "B") if i % 2 else ("A",)) for i in range(4)]
    rooms = [room("r1"), room("r2")]
    first, _ = run(sessions, rooms)
    second, _ = run(sessions, rooms)
    assert first == second

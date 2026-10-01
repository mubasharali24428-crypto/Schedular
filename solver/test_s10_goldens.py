"""A2 S10 verify — frozen contract samples, invariant-checked. Run: pytest solver/

Goldens prove, meetings don't: these compare a fresh solve against the checked-in
JSON, and separately assert the invariants a wrong golden would have to break.
"""

from __future__ import annotations

from solver.fixtures import change_request, double_bookings, room, run, sections_of, session
from solver.grid import to_minutes
from solver.samples import SAMPLES, dump, drift, load_request, load_result, request_path, result_path
from solver.solver import CONFLICT_CODES, solve

DAY_INDEX = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


def day_index(value) -> int:
    return DAY_INDEX[value[:3].lower()] if isinstance(value, str) else value


def room_clashes(assignments) -> list:
    busy: dict = {}
    hits: list = []
    for assignment in assignments:
        slot = (assignment["room_id"], assignment["day"])
        start, end = to_minutes(assignment["start"]), to_minutes(assignment["end"])
        for other_start, other_end in busy.get(slot, ()):
            if start < other_end and other_start < end:
                hits.append(slot)
        busy.setdefault(slot, []).append((start, end))
    return hits


def test_sample_files_exist_in_pairs():
    for name in SAMPLES:
        assert request_path(name).exists(), name
        assert result_path(name).exists(), name


def test_frozen_results_still_reproduce_and_report_no_drift():
    assert drift() == {}
    for name in SAMPLES:
        assert dump(solve(load_request(name))) == dump(load_result(name)), name


def test_frozen_results_keep_the_three_key_shape():
    for name in SAMPLES:
        result = load_result(name)
        assert set(result) == {"assignments", "conflicts", "score"}
        assert isinstance(result["score"], int) and result["score"] >= 0


def test_every_frozen_conflict_code_is_declared():
    seen = {c["code"] for name in SAMPLES for c in load_result(name)["conflicts"]}
    assert seen <= set(CONFLICT_CODES)
    assert {"day_move_not_allowed", "change_request_no_target", "slot_not_on_grid"} <= seen


def teacher_clashes(assignments, sessions) -> list:
    """Same overlap scan as rooms, keyed by teacher — sessions without a
    teacher_id carry no teacher constraint and are skipped."""
    index = {s["id"]: s for s in sessions}
    busy: dict = {}
    hits: list = []
    for assignment in assignments:
        teacher = index[assignment["session_id"]].get("teacher_id")
        if not teacher:
            continue
        slot = (teacher, assignment["day"])
        start, end = to_minutes(assignment["start"]), to_minutes(assignment["end"])
        for other_start, other_end in busy.get(slot, ()):
            if start < other_end and other_start < end:
                hits.append(slot)
        busy.setdefault(slot, []).append((start, end))
    return hits


def test_frozen_results_never_double_book_teachers():
    for name in SAMPLES:
        request, result = load_request(name), load_result(name)
        assert teacher_clashes(result["assignments"], request["sessions"]) == [], name


def test_frozen_results_never_double_book_sections_rooms_or_split_days():
    for name in SAMPLES:
        request, result = load_request(name), load_result(name)
        assert double_bookings(result["assignments"], request["sessions"], sections_of) == [], name
        assert room_clashes(result["assignments"]) == [], name
        seen_days: dict = {}
        for assignment in result["assignments"]:
            if "part_index" in assignment:
                days = seen_days.setdefault(assignment["session_id"], set())
                assert assignment["day"] not in days, f"{name}: split on one day"
                days.add(assignment["day"])


def test_frozen_placements_stay_inside_room_windows():
    for name in SAMPLES:
        request, result = load_request(name), load_result(name)
        rooms = {r["id"]: r for r in request["rooms"]}
        for assignment in result["assignments"]:
            windows = rooms[assignment["room_id"]]["windows"]
            if not windows:
                continue
            inside = any(
                assignment["day"] in [day_index(d) for d in window["days"]]
                and to_minutes(window["start"]) <= to_minutes(assignment["start"])
                and to_minutes(assignment["end"]) <= to_minutes(window["end"])
                for window in windows
            )
            assert inside, f"{name}: {assignment['session_id']} outside every window of {assignment['room_id']}"


def test_all_parts_of_a_split_land_inside_the_same_room_type():
    for name in SAMPLES:
        request, result = load_request(name), load_result(name)
        index = {s["id"]: s for s in request["sessions"]}
        for assignment in result["assignments"]:
            required = index[assignment["session_id"]].get("required_room_type")
            if required:
                room_type = {r["id"]: r["type"] for r in request["rooms"]}[assignment["room_id"]]
                assert room_type == required, f"{name}: {assignment['session_id']}"


def test_mutual_room_swaps_are_not_invented_by_the_solver():
    """Documented limitation: requests are answered independently, so a two-way
    swap needs Admin (S11 backlog) — the solver rejects both and changes nothing."""
    sessions = [session("s-one", teacher_id="t-one"), session("s-two", teacher_id="t-two", section_ids=("B",))]
    requests = [
        change_request("c-1", "t-one", proposed_room="R-2"),
        change_request("c-2", "t-two", proposed_room="R-1"),
    ]
    result, _ = run(sessions, [room("R-1"), room("R-2")], requests)
    assert sorted(c["code"] for c in result["conflicts"]) == ["room_overlap", "room_overlap"]
    assert {a["session_id"]: a["room_id"] for a in result["assignments"]} == {"s-one": "R-1", "s-two": "R-2"}

"""A2 S8 verify — same-day room swap only, day moves only when asked. Run: pytest solver/"""

from __future__ import annotations

from solver.fixtures import assignments_of, change_request, codes, request_conflicts, room, run, session
from solver.repair import _target

ROOMS = [room("r1"), room("r2")]


def base(sessions=None, requests=(), rooms=None):
    sessions = sessions or [session("s1", teacher_id="t1")]
    return run(sessions, rooms or ROOMS, requests)


def test_same_day_room_swap_is_applied():
    result, _ = base(requests=[change_request("c1", "t1", proposed_room="r2")])
    placed = assignments_of(result)
    assert result["conflicts"] == []
    assert (placed["s1"]["day"], placed["s1"]["start"], placed["s1"]["room_id"]) == (0, "08:00", "r2")


def test_day_move_needs_an_explicit_ask():
    result, _ = base(requests=[change_request("c1", "t1", proposed_day=2)])
    assert codes(result) == ["day_move_not_allowed"]
    assert assignments_of(result)["s1"]["day"] == 0

    result, _ = base(requests=[change_request("c1", "t1", proposed_day=2, allow_day_move=True)])
    assert result["conflicts"] == []
    assert assignments_of(result)["s1"]["day"] == 2


def test_clashing_proposal_is_rejected_and_the_timetable_is_untouched():
    sessions = [session("s1", teacher_id="t1"), session("s2", teacher_id="t2", section_ids=("B",))]
    result, _ = base(sessions=sessions, requests=[change_request("c1", "t1", proposed_room="r2")])
    placed = assignments_of(result)
    assert request_conflicts(result)["c1"]["code"] == "room_overlap"
    assert (placed["s1"]["day"], placed["s1"]["start"], placed["s1"]["room_id"]) == (0, "08:00", "r1")


def test_unknown_teacher_is_reported_not_ignored():
    result, _ = base(requests=[change_request("c1", "ghost", proposed_room="r2")])
    assert request_conflicts(result)["c1"]["code"] == "change_request_no_target"


def test_off_grid_or_past_end_proposals_are_rejected():
    for proposed_start in ("09:15", "17:30"):
        result, _ = base(requests=[change_request("c1", "t1", proposed_start=proposed_start)])
        assert request_conflicts(result)["c1"]["code"] == "slot_not_on_grid", proposed_start


def test_only_pending_requests_are_acted_on():
    result, _ = base(requests=[change_request("c1", "t1", proposed_room="r2", status="approved")])
    assert result["conflicts"] == []
    assert assignments_of(result)["s1"]["room_id"] == "r1"


def test_pending_requests_apply_in_a_stable_order():
    requests = [change_request("c2", "t1", proposed_room="r1"), change_request("c1", "t1", proposed_room="r2")]
    result, _ = base(requests=requests)
    assert result["conflicts"] == []
    assert assignments_of(result)["s1"]["room_id"] == "r1"


def test_ambiguous_request_reports_no_target_instead_of_guessing():
    sessions = [session("s1", teacher_id="t1"), session("s2", teacher_id="t1", section_ids=("B",))]
    result, _ = base(sessions=sessions, requests=[change_request("c1", "t1", proposed_room="r2")])
    assert request_conflicts(result)["c1"]["code"] == "change_request_no_target"


def test_target_singles_out_by_duration_and_reports_ambiguity():
    index = {"s1": {"teacher_id": "t1", "duration_min": 90}, "s2": {"teacher_id": "t1", "duration_min": 120}}
    placements = [{"session_id": "s1"}, {"session_id": "s2"}]
    placement, note = _target(placements, index, {"teacher": "t1"})
    assert placement is None and "proposed_duration" in note
    placement, note = _target(placements, index, {"teacher": "t1", "proposed_duration": 120})
    assert placement == {"session_id": "s2"} and note is None

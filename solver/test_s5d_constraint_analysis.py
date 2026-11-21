"""Constraint diagnostics: real counts from a public solve result, never a placeholder."""
from solver import gen
from solver.profile import get_constraint_analysis


def _state():
    request = gen.instance(seed=41, size="small")
    placed = request["sessions"][0]
    room = next(r for r in request["rooms"] if r["type"] == placed["required_room_type"])
    result = {
        "assignments": [{
            "session_id": placed["id"], "day": 0, "start": "11:00", "end": "13:00",
            "room_id": room["id"],
        }],
        "conflicts": [{
            "code": "unplaced_session", "session_id": request["sessions"][1]["id"],
            "detail": "no free slot this week",
        }],
        "score": 0,
    }
    return {"request": request, "result": result}


def test_known_conflict_and_known_soft_penalty_are_counted():
    analysis = get_constraint_analysis(_state())
    assert analysis["available"] is True
    assert analysis["hard_violations_by_type"] == {"unplaced_session": 1}
    assert analysis["hard_cost_by_type"]["unplaced_session"] == 1000
    # gen-s-1 is a CSE session placed in a LABOPS room: a real home mismatch.
    assert analysis["soft_cost_by_type"]["home_mismatch"] > 0
    assert analysis["score"] == analysis["hard_cost_by_type"]["unplaced_session"] + \
        analysis["soft_cost_by_type"]["gap_slot"] + analysis["soft_cost_by_type"]["home_mismatch"]
    counts = analysis["constraint_evaluation_counts"]
    assert counts["assignments"] == 1 and counts["conflicts"] == 1
    assert counts["sessions"] == len(_state()["request"]["sessions"])


def test_unplaced_conflict_is_never_reported_as_soft_cost():
    analysis = get_constraint_analysis(_state())
    assert "unplaced_session" not in analysis["soft_cost_by_type"]


def test_bare_result_reports_hard_counts_and_says_soft_costs_are_unavailable():
    state = _state()
    analysis = get_constraint_analysis(state["result"])
    assert analysis["available"] is True
    assert analysis["hard_violations_by_type"] == {"unplaced_session": 1}
    assert analysis["soft_cost_by_type"] == {}
    assert any("soft costs" in note for note in analysis["notes"])


def test_no_result_is_explicitly_unavailable():
    analysis = get_constraint_analysis({})
    assert analysis["available"] is False
    assert analysis["hard_violations_by_type"] == {}
    assert analysis["notes"]

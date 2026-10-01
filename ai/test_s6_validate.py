"""A4 S6 verify — a broken result is refused, never explained confidently."""

from __future__ import annotations

import copy

from ai.validate import explain_result, validate_result

GOOD = {
    "assignments": [
        {"session_id": "s1", "day": 0, "start": "08:00", "end": "09:30", "room_id": "r1"},
        {"session_id": "s1", "day": 2, "start": "08:00", "end": "09:00", "room_id": "r1", "part_index": 1},
        {"session_id": "s2", "day": 0, "start": "08:00", "end": "09:30", "room_id": "r2"},
    ],
    "conflicts": [{"code": "day_move_not_allowed", "session_id": "s2", "detail": "same-day only", "request_id": "c1"}],
    "score": 10,
}


def broken(**overrides) -> dict:
    result = copy.deepcopy(GOOD)
    result.update(overrides)
    return result


def test_a_well_formed_result_passes():
    verdict = validate_result(GOOD)
    assert verdict == {"ok": True, "problems": []}


def test_missing_top_level_keys_are_reported():
    for key in ("assignments", "conflicts", "score"):
        result = broken()
        del result[key]
        assert not validate_result(result)["ok"], key


def test_a_bad_score_is_a_broken_result():
    for score in (-1, 1.5, "10", True):
        assert not validate_result(broken(score=score))["ok"], score


def test_impossible_assignments_are_reported():
    for field, value in (("day", 9), ("start", "9am"), ("end", "07:00"), ("room_id", None), ("session_id", None)):
        result = broken()
        result["assignments"][0][field] = value
        assert not validate_result(result)["ok"], (field, value)


def test_double_booked_room_and_duplicate_part_are_caught():
    result = broken()
    result["assignments"][2]["room_id"] = "r1"  # same room, same day, overlapping
    assert any("double-booked" in problem for problem in validate_result(result)["problems"])
    result = broken()
    result["assignments"][1]["part_index"] = 0  # same part id as the first placement
    assert any("duplicate placement" in problem for problem in validate_result(result)["problems"])


def test_conflicts_must_carry_a_code_and_detail():
    for conflict in ({}, {"code": "x"}, {"code": "x", "session_id": "s1"}):
        assert not validate_result(broken(conflicts=[conflict]))["ok"], conflict


def test_explanation_refuses_a_broken_result_instead_of_inventing_one():
    lines = explain_result(broken(score=-5))
    assert lines == ["I cannot read this result: score -5 must be a non-negative int"]


def test_explanation_is_plain_and_mentions_parts_and_requests():
    lines = explain_result(GOOD, session_labels={"s1": "CS101", "s2": "CS102"})
    assert lines[0] == "3 class(es) placed, 1 conflict(s), score 10."
    assert "CS101 (part 2): day 2 08:00-09:00 in r1." in lines
    assert any("request c1" in line and "day_move_not_allowed" in line for line in lines)


def test_explanation_is_deterministic():
    assert explain_result(GOOD, {"s1": "CS101"}) == explain_result(GOOD, {"s1": "CS101"})

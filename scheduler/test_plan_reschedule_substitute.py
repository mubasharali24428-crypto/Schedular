"""A2 P34 — substitute_teacher field wiring in plan_reschedule output."""

from __future__ import annotations

import pytest

from solver.gen import instance
from solver.reschedule import plan_reschedule
from solver.solver import solve


def _solved(size="small", seed=41):
    payload = instance(seed, size)
    return payload, solve(payload)["assignments"]


def _sessions(payload):
    return {s["id"]: s for s in payload["sessions"]}


def test_substitute_teacher_field_present_on_all_assignment_rows():
    """Every assignment row in the plan output carries substitute_teacher (None today)."""
    payload, placements = _solved()
    theory_room = next(r["id"] for r in payload["rooms"] if r["type"] == "theory")
    block = next(r for r in placements if r["room_id"] == theory_room)
    event = {"kind": "room_unavailable", "room": theory_room, "day": block["day"]}
    result = plan_reschedule(payload, placements, [event])

    for row in result["assignments"]:
        assert "substitute_teacher" in row, f"row {row} missing substitute_teacher key"
        assert row["substitute_teacher"] is None, f"expected None, got {row['substitute_teacher']}"


def test_substitute_teacher_none_when_teacher_unchanged():
    """Repair rows keep substitute_teacher=None when the session's teacher_id is unchanged."""
    payload, placements = _solved()
    theory_room = next(r["id"] for r in payload["rooms"] if r["type"] == "theory")
    block = next(r for r in placements if r["room_id"] == theory_room)
    event = {"kind": "room_unavailable", "room": theory_room, "day": block["day"]}
    result = plan_reschedule(payload, placements, [event])

    moved_sessions = {c["session_id"] for c in result["changes"] if c["action"] == "moved"}
    for row in result["assignments"]:
        if row["session_id"] in moved_sessions:
            assert row["substitute_teacher"] is None


def test_untouched_rows_unaffected_and_carry_substitute_teacher():
    """Blocks not touched by repair come back identical (plus substitute_teacher field)."""
    payload, placements = _solved()
    theory_room = next(r["id"] for r in payload["rooms"] if r["type"] == "theory")
    block = next(r for r in placements if r["room_id"] == theory_room)
    event = {"kind": "room_unavailable", "room": theory_room, "day": block["day"]}
    result = plan_reschedule(payload, placements, [event])

    affected_keys = {(block["room_id"], block["day"])}
    for row in placements:
        if (row["room_id"], row["day"]) not in affected_keys:
            repaired_row = next(r for r in result["assignments"] if r["session_id"] == row["session_id"] and r["day"] == row["day"] and r["start"] == row["start"])
            # Original fields unchanged
            for k, v in row.items():
                assert repaired_row[k] == v, f"field {k} changed: {v} -> {repaired_row[k]}"
            # New field present
            assert "substitute_teacher" in repaired_row
            assert repaired_row["substitute_teacher"] is None


def test_extra_class_row_carries_substitute_teacher():
    """Newly placed extra class rows also carry the substitute_teacher field."""
    payload, placements = _solved()
    from solver.gen import disruption
    event = disruption(23, payload, "extra_class")
    result = plan_reschedule(payload, placements, [event])

    extra_id = event["session"]["id"]
    extra_row = next(r for r in result["assignments"] if r["session_id"] == extra_id)
    assert "substitute_teacher" in extra_row
    assert extra_row["substitute_teacher"] is None


def test_instructor_absent_day_move_rows_carry_substitute_teacher():
    """Day-moved blocks from instructor_absent carry substitute_teacher field."""
    payload, placements = _solved()
    index = _sessions(payload)
    by_teacher_day = {}
    for row in placements:
        teacher = index[row["session_id"]].get("teacher_id")
        if teacher:
            by_teacher_day.setdefault((teacher, row["day"]), []).append(row)
    (teacher, day), blocks = sorted(by_teacher_day.items())[0]
    event = {"kind": "instructor_absent", "teacher": teacher, "day": day, "allow_day_move": True}
    result = plan_reschedule(payload, placements, [event])

    moved_ids = {c["session_id"] for c in result["changes"] if c["action"] == "moved"}
    for row in result["assignments"]:
        if row["session_id"] in moved_ids:
            assert "substitute_teacher" in row
            assert row["substitute_teacher"] is None
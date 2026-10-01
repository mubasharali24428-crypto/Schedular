"""A2 S11-R1 — plan_reschedule: validation gate + same-day room-move repair (spec §2)."""

from __future__ import annotations

import pytest

from solver.gen import instance
from solver.grid import to_minutes
from solver.reschedule import plan_reschedule
from solver.solver import solve
from solver.types import ContractError


def _solved(size="small", seed=41):
    payload = instance(seed, size)
    return payload, solve(payload)["assignments"]


def _sessions(payload):
    return {s["id"]: s for s in payload["sessions"]}


def _lab_block(payload, placements):
    index = _sessions(payload)
    for row in sorted(placements, key=lambda r: (r["session_id"], r["start"])):
        if index[row["session_id"]].get("required_room_type") == "lab":
            return row
    return None


def _room_block(payload, placements, room_id):
    index = _sessions(payload)
    for row in sorted(placements, key=lambda r: (r["day"], r["start"], r["session_id"])):
        if row["room_id"] == room_id and index[row["session_id"]].get("required_room_type") != "lab":
            return row
    return None


def _overlap_hits(assignments, payload):
    """Independent overlap check over room/teacher/section resources. Empty = clean."""
    index = _sessions(payload)
    busy = {}
    hits = []
    for row in assignments:
        session = index[row["session_id"]]
        keys = [("room", row["room_id"])]
        if session.get("teacher_id"):
            keys.append(("teacher", session["teacher_id"]))
        keys += [("section", section) for section in session["section_ids"]]
        start, end = to_minutes(row["start"]), to_minutes(row["end"])
        for key in keys:
            for other_start, other_end in busy.get((key, row["day"]), ()):
                if start < other_end and other_start < end:
                    hits.append((key, row["session_id"]))
            busy.setdefault((key, row["day"]), []).append((start, end))
    return hits


def test_validation_gate_stops_drift():
    payload, placements = _solved()
    for bad in (
        [dict(placements[0], session_id="ghost")],
        [dict(placements[0], room_id="ghost")],
        [dict(placements[0], day=9)],
        [dict(placements[0], start="07:00")],
        [{"day": 0}],
    ):
        with pytest.raises(ContractError):
            plan_reschedule(payload, bad, [])
    with pytest.raises(ContractError):
        plan_reschedule(payload, placements, [{"nope": 1}])
    with pytest.raises(ContractError):
        plan_reschedule(payload, placements, [{"kind": "earthquake", "room": "gen-r-2", "day": 0}])
    with pytest.raises(ContractError):
        plan_reschedule(payload, "not-a-list", [{"kind": "room_unavailable", "room": "gen-r-2", "day": 0}])


def test_closure_moves_only_affected_blocks():
    payload, placements = _solved()
    theory_room = next(r["id"] for r in payload["rooms"] if r["type"] == "theory")
    block = _room_block(payload, placements, theory_room)
    assert block is not None, "the seed-41 small instance must place theory blocks"
    event = {"kind": "room_unavailable", "room": theory_room, "day": block["day"]}
    result = plan_reschedule(payload, placements, [event])

    affected = [r for r in placements if r["room_id"] == theory_room and r["day"] == block["day"]]
    assert result["stats"] == {"changed": len(result["changes"]), "total": len(placements)}
    assert len(result["changes"]) == len(affected)
    for change in result["changes"]:
        assert change["action"] == "moved", change
        assert change["to"]["day"] == block["day"]  # same-day only (v1)
        assert change["from"]["room_id"] == theory_room
    for row in placements:
        if (row["room_id"], row["day"]) != (theory_room, block["day"]):
            assert row in result["assignments"], "untouched blocks must come back identical"
    assert not [a for a in result["assignments"] if a["room_id"] == theory_room and a["day"] == block["day"]]
    assert _overlap_hits(result["assignments"], payload) == []


def test_lab_closure_without_alternative_is_reported_unplaced():
    payload, placements = _solved()
    assert sum(1 for r in payload["rooms"] if r["type"] == "lab") == 1
    lab_row = _lab_block(payload, placements)
    assert lab_row is not None
    event = {"kind": "room_unavailable", "room": lab_row["room_id"], "day": lab_row["day"]}
    result = plan_reschedule(payload, placements, [event])
    change = next(c for c in result["changes"] if c["session_id"] == lab_row["session_id"])
    assert change["action"] == "unplaced" and change["to"] is None
    assert any(
        c["code"] == "no_alternative_room" and c["session_id"] == lab_row["session_id"]
        for c in result["conflicts"]
    )
    assert lab_row not in result["assignments"]
    assert _overlap_hits(result["assignments"], payload) == []


def test_closing_an_empty_room_day_is_a_noop():
    payload, placements = _solved()
    chosen = None
    for room in sorted(r["id"] for r in payload["rooms"]):
        used = {row["day"] for row in placements if row["room_id"] == room}
        for day in range(5):
            if day not in used:
                chosen = (room, day)
                break
        if chosen:
            break
    assert chosen is not None
    room, day = chosen
    result = plan_reschedule(payload, placements, [{"kind": "room_unavailable", "room": room, "day": day}])
    assert result["changes"] == [] and result["conflicts"] == []
    assert result["assignments"] == placements


def test_equipment_failure_uses_the_same_mechanics():
    payload, placements = _solved()
    lab_row = _lab_block(payload, placements)
    down = plan_reschedule(
        payload, placements, [{"kind": "room_unavailable", "room": lab_row["room_id"], "day": lab_row["day"]}]
    )
    broken = plan_reschedule(
        payload, placements, [{"kind": "equipment_failure", "room": lab_row["room_id"], "day": lab_row["day"]}]
    )
    assert broken["stats"] == down["stats"]
    assert [c["code"] for c in broken["conflicts"]] == [c["code"] for c in down["conflicts"]]
    assert [(c["session_id"], c["action"], c["to"]) for c in broken["changes"]] == [
        (c["session_id"], c["action"], c["to"]) for c in down["changes"]
    ]


def test_two_events_never_leave_blocks_in_a_closed_slot():
    payload, placements = _solved()
    days_by_room = {
        room: sorted({row["day"] for row in placements if row["room_id"] == room})
        for room in sorted({row["room_id"] for row in placements})
    }
    picked = [room for room, days in days_by_room.items() if days][:2]
    assert len(picked) == 2
    events = [{"kind": "room_unavailable", "room": room, "day": days_by_room[room][0]} for room in picked]
    result = plan_reschedule(payload, placements, events)
    keys = [(change["session_id"], change.get("part_index")) for change in result["changes"]]
    assert len(keys) == len(set(keys))  # deduped: one entry per touched block
    for room in picked:
        closed_day = days_by_room[room][0]
        assert not [a for a in result["assignments"] if a["room_id"] == room and a["day"] == closed_day]
    assert _overlap_hits(result["assignments"], payload) == []


def test_reschedule_is_deterministic():
    payload, placements = _solved()
    theory_room = next(r["id"] for r in payload["rooms"] if r["type"] == "theory")
    block = _room_block(payload, placements, theory_room)
    event = {"kind": "room_unavailable", "room": theory_room, "day": block["day"]}
    assert plan_reschedule(payload, placements, [event]) == plan_reschedule(payload, placements, [event])


def test_r2_kinds_are_not_silently_ignored():
    payload, placements = _solved()
    with pytest.raises(ValueError):
        plan_reschedule(
            payload, placements,
            [{"kind": "instructor_absent", "teacher": "gen-t-1", "day": 0, "allow_day_move": False}],
        )
    with pytest.raises(ValueError):
        plan_reschedule(
            payload, placements,
            [{"kind": "extra_class", "session": {"id": "x", "course": "c", "duration_min": 60,
                                                 "is_merged": False, "section_ids": ["gen-cse-1"],
                                                 "combined_strength": 30}}],
        )

"""A2 S11-R1 — plan_reschedule: validation gate + same-day room-move repair (spec §2)."""

from __future__ import annotations

import pytest

from solver.gen import disruption, instance
from solver.grid import to_minutes
from solver.reschedule import plan_reschedule
from solver.solver import solve
from solver.types import ContractError


def _solved(size="small", seed=41):
    payload = instance(seed, size)
    rows = solve(payload)["assignments"]
    for row in rows:
        row.setdefault("substitute_teacher", None)  # P34 shape: plan rows always carry the key
    return payload, rows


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


def _teacher_with_blocks(payload, placements):
    """Deterministically pick a (teacher, day, sorted blocks) trio with >=1 block."""
    index = _sessions(payload)
    by_teacher_day = {}
    for row in placements:
        teacher = index[row["session_id"]].get("teacher_id")
        if teacher:
            by_teacher_day.setdefault((teacher, row["day"]), []).append(row)
    (teacher, day), blocks = sorted(by_teacher_day.items())[0]
    return teacher, day, sorted(blocks, key=lambda r: (r["session_id"], r["start"]))


def test_instructor_absent_without_day_move_reports_unrepairable():
    payload, placements = _solved()
    teacher, day, blocks = _teacher_with_blocks(payload, placements)
    event = {"kind": "instructor_absent", "teacher": teacher, "day": day, "allow_day_move": False}
    result = plan_reschedule(payload, placements, [event])

    assert len(result["changes"]) == len(blocks)
    for change in result["changes"]:
        assert change["action"] == "unplaced" and change["to"] is None
    assert {c["code"] for c in result["conflicts"]} == {"disruption_unrepairable"}
    assert all("allow_day_move" in c["detail"] for c in result["conflicts"])
    dropped = {block["session_id"] for block in blocks}
    assert len(result["assignments"]) == len(placements) - len(dropped)
    for row in placements:
        if row["session_id"] not in dropped:
            assert row in result["assignments"]


def test_instructor_absent_with_day_move_moves_off_the_absent_day():
    payload, placements = _solved()
    teacher, day, blocks = _teacher_with_blocks(payload, placements)
    event = {"kind": "instructor_absent", "teacher": teacher, "day": day, "allow_day_move": True}
    result = plan_reschedule(payload, placements, [event])

    assert [c["action"] for c in result["changes"]] == ["moved"] * len(blocks)
    for change in result["changes"]:
        assert change["from"]["day"] == day
        assert change["to"]["day"] != day
    assert result["conflicts"] == []
    assert len(result["assignments"]) == len(placements)
    moved = {c["session_id"] for c in result["changes"]}
    for row in placements:
        if row["session_id"] not in moved:
            assert row in result["assignments"]
    assert _overlap_hits(result["assignments"], payload) == []


def test_instructor_absent_on_an_empty_day_is_a_noop():
    payload, placements = _solved()
    index = _sessions(payload)
    teacher = index[placements[0]["session_id"]]["teacher_id"]
    used_days = {row["day"] for row in placements if index[row["session_id"]].get("teacher_id") == teacher}
    free_day = next(d for d in range(5) if d not in used_days)
    event = {"kind": "instructor_absent", "teacher": teacher, "day": free_day, "allow_day_move": False}
    result = plan_reschedule(payload, placements, [event])
    assert result["changes"] == [] and result["conflicts"] == []
    assert result["assignments"] == placements


def test_extra_class_places_only_the_new_session():
    payload, placements = _solved()
    event = disruption(23, payload, "extra_class")
    result = plan_reschedule(payload, placements, [event])
    extra_id = event["session"]["id"]

    assert result["conflicts"] == []
    assert len(result["assignments"]) == len(placements) + 1
    for row in placements:
        assert row in result["assignments"], "existing blocks must not move for an extra class"
    change = next(c for c in result["changes"] if c["session_id"] == extra_id)
    assert change["action"] == "moved" and change["from"] is None and change["to"] is not None
    scanned = dict(payload, sessions=payload["sessions"] + [event["session"]])  # extras join the index
    assert _overlap_hits(result["assignments"], scanned) == []
    assert plan_reschedule(payload, placements, [event]) == result


def test_extra_class_without_a_legal_room_is_unplaced_session():
    payload = {
        "sessions": [{"id": "s1", "course": "c1", "duration_min": 60, "is_merged": False,
                      "section_ids": ["A"], "combined_strength": 30}],
        "rooms": [{"id": "r1", "erp_id": None, "capacity": 50, "type": "theory",
                   "home_dept": "CSE", "windows": []}],
    }
    placements = solve(payload)["assignments"]
    event = {"kind": "extra_class", "session": {"id": "x1", "course": "x", "duration_min": 60,
             "is_merged": False, "section_ids": ["B"], "combined_strength": 30, "required_room_type": "lab"}}
    result = plan_reschedule(payload, placements, [event])
    assert [c["code"] for c in result["conflicts"]] == ["unplaced_session"]
    assert len(result["assignments"]) == len(placements)
    change = next(c for c in result["changes"] if c["session_id"] == "x1")
    assert change["action"] == "unplaced" and change["from"] is None and change["to"] is None


def test_disruption_event_validation():
    payload, placements = _solved()
    for event in (
        {"kind": "instructor_absent", "teacher": "gen-t-1", "day": 0},  # missing allow_day_move
        {"kind": "instructor_absent", "teacher": "", "day": 0, "allow_day_move": False},
        {"kind": "instructor_absent", "teacher": "gen-t-1", "day": 9, "allow_day_move": False},
        {"kind": "room_unavailable", "room": "ghost-room", "day": 0},
        {"kind": "instructor_absent", "teacher": "ghost-teacher", "day": 0, "allow_day_move": False},
        {"kind": "extra_class", "session": "not-a-dict"},
        {"kind": "extra_class", "session": {"id": "gen-s-1", "course": "c", "duration_min": 60,
                                            "is_merged": False, "section_ids": ["A"], "combined_strength": 30}},
        {"kind": "extra_class", "session": {"id": "x9", "course": "c", "duration_min": 120,
                                             "is_merged": False, "section_ids": ["A"], "combined_strength": 30,
                                             "parts": [{"duration_min": 60}, {"duration_min": 60}]}},
        {"kind": "room_unavailable", "room": "gen-r-2", "days": []},
        {"kind": "room_unavailable", "room": "gen-r-2", "days": [0, 9]},
    ):
        with pytest.raises(ContractError):
            plan_reschedule(payload, placements, [event])


def test_week_closure_moves_every_affected_block():
    payload, placements = _solved()
    theory_room = next(r["id"] for r in payload["rooms"] if r["type"] == "theory")
    affected = [r for r in placements if r["room_id"] == theory_room]
    assert len({r["day"] for r in affected}) >= 2, "week test needs blocks on 2+ days"
    event = {"kind": "room_unavailable", "room": theory_room, "days": [0, 1, 2, 3, 4]}
    result = plan_reschedule(payload, placements, [event])
    assert result["stats"] == {"changed": len(result["changes"]), "total": len(placements)}
    assert [c["action"] for c in result["changes"]] == ["moved"] * len(affected)
    for change in result["changes"]:
        assert change["from"]["room_id"] == theory_room
        assert change["to"]["day"] == change["from"]["day"]  # same-day only (v1)
        assert "escalated" not in change
    for row in placements:
        if row["room_id"] != theory_room:
            assert row in result["assignments"], "untouched blocks must come back identical"
    assert not [a for a in result["assignments"] if a["room_id"] == theory_room]
    assert _overlap_hits(result["assignments"], payload) == []


def test_week_closure_without_same_week_slot_escalates():
    payload, placements = _solved()
    lab_row = _lab_block(payload, placements)
    event = {"kind": "room_unavailable", "room": lab_row["room_id"], "days": [0, 1, 2, 3, 4]}
    result = plan_reschedule(payload, placements, [event])
    lab_changes = [c for c in result["changes"] if c["session_id"] == lab_row["session_id"]]
    assert lab_changes and all(c["action"] == "unplaced" for c in lab_changes)
    assert all(c.get("escalated") is True and "escalate" in c["reason"] for c in lab_changes)
    assert plan_reschedule(payload, placements, [event]) == result

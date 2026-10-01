"""A2 S11-G1 — generator determinism + frozen-shape validity (no Django, no I/O)."""

from __future__ import annotations

import json

import pytest

from solver.gen import DISRUPTION_KINDS, SIZES, disruption, instance
from solver.grid import overlaps, to_minutes
from solver.solver import capacity_needed, solve
from solver.types import normalize_request, normalize_session
from solver.windows import allows


def test_same_seed_is_identical():
    assert json.dumps(instance(7, "small"), sort_keys=True) == json.dumps(instance(7, "small"), sort_keys=True)
    assert instance(11, "medium") == instance(11, "medium")


def test_different_seeds_differ():
    assert instance(1, "small") != instance(2, "small")


@pytest.mark.parametrize("size", sorted(SIZES))
def test_counts_match_the_size_table(size):
    departments, sessions, teachers, rooms = SIZES[size]
    payload = instance(41, size)
    assert len(payload["sessions"]) == sessions
    assert len(payload["rooms"]) == rooms
    assert len({s["teacher_id"] for s in payload["sessions"]}) == teachers
    assert payload["change_requests"] == []


@pytest.mark.parametrize("size", sorted(SIZES))
def test_payload_passes_the_contract_gate(size):
    payload = instance(3, size)
    assert len(normalize_request(payload)["sessions"]) == len(payload["sessions"])


@pytest.mark.parametrize("size", sorted(SIZES))
def test_grid_rules_and_room_shapes(size):
    payload = instance(5, size)
    for session in payload["sessions"]:
        assert session["duration_min"] % 30 == 0
        assert 60 <= session["duration_min"] <= 180
        assert session["section_ids"]
        assert isinstance(session["is_merged"], bool)
    for room in payload["rooms"]:
        assert room["type"] in ("theory", "lab")
        if room["type"] == "lab":
            assert room["windows"][0]["applies_to"].startswith("MOCK:")
        else:
            assert room["windows"] == []


def test_lab_sessions_carry_the_mock_lab_group():
    payload = instance(9, "medium")
    lab_sessions = [s for s in payload["sessions"] if s.get("required_room_type") == "lab"]
    assert lab_sessions
    assert all(s["windows_group"] == "gen-lab" for s in lab_sessions)


def test_merged_sessions_are_opt_in_and_atomic():
    payloads = [instance(seed, size) for seed in (3, 41) for size in sorted(SIZES)]
    merged = [s for payload in payloads for s in payload["sessions"] if s["is_merged"]]
    assert merged, "expected at least one merged session across the probe seeds"
    for session in merged:
        assert len(session["section_ids"]) == 2
        assert "parts" not in session


def test_unknown_size_raises():
    with pytest.raises(ValueError):
        instance(1, "epic")


# --- G2: disruption mints ---------------------------------------------------


def _hard_scan(payload, result):
    """Independent scan of solve() output; a non-empty list means a hard violation."""
    sessions = {s["id"]: s for s in payload["sessions"]}
    rooms = {r["id"]: r for r in payload["rooms"]}
    busy = {}
    problems = []
    for assignment in result["assignments"]:
        session, room = sessions[assignment["session_id"]], rooms[assignment["room_id"]]
        start, end = to_minutes(assignment["start"]), to_minutes(assignment["end"])
        if start >= end or not 0 <= assignment["day"] <= 6:
            problems.append(("grid", assignment["session_id"]))
        required = session.get("required_room_type")
        if required and room["type"] != required:
            problems.append(("room_type", assignment["session_id"]))
        if room["capacity"] < capacity_needed(session):
            problems.append(("capacity", assignment["session_id"]))
        if not allows(room["windows"], assignment["day"], start, end, session.get("windows_group")):
            problems.append(("window", assignment["session_id"]))
        resources = [("room", assignment["room_id"])]
        if session.get("teacher_id"):
            resources.append(("teacher", session["teacher_id"]))
        resources += [("section", section) for section in session["section_ids"]]
        for kind, key in resources:
            for other_start, other_end in busy.get((kind, key, assignment["day"]), ()):
                if overlaps(start, end, other_start, other_end):
                    problems.append((f"{kind}_clash", assignment["session_id"]))
            busy.setdefault((kind, key, assignment["day"]), []).append((start, end))
    return problems


@pytest.mark.parametrize("kind", DISRUPTION_KINDS)
def test_disruption_is_deterministic(kind):
    payload = instance(41, "medium")
    assert disruption(9, payload, kind) == disruption(9, payload, kind)


def test_instructor_absent_references_a_teacher_in_the_request():
    payload = instance(3, "small")
    event = disruption(7, payload, "instructor_absent")
    assert event["teacher"] in {s["teacher_id"] for s in payload["sessions"]}
    assert event["day"] in (0, 1, 2, 3, 4)
    assert isinstance(event["allow_day_move"], bool)


def test_room_events_reference_rooms_in_the_request():
    payload = instance(5, "medium")
    rooms = {r["id"]: r for r in payload["rooms"]}
    down = disruption(11, payload, "room_unavailable")
    assert down["room"] in rooms and down["day"] in (0, 1, 2, 3, 4)
    broken = disruption(13, payload, "equipment_failure")
    assert rooms[broken["room"]]["type"] == "lab"


def test_extra_class_is_a_valid_session_shape():
    payload = instance(17, "small")
    event = disruption(19, payload, "extra_class")
    session = event["session"]
    assert session["id"].startswith("gen-s-extra-")
    assert session["duration_min"] % 30 == 0
    assert session["section_ids"]
    normalize_session(session)  # raises ContractError on any drift


def test_equipment_failure_requires_a_lab_room():
    bare = {
        "sessions": [{"id": "s1", "course": "c", "duration_min": 60, "is_merged": False,
                      "section_ids": ["A"], "combined_strength": 30}],
        "rooms": [{"id": "r1", "erp_id": None, "capacity": 50, "type": "theory",
                   "home_dept": "CSE", "windows": []}],
    }
    with pytest.raises(ValueError):
        disruption(1, bare, "equipment_failure")


def test_unknown_disruption_kind_raises():
    with pytest.raises(ValueError):
        disruption(1, instance(1, "small"), "earthquake")


def test_medium_instance_solve_smoke():
    """Zero hard violations among placed blocks, verified by an independent scan."""
    payload = instance(41, "medium")
    result = solve(payload)
    assert result["conflicts"] == []
    assert len(result["assignments"]) == 100
    assert _hard_scan(payload, result) == []

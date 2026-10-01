"""A5 S11-G3 — generated-instance matrix (small/medium × golden seeds).

Zero hard violations, verified by an INDEPENDENT scan (never the solver's own
conflicts list), plus frozen placement counts — a count moving means solver or
generator behavior changed, which is exactly what this matrix exists to catch.
Re-baseline the counts only in the same A0-stamped session as the change.

Large instances are env-gated (`SCHED_MATRIX_LARGE=1`) because a 300-session
solve takes ~25s; small/medium keep the default suite honest.
"""

from __future__ import annotations

import os

import pytest

from solver.gen import instance
from solver.grid import overlaps, to_minutes
from solver.solver import capacity_needed, solve
from solver.windows import allows

GOLDEN_SEEDS = (41, 7, 2026)
EXPECTED_PLACED = {
    ("small", 41): 20,
    ("small", 7): 20,
    ("small", 2026): 20,
    ("medium", 41): 100,
    ("medium", 7): 100,
    ("medium", 2026): 100,
}
MATRIX = [(size, seed) for size in ("small", "medium") for seed in GOLDEN_SEEDS]


def _hard_violations(payload, result):
    """Independent scan: overlaps, capacity, room type, windows, grid. Empty = clean."""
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


@pytest.mark.parametrize("size,seed", MATRIX)
def test_no_hard_violations_and_frozen_counts(size, seed):
    payload = instance(seed, size)
    result = solve(payload)
    assert result["conflicts"] == [], (size, seed, result["conflicts"])
    assert len(result["assignments"]) == EXPECTED_PLACED[(size, seed)]
    assert _hard_violations(payload, result) == []


@pytest.mark.skipif(
    os.environ.get("SCHED_MATRIX_LARGE") != "1",
    reason="large instance is env-gated: run with SCHED_MATRIX_LARGE=1 (~25s)",
)
def test_large_instance_places_completely():
    payload = instance(41, "large")
    result = solve(payload)
    assert result["conflicts"] == []
    assert len(result["assignments"]) == 300
    assert _hard_violations(payload, result) == []

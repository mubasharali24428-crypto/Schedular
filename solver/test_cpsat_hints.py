"""Phase 8.1 — heuristic placements become CP-SAT solution hints.

Default posture is untouched: without SCHED_CPSAT_HINTS the model builds
exactly as before (no AddHint calls), so goldens and the promotion evidence
cannot move. With the flag on, warm rows that no candidate can satisfy are
silently dropped — a hint is advisory, never a constraint.
"""
from __future__ import annotations

import pytest

from solver.cpsat_engine import solve_feasibility
from solver.solver import solve


def _request() -> dict:
    return {
        "sessions": [
            {"id": "s1", "course": "c1", "duration_min": 60, "is_merged": False,
             "section_ids": ["sec1"], "combined_strength": 10, "teacher_id": "t1",
             "dept": "d1"},
            {"id": "s2", "course": "c2", "duration_min": 60, "is_merged": False,
             "section_ids": ["sec2"], "combined_strength": 10, "teacher_id": "t2",
             "dept": "d1"},
            {"id": "s3", "course": "c3", "duration_min": 120, "is_merged": False,
             "section_ids": ["sec3"], "combined_strength": 20, "teacher_id": "t1",
             "dept": "d2"},
        ],
        "rooms": [
            {"id": "r1", "capacity": 40, "type": "theory", "home_dept": "d1"},
            {"id": "r2", "capacity": 40, "type": "theory", "home_dept": "d2"},
        ],
    }


def _warm_rows(request: dict) -> list:
    """Heuristic placements as warm rows (minutes, the contract's warm_starts shape)."""
    result = solve(request)
    rows = []
    for row in result["assignments"]:
        rows.append({
            "session_id": row["session_id"],
            "day": row["day"],
            "start": int(row["start"][:2]) * 60 + int(row["start"][3:]),
            "end": int(row["end"][:2]) * 60 + int(row["end"][3:]),
            "room_id": row["room_id"],
        })
    return rows


def test_default_has_no_hints_and_solves_as_before(monkeypatch):
    monkeypatch.delenv("SCHED_CPSAT_HINTS", raising=False)
    request = _request()
    result = solve_feasibility(request)
    assert len(result["assignments"]) == 3
    assert result["conflicts"] == []


def test_hints_accept_the_heuristic_solution(monkeypatch):
    monkeypatch.setenv("SCHED_CPSAT_HINTS", "1")
    request = dict(_request())
    request["warm_starts"] = _warm_rows(_request())
    result = solve_feasibility(request)
    assert len(result["assignments"]) == 3
    assert result["conflicts"] == []
    # Deterministic: the hinted solve is reproducible byte for byte.
    again = solve_feasibility(dict(_request(), warm_starts=request["warm_starts"]))
    assert again["assignments"] == result["assignments"]


def test_hints_are_advisory_not_binding(monkeypatch):
    """An illegal warm row (room r1 has no 180-minute fit on the 30-min grid
    from 17:00) must be dropped, not crash or distort the solve."""
    monkeypatch.setenv("SCHED_CPSAT_HINTS", "1")
    request = dict(_request())
    request["warm_starts"] = [
        {"session_id": "s3", "day": 0, "start": 17 * 60, "end": 20 * 60, "room_id": "r1"},
    ]
    result = solve_feasibility(request)
    assert len(result["assignments"]) == 3


def test_hints_accept_hhmm_strings(monkeypatch):
    """The app layer carries HH:MM snapshots; the intake converts instead of
    demanding a second shape."""
    monkeypatch.setenv("SCHED_CPSAT_HINTS", "1")
    request = dict(_request())
    request["warm_starts"] = [
        {"session_id": "s1", "day": 0, "start": "09:00", "end": "10:00", "room_id": "r1"},
        {"session_id": "s2", "day": 0, "start": "10:00", "end": "11:00", "room_id": "r1"},
        {"session_id": "s3", "day": 1, "start": "09:00", "end": "11:00", "room_id": "r2"},
    ]
    result = solve_feasibility(request)
    assert len(result["assignments"]) == 3
    assert result["conflicts"] == []


@pytest.mark.parametrize("raw,expected", [("0", False), ("1", True), ("true", True),
                                          ("YES", True), ("", False), ("off", False)])
def test_hints_flag_parsing(monkeypatch, raw, expected):
    monkeypatch.setenv("SCHED_CPSAT_HINTS", raw)
    from solver.cpsat_engine import hints_enabled
    assert hints_enabled() is expected

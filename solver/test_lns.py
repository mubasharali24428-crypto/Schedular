"""Phase 8.4 — large-neighborhood search tests.

The guarantees under test: passes=0 is the heuristic byte-for-byte; a pass
never regresses (placements, conflicts, score); seed conflicts outside the
window survive the merge; and the whole path is deterministic.
"""
from __future__ import annotations

import pytest

from solver.gen import instance
from solver.lns import configured_passes, solve_lns
from solver.solver import solve


@pytest.mark.parametrize("raw,expected", [(None, 0), ("", 0), ("0", 0), ("3", 3),
                                          ("-2", 0), ("junk", 0)])
def test_passes_parsing(monkeypatch, raw, expected):
    if raw is None:
        monkeypatch.delenv("SCHED_LNS_PASSES", raising=False)
    else:
        monkeypatch.setenv("SCHED_LNS_PASSES", raw)
    assert configured_passes() == expected


def test_zero_passes_is_the_heuristic_solution():
    request = instance(41, "small")
    assert solve_lns(request, passes=0) == solve(request)


def test_lns_never_regresses_and_is_deterministic():
    request = instance(41, "small")
    heuristic = solve(request)
    first = solve_lns(request, passes=2)
    second = solve_lns(request, passes=2)
    assert len(first["assignments"]) == len(heuristic["assignments"])
    assert len(first["conflicts"]) <= len(heuristic["conflicts"])
    assert first["score"] <= heuristic["score"]
    assert first["assignments"] == second["assignments"]
    assert first["score"] == second["score"]


def test_seed_conflicts_carry_through_a_window():
    """A rejected change request (day move without permission) must survive an
    LNS round that re-places the very session it talks about."""
    request = {
        "sessions": [{"id": "s1", "course": "c1", "duration_min": 60, "is_merged": False,
                      "section_ids": ["sec1"], "combined_strength": 10,
                      "teacher_id": "t1", "dept": "d1"}],
        "rooms": [{"id": "r1", "capacity": 40, "type": "theory", "home_dept": "d1"}],
        "change_requests": [{"id": "cr1", "teacher": "t1", "proposed_day": 1,
                             "proposed_start": None, "proposed_duration": None,
                             "proposed_room": None, "reason": "wants tuesday"}],
    }
    heuristic = solve(request)
    assert len(heuristic["conflicts"]) == 1  # day_move_not_allowed

    result = solve_lns(request, passes=1)
    codes = [c["code"] for c in result["conflicts"]]
    assert codes == ["day_move_not_allowed"]
    assert result["score"] == heuristic["score"]


def test_unplaced_sessions_are_not_lost_to_a_window():
    """A session with nowhere to go must stay reported as unplaced after an
    LNS round reshuffles the sessions that did place."""
    request = {
        "sessions": [
            {"id": "fits", "course": "c1", "duration_min": 60, "is_merged": False,
             "section_ids": ["sec1"], "combined_strength": 10,
             "teacher_id": "t1", "dept": "d1"},
            {"id": "huge", "course": "c2", "duration_min": 60, "is_merged": False,
             "section_ids": ["sec2"], "combined_strength": 500,
             "teacher_id": "t2", "dept": "d1"},
        ],
        "rooms": [{"id": "r1", "capacity": 40, "type": "theory", "home_dept": "d1"}],
    }
    heuristic = solve(request)
    assert [c["code"] for c in heuristic["conflicts"]] == ["unplaced_session"]

    result = solve_lns(request, passes=1)
    assert len(result["assignments"]) == 1
    assert [c["code"] for c in result["conflicts"]] == ["unplaced_session"]

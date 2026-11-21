"""Phase 8.5 — adaptive ordering + seeded restarts.

The crafted instance is the classic greedy trap: the frozen hardest-first
order lets the big flexible session take the one lab slot the small
lab-only session uniquely needs, so B goes unplaced; bumping the failed
session to the front resolves it. At the default (0 restarts) the module is
solve() byte-for-byte.
"""
from __future__ import annotations

import pytest

from solver.restarts import configured_restarts, solve_restarts
from solver.solver import solve


def _trapped_request() -> dict:
    return {
        "sessions": [
            {"id": "A", "course": "big-flexible", "duration_min": 60, "is_merged": False,
             "section_ids": ["secA"], "combined_strength": 100, "teacher_id": "tA",
             "dept": "d1"},
            {"id": "B", "course": "small-lab", "duration_min": 60, "is_merged": False,
             "section_ids": ["secB"], "combined_strength": 30, "teacher_id": "tB",
             "dept": "d1", "required_room_type": "lab"},
        ],
        "rooms": [
            # The only lab, and only for one slot — B's unique option.
            {"id": "r1", "capacity": 100, "type": "lab", "home_dept": "d1",
             "windows": [{"days": [0], "start": "08:00", "end": "09:00", "applies_to": "g"}]},
            {"id": "r2", "capacity": 100, "type": "theory", "home_dept": "d2"},
        ],
    }


def test_frozen_order_leaves_the_lab_session_unplaced():
    result = solve(_trapped_request())
    assert [c["session_id"] for c in result["conflicts"]] == ["B"]


@pytest.mark.parametrize("raw,expected", [(None, 0), ("", 0), ("0", 0), ("2", 2),
                                          ("-1", 0), ("junk", 0)])
def test_restarts_parsing(monkeypatch, raw, expected):
    if raw is None:
        monkeypatch.delenv("SCHED_RESTARTS", raising=False)
    else:
        monkeypatch.setenv("SCHED_RESTARTS", raw)
    assert configured_restarts() == expected


def test_zero_restarts_is_the_frozen_solve():
    request = _trapped_request()
    assert solve_restarts(request, restarts=0) == solve(request)


def test_restart_resolves_the_trap():
    result = solve_restarts(_trapped_request(), restarts=1)
    assert result["conflicts"] == []
    assert {row["session_id"] for row in result["assignments"]} == {"A", "B"}
    assert result["restarts_used"] == 1


def test_restarts_never_regress_a_clean_solve():
    """A fully placed instance stops after the frozen solve — the hook never
    runs. (Only a used restart adds provenance; zero restarts used means the
    frozen result's own fields, plus the used-count key.)"""
    request = {
        "sessions": [
            {"id": "S1", "course": "c1", "duration_min": 60, "is_merged": False,
             "section_ids": ["sec1"], "combined_strength": 10, "teacher_id": "t1",
             "dept": "d1"},
        ],
        "rooms": [{"id": "r1", "capacity": 40, "type": "theory", "home_dept": "d1"}],
    }
    result = solve_restarts(request, restarts=3)
    frozen = solve(request)
    assert result["restarts_used"] == 0
    for key in ("assignments", "conflicts", "score"):
        assert result[key] == frozen[key]


def test_restarts_are_deterministic():
    request = _trapped_request()
    first = solve_restarts(request, restarts=2)
    second = solve_restarts(request, restarts=2)
    assert first["assignments"] == second["assignments"]
    assert first["restarts_used"] == second["restarts_used"]

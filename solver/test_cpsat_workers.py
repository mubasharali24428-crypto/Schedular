"""Phase 8.3 — parallel search tuning.

The default stays NUM_WORKERS=1 with the fixed seed (ratified D3 determinism).
SCHED_CPSAT_WORKERS opts a deployment into parallel search; values are clamped
to [1, 8] so a stray env var cannot fork threads wildly, and junk falls back to
1 rather than raising inside a solve.
"""
from __future__ import annotations

import pytest

from solver.cpsat_engine import configured_max_time, configured_workers, solve_feasibility


@pytest.mark.parametrize("raw,expected", [
    (None, 1), ("", 1), ("1", 1), ("4", 4), ("8", 8),
    ("0", 1), ("-3", 1), ("99", 8), ("abc", 1),
])
def test_worker_parsing_and_clamping(monkeypatch, raw, expected):
    if raw is None:
        monkeypatch.delenv("SCHED_CPSAT_WORKERS", raising=False)
    else:
        monkeypatch.setenv("SCHED_CPSAT_WORKERS", raw)
    assert configured_workers() == expected


@pytest.mark.parametrize("raw,expected", [
    (None, 10.0), ("", 10.0), ("2.5", 2.5), ("0", 10.0), ("-1", 10.0), ("junk", 10.0),
])
def test_max_time_parsing(monkeypatch, raw, expected):
    if raw is None:
        monkeypatch.delenv("SCHED_CPSAT_MAX_S", raising=False)
    else:
        monkeypatch.setenv("SCHED_CPSAT_MAX_S", raw)
    assert configured_max_time() == expected


def test_parallel_solve_stays_correct(monkeypatch):
    """Multi-worker search may explore differently, but the result contract
    (placed count, no conflicts, deterministic score) must hold."""
    monkeypatch.setenv("SCHED_CPSAT_WORKERS", "4")
    result = solve_feasibility({
        "sessions": [
            {"id": "s1", "course": "c1", "duration_min": 60, "is_merged": False,
             "section_ids": ["sec1"], "combined_strength": 10, "teacher_id": "t1"},
            {"id": "s2", "course": "c2", "duration_min": 60, "is_merged": False,
             "section_ids": ["sec2"], "combined_strength": 10, "teacher_id": "t2"},
        ],
        "rooms": [{"id": "r1", "capacity": 40, "type": "theory", "home_dept": "d1"}],
    })
    assert len(result["assignments"]) == 2
    assert result["conflicts"] == []

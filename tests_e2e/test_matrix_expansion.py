"""A5 P80 — generated-matrix expansion (incl. dual-engine when active).

G3 pinned small/medium x seeds (41, 7, 2026) on the heuristic; P12 dual-ran
both engines over the same set. This file extends BOTH to new seeds
(99, 1234, 555) without churning those files: heuristic frozen counts +
zero violations, and explicit-opt-in cpsat hard-clean on the same cases
(medium cpsat places 0/100 under the cap — known P11 behavior — so its scan
is trivially clean; small cpsat genuinely places 20/20).
"""

from __future__ import annotations

import pytest

from solver.engine import solve_current
from solver.gen import instance
from solver.solver import solve
from tests_e2e.test_generated_matrix import _hard_violations

pytestmark = pytest.mark.slow  # out of the fast gate; runs in CI only on a nightly or a
# `full_suite=true` dispatch — see docs/runbook.md and tests_e2e/test_ci_workflow.py

NEW_SEEDS = (99, 1234, 555)
NEW_MATRIX = [(size, seed) for size in ("small", "medium") for seed in NEW_SEEDS]
EXPECTED_PLACED = {"small": 20, "medium": 100}


@pytest.mark.parametrize("size,seed", NEW_MATRIX)
def test_expanded_heuristic_counts_and_clean(size, seed):
    payload = instance(seed, size)
    result = solve(payload)
    assert result["conflicts"] == [], (size, seed, result["conflicts"])
    assert len(result["assignments"]) == EXPECTED_PLACED[size], (size, seed)
    assert _hard_violations(payload, result) == [], (size, seed)


@pytest.mark.parametrize("size,seed", NEW_MATRIX)
def test_expanded_cpsat_hard_clean(size, seed):
    """Dual-engine when active: explicit cpsat opt-in, never the default."""
    payload = instance(seed, size)
    result = solve_current(payload, engine="cpsat")
    assert _hard_violations(payload, result) == [], (size, seed)

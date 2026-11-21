"""Phase 8.5 — adaptive ordering + seeded restarts (SCHED_RESTARTS, default 0).

The frozen hardest-first greedy is deterministic and safe, but on tight
instances its one fixed order can leave a session unplaced that another order
would place. Each restart looks ONLY at the previous best's unplaced sessions,
jumps them to the front of the frozen order (stable sort — relative order
inside the groups never changes), and re-solves. A variant is kept only on a
strict win — fewer conflicts first, then a lower score — so the output never
regresses against the frozen-order solve, and at SCHED_RESTARTS=0 (the
default) this module returns solve() byte-for-byte.
"""
from __future__ import annotations

import os

from solver.solver import _ORDER_HOOK, solve

RESTARTS_ENV = "SCHED_RESTARTS"


def configured_restarts() -> int:
    raw = os.environ.get(RESTARTS_ENV, "").strip()
    if not raw:
        return 0
    try:
        value = int(raw)
    except ValueError:
        return 0
    return max(0, value)


def solve_restarts(request: dict, restarts: int | None = None) -> dict:
    """Frozen-order solve, then bounded failure-driven restarts. Frozen result
    shape: {assignments[], conflicts[], score} (+ `restarts_used` provenance)."""
    if restarts is None:
        restarts = configured_restarts()
    best = solve(request)
    if restarts <= 0:
        return best

    used = 0
    for _attempt in range(restarts):
        failed = {c["session_id"] for c in best["conflicts"] if c["code"] == "unplaced_session"}
        if not failed:
            break  # nothing adaptive left to try
        failed_ids = failed  # deterministic per attempt, captured by the hook

        def hook(sessions: list, ordered: list) -> list:
            return sorted(ordered, key=lambda s: (0 if s["id"] in failed_ids else 1,))

        token = _ORDER_HOOK.set(hook)
        try:
            variant = solve(request)
        finally:
            _ORDER_HOOK.reset(token)
        used += 1
        if (len(variant["conflicts"]), variant["score"]) < (len(best["conflicts"]), best["score"]):
            best = variant
    best["restarts_used"] = used
    return best

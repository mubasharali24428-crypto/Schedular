"""A5 S11-P12 (E3) — dual-run matrix: heuristic (default) vs cpsat (explicit).

Report only: both engines must pass the INDEPENDENT hard scan (copy, never
import another lane's helpers). Counts/scores are recorded (print), never
asserted — cpsat != heuristic by design (gap term omitted, 10s cap).
Trigger unfired: no gate, no flip, no golden changes.
"""

from __future__ import annotations

import os
import time

import pytest

from solver.engine import solve_current
from solver.gen import instance
from solver.grid import overlaps, to_minutes
from solver.samples import SAMPLES, load_request
from solver.solver import capacity_needed
from solver.types import normalize_request
from solver.windows import allows

pytestmark = pytest.mark.slow  # out of the fast gate; runs in CI only on a nightly or a
# `full_suite=true` dispatch — see docs/runbook.md and tests_e2e/test_ci_workflow.py

GOLDEN_SEEDS = (41, 7, 2026)
GEN_CASES = [(s, v) for s in ("small", "medium") for v in GOLDEN_SEEDS]


def _hard_violations(payload, result):
    payload = normalize_request(payload)  # samples carry string-day windows; gen passes through
    sessions = {s["id"]: s for s in payload["sessions"]}
    rooms = {r["id"]: r for r in payload["rooms"]}
    busy, problems = {}, []
    for a in result["assignments"]:
        s, r = sessions[a["session_id"]], rooms[a["room_id"]]
        st, en = to_minutes(a["start"]), to_minutes(a["end"])
        if st >= en or not 0 <= a["day"] <= 6:
            problems.append(("grid", a["session_id"]))
        if s.get("required_room_type") and r["type"] != s.get("required_room_type"):
            problems.append(("room_type", a["session_id"]))
        if r["capacity"] < capacity_needed(s):
            problems.append(("capacity", a["session_id"]))
        if not allows(r["windows"], a["day"], st, en, s.get("windows_group")):
            problems.append(("window", a["session_id"]))
        res = [("room", a["room_id"])]
        if s.get("teacher_id"):
            res.append(("teacher", s["teacher_id"]))
        res += [("section", x) for x in s["section_ids"]]
        for kind, key in res:
            for os_, oe_ in busy.get((kind, key, a["day"]), ()):
                if overlaps(st, en, os_, oe_):
                    problems.append((f"{kind}_clash", a["session_id"]))
            busy.setdefault((kind, key, a["day"]), []).append((st, en))
    return problems


def _dualrun(label, payload):
    t0 = time.perf_counter()
    h = solve_current(payload)
    th = time.perf_counter() - t0
    t0 = time.perf_counter()
    c = solve_current(payload, engine="cpsat")
    tc = time.perf_counter() - t0
    assert _hard_violations(payload, h) == [], label
    assert _hard_violations(payload, c) == [], label
    print(f"{label} H placed={len(h['assignments'])} conf={len(h['conflicts'])} "
          f"score={h['score']} wall={th:.1f}s | C placed={len(c['assignments'])} "
          f"conf={len(c['conflicts'])} score={c['score']} wall={tc:.1f}s")


@pytest.mark.parametrize("name", list(SAMPLES))
def test_samples_dualrun_clean(name):
    _dualrun(f"sample:{name}", load_request(name))


@pytest.mark.parametrize("size,seed", GEN_CASES)
def test_generated_dualrun_clean(size, seed):
    _dualrun(f"gen:{size}:{seed}", instance(seed, size))


@pytest.mark.skipif(
    os.environ.get("SCHED_MATRIX_LARGE") != "1",
    reason="large instance is env-gated: run with SCHED_MATRIX_LARGE=1",
)
def test_large_dualrun_clean():
    _dualrun("gen:large:41", instance(41, "large"))

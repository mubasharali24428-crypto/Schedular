"""A2 S11-P09 (E0) — engine choke-point tests. Run: pytest solver/ -q"""
from __future__ import annotations

import pytest

from solver import gen
from solver.engine import solve_current
from solver.grid import overlaps, to_minutes
from solver.samples import SAMPLES, dump, load_request
from solver.solver import solve
from solver.types import ContractError

pytestmark = pytest.mark.slow  # out of the fast gate; runs in CI only on a nightly or a
# `full_suite=true` dispatch — see docs/runbook.md and tests_e2e/test_ci_workflow.py


def _req() -> dict:
    return gen.instance(seed=41, size="small")


def test_default_resolves_heuristic(monkeypatch):
    monkeypatch.delenv("SCHED_SOLVER_ENGINE", raising=False)
    assert dump(solve_current(_req())) == dump(solve(_req()))


def test_env_override_heuristic(monkeypatch):
    monkeypatch.setenv("SCHED_SOLVER_ENGINE", "heuristic")
    assert dump(solve_current(_req())) == dump(solve(_req()))


def test_unknown_engine_raises(monkeypatch):
    with pytest.raises(ContractError):
        solve_current(_req(), engine="bogus")
    monkeypatch.setenv("SCHED_SOLVER_ENGINE", "bogus")
    with pytest.raises(ContractError):
        solve_current(_req())


def test_heuristic_byte_identical_gen_and_samples():
    assert dump(solve_current(_req(), engine="heuristic")) == dump(solve(_req()))
    for name in SAMPLES:
        req = load_request(name)
        assert dump(solve_current(req, engine="heuristic")) == dump(solve(req)), name


def _small() -> dict:
    req = gen.instance(seed=41, size="small")
    assert len(req["sessions"]) == 20
    return req


def test_cpsat_feasible_shape_and_clean():
    from solver.cpsat_engine import solve_feasibility

    req = _small()
    result = solve_feasibility(req)
    assert set(result) == {"assignments", "conflicts", "score"}
    sessions = {s["id"]: s for s in req["sessions"]}
    rooms = {r["id"] for r in req["rooms"]}
    placed, busy = set(), {}
    for a in result["assignments"]:
        s = sessions[a["session_id"]]
        assert a["room_id"] in rooms
        start, end = to_minutes(a["start"]), to_minutes(a["end"])
        assert start % 30 == 0 and end - start == s["duration_min"]
        keys = [("room", a["room_id"])] + ([("teacher", s["teacher_id"])] if s["teacher_id"] else [])
        for key in keys + [("section", x) for x in s["section_ids"]]:
            for o_s, o_e in busy.setdefault((key, a["day"]), []):
                assert not overlaps(start, end, o_s, o_e), (key, a)
            busy[(key, a["day"])].append((start, end))
        placed.add(a["session_id"])
    codes = {c["session_id"]: c["code"] for c in result["conflicts"]}
    assert set(codes) == set(sessions) - placed and all(v == "unplaced_session" for v in codes.values())


def test_cpsat_deterministic_flag_only(monkeypatch):
    from solver.cpsat_engine import solve_feasibility

    req = _small()
    assert dump(solve_feasibility(req)) == dump(solve_feasibility(req))
    monkeypatch.setenv("SCHED_SOLVER_ENGINE", "cpsat")
    assert dump(solve_current(req)) == dump(solve_feasibility(req))


# --- S11-P11 (E2): full-model parity (appended; tight) ---
def _assert_hard_clean(req: dict, res: dict) -> None:
    """Independent scan: overlaps, capacity(+10% merged), type, windows, grid, splits."""
    from solver.solver import CONFLICT_CODES
    from solver.types import CAPACITY_BUFFER_PERCENT, normalize_request, resources
    from solver.windows import allows as _allows

    payload = normalize_request(req)
    sessions = {s["id"]: s for s in payload["sessions"]}
    rooms = {r["id"]: r for r in payload["rooms"]}
    assert set(res) == {"assignments", "conflicts", "score"}
    busy, days_seen = {}, {}
    for a in res["assignments"]:
        s, r = sessions[a["session_id"]], rooms[a["room_id"]]
        st, en = to_minutes(a["start"]), to_minutes(a["end"])
        assert 0 <= a["day"] <= 6
        assert 8 * 60 <= st < en <= 18 * 60 and st % 30 == 0
        durs = [p["duration_min"] for p in s["parts"]] if s["parts"] else [s["duration_min"]]
        assert en - st in durs
        need = s["combined_strength"]
        if s["is_merged"]:
            need += -(-(need * CAPACITY_BUFFER_PERCENT) // 100)
        assert r["capacity"] >= need
        assert not s["required_room_type"] or r["type"] == s["required_room_type"]
        assert _allows(r["windows"], a["day"], st, en, s["windows_group"])
        for kind, key in resources(s, a["room_id"]):
            for o_s, o_e in busy.setdefault((kind, key, a["day"]), []):
                assert not overlaps(st, en, o_s, o_e), (kind, key, a)
            busy[(kind, key, a["day"])].append((st, en))
        days_seen.setdefault(a["session_id"], []).append(a["day"])
    for sid, ds in days_seen.items():
        if sessions[sid]["parts"]:
            assert len(ds) == len(sessions[sid]["parts"]) and len(set(ds)) == len(ds)
    assert set(c["code"] for c in res["conflicts"]) <= set(CONFLICT_CODES)


def test_cpsat_full_model_hard_clean_small():
    from solver.cpsat_engine import solve_feasibility

    _assert_hard_clean(_small(), solve_feasibility(_small()))


def test_cpsat_full_model_deterministic():
    from solver.cpsat_engine import solve_feasibility

    req = _small()
    assert dump(solve_feasibility(req)) == dump(solve_feasibility(req))


def test_heuristic_default_byte_identical():
    req = _small()
    assert dump(solve_current(req)) == dump(solve(req))


def test_cpsat_medium_smoke_not_gated():
    # Smoke only: count recorded, not gated; solver MAX_TIME_S=10 keeps wall <30s cap.
    # Observed 2026-10-01: seed-7 medium places 0/100 (solver UNKNOWN at cap; E1 same).
    from solver.cpsat_engine import solve_feasibility

    req = gen.instance(seed=7, size="medium")
    _assert_hard_clean(req, solve_feasibility(req))

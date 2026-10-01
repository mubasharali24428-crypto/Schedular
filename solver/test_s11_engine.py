"""A2 S11-P09 (E0) — engine choke-point tests. Run: pytest solver/ -q"""
from __future__ import annotations

import pytest

from solver import gen
from solver.engine import solve_current
from solver.grid import overlaps, to_minutes
from solver.samples import SAMPLES, dump, load_request
from solver.solver import solve
from solver.types import ContractError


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

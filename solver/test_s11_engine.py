"""A2 S11-P09 (E0) — engine choke-point tests. Run: pytest solver/ -q"""
from __future__ import annotations

import pytest

from solver import gen
from solver.engine import solve_current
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


def test_cpsat_raises_not_ready(monkeypatch):
    with pytest.raises(NotImplementedError):
        solve_current(_req(), engine="cpsat")
    monkeypatch.setenv("SCHED_SOLVER_ENGINE", "cpsat")
    with pytest.raises(NotImplementedError):
        solve_current(_req())

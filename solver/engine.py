"""A2 S11-P09 (E0) — solver engine choke point (pure dicts, no Django)."""
from __future__ import annotations

import os

from solver.solver import solve
from solver.types import ContractError

DEFAULT_ENGINE = "heuristic"
ENGINES = ("heuristic", "cpsat")


def _resolve(engine: str | None) -> str:
    name = engine if engine is not None else os.environ.get("SCHED_SOLVER_ENGINE", DEFAULT_ENGINE)
    if name not in ENGINES:
        raise ContractError("SolverEngine", [f"engine {name!r} must be one of {ENGINES}"])
    return name


def solve_current(request: dict, engine: str | None = None) -> dict:
    """Solve via the selected engine; cpsat is feasibility-only (E1, explicit opt-in)."""
    if _resolve(engine) == "heuristic":
        return solve(request)
    from solver.cpsat_engine import solve_feasibility

    return solve_feasibility(request)

"""A2 solver package — pure dicts in, pure dicts out. No Django, no ORM."""

from solver.explain import explain
from solver.solver import CONFLICT_CODES, CONTRACT_VERSION, SOLVED_SESSION, solve
from solver.types import ContractError

__all__ = ["CONFLICT_CODES", "CONTRACT_VERSION", "SOLVED_SESSION", "ContractError", "explain", "solve"]

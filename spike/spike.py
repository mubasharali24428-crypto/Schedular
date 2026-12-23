# THROWAWAY spike: does a frozen build import OR-Tools and solve the mock data?
import sys
from ortools.sat.python import cp_model  # noqa: F401
from solver import samples
from solver.engine import solve_current

print("frozen:", getattr(sys, "frozen", False))
drift = samples.drift()
print("heuristic drift:", drift)
for name in samples.SAMPLES:
    for engine in ("heuristic", "cpsat"):
        r = solve_current(samples.load_request(name), engine=engine)
        print(name, engine, {k: (len(v) if isinstance(v, list) else v) for k, v in r.items() if not isinstance(v, dict)})
assert not drift, drift

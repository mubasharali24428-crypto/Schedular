# ISSUE-9 — CP-SAT swap vs. keep the heuristic (recommendation for the owner ruling)

**Status:** RATIFIED 2026-09-29 — keep heuristic for pilot, CP-SAT behind the written trigger.
**Where it comes from:** the locked stack says OR-Tools CP-SAT; the shipped solver is a
deterministic constructive heuristic pinned by frozen goldens (`solver/test_s10_goldens.py`).
Closed in `docs/risk_log.md` item 2 and the last box of `docs/go_nogo_checklist.md`.

## What the heuristic does today

- Deterministic constructive placement: hard rules first (teacher/section/room overlap,
  capacity + 10% merge buffer, room type, lab windows), soft costs second (home-dept
  preference, idle gaps), bounded 3-pass polish, same-day repair for teacher change requests.
- Frozen contract `solve(request) -> {assignments, conflicts, score}`; payload drift raises
  before placement. 169 tests green, including the hard/soft matrices and goldens.
- Deterministic by construction: same input → same output, so goldens never drift on their own.

## What CP-SAT would buy

| Dimension | Heuristic now | CP-SAT swap |
|---|---|---|
| Optimality | Greedy + local polish; can miss the global optimum on dense weeks | Proven-optimal or proven-infeasible within a time budget |
| Hard-infeasible diagnosis | "first blocker" reason code per unplaced session | Full irreducible set of conflicting constraints (harder diagnosis, better) |
| Soft optimization | Fixed cost function, strict-improvement polish only | True multi-objective optimization of the same cost model |
| Determinism | Guaranteed (total order, no ties move) | Needs an explicit tie-break/seed policy or goldens become unstable |
| New dependency | None | `ortools` (large wheel; A0 sign-off required per operating rule 6) |
| Effort | — | New `solver/cpsat_engine.py` behind the same `solve()` signature, golden regeneration, matrix re-run; est. 2–4 sessions |
| Risk | Known, pinned | Solver-behavior change mid-pilot; every golden re-baselined at once |

## Recommendation: KEEP the heuristic for the pilot; schedule CP-SAT as S11-W1 behind a trigger

1. The pilot's data is MOCK. Optimizing placement quality before the official lab
   timings exist optimizes against invented constraints.
2. Scale fits. The current scope is one department's weekly grid; the heuristic places
   it in milliseconds. CP-SAT earns its complexity at multi-department/university scale
   or when soft-cost quality demonstrably matters (teacher gap complaints).
3. Determinism is a product feature here. Admins compare draft vs published; reproducible
   output makes diffs meaningful. CP-SAT needs a deliberate determinism policy first.

**Trigger to revisit (write it down, don't rely on memory):** adopt CP-SAT when any of —
- a real department-week is first proven **infeasible** by the heuristic where a feasible
  timetable exists (admin confirms), or
- scope expands beyond one department per grid, or
- soft-cost complaints (gaps/home-dept) survive two consecutive pilot weeks.

**If the trigger fires:** build `cpsat_engine.py` behind the frozen `solve()` signature,
regenerate goldens in the same session, run the hard + soft matrices against both engines,
and only then flip the import. Never a silent engine change (risk_log item 2's own rule).

## One-line ruling for the owner

> [x] Keep heuristic for pilot, CP-SAT behind the written trigger (**RATIFIED 2026-09-29**)
> [ ] Swap to CP-SAT now (2–4 sessions + golden regeneration + new dependency sign-off)

# S11-E (CP-SAT engine path) — trigger status report

> Rule: S11-E must not start or be marked complete until the ISSUE-9 trigger is
> active. Sources: `docs/issue9_cp_sat_recommendation.md` (RATIFIED 2026-09-29),
> `docs/s11_upgrade_spec.md` §3 + §7 (E4 NO-FLIP, A0-stamped 2026-10-01).
> Status re-checked **2026-10-17**.

## Trigger definition (any ONE activates it)

1. A real department-week is proven **infeasible** by the heuristic where a feasible
   timetable exists (admin confirms).
2. Scope expands beyond one department per grid.
3. Soft-cost complaints (gaps / home-dept) survive two consecutive pilot weeks.

## Status: **UNFIRED**

Evidence (all verifiable today):

- No real department exists yet — P96 is blocked on human inputs (department, official
  timings, ERP contact; `docs/next_100_sessions.md` Phase 11). Only MOCK fixtures have
  ever been solved.
- Zero pilot weeks have run, so "two consecutive weeks of complaints" cannot yet exist,
  and no real week has ever been tested for feasibility.
- Pilot scope remains one department per grid (`docs/go_nogo_v2.md` gate 1).
- E3 dual-run (2026-10-01) recorded cpsat soft regression and medium 0/100 under the
  10s cap (`docs/dualrun_e3_report.md`) — a flip today would fail its own gates.

## Already prepared (agent-doable work done — nothing more to build before activation)

| piece | where | state |
|---|---|---|
| engine choke point | `solver/engine.py::solve_current` | live, default `heuristic`, unknown engine → `ContractError` (never a silent fallback) |
| CP-SAT feasibility + full model | `solver/cpsat_engine.py` (E1/E2) | behind the flag, explicit opt-in only |
| determinism policy | D3 in `docs/s11_upgrade_spec.md` §0 | 1 worker + fixed seed + tie-break, implemented + documented |
| dual-run harness | `tests_e2e/test_dualrun_matrix.py` | runnable on demand, report-only |
| E3 report | `docs/dualrun_e3_report.md` | recorded |
| dependency | `ortools>=9.12,<10` | pinned in `requirements.txt` |

## Activation procedure (only after the trigger fires, owner-approved session)

1. Re-run the E3 matrix **first** (spec §7 requires it — a stale verdict must not gate
   the flip) on the trigger instance: `pytest tests_e2e/test_dualrun_matrix.py -q`.
2. If cpsat holds up on the trigger instance: A0-stamped E4 flip session — change the
   `solve_current` default, regenerate goldens in the same commit, record the verdict in
   `docs/s11_upgrade_spec.md` §7.
3. Regression sweep after the flip:

```sh
pytest solver/ -q
pytest tests_e2e/test_dualrun_matrix.py tests_e2e/test_generated_matrix.py -q
pytest tests_e2e/test_bench_harness.py -q
```

## Non-triggers (recorded so they are not mistaken for the trigger)

- A performance-only complaint (solves are milliseconds; `docs/capacity_sizing.md`).
- A session that is genuinely infeasible (capacity/windows) — the heuristic says so
  honestly; that is not "proven infeasible where a feasible timetable exists".
- "CP-SAT is in the locked stack" or "ortools is installed" — availability is not a
  trigger (P65/postgres-style NO-FLIP discipline).

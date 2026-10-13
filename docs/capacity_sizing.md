# Capacity sizing (P78, A0-stamped) — **Phase 8 exits**

> Measured 2026-10-02 on this machine (heuristic default, seed 41, in-process).
> Numbers are walls for one `solve()`; real-box WSGI adds overhead — re-measure
> on the box before promising anything bigger than the last measured row.

## Measured solver scaling

| deployment | sessions | rooms | placed | conflicts | wall |
|---|---|---|---|---|---|
| 1-dept pilot (gen small) | 20 | 5 | 20 | 0 | 0.05s |
| 3-dept pilot (gen medium) | 100 | 25 | 100 | 0 | 2.2s |
| 5-dept college (gen large) | 300 | 80 | 300 | 0 | 23s |

Growth is superlinear (~10x wall per 3x sessions past 100). Past 300 sessions
is **unmeasured** — do not promise it; measure first (bench harness exists).

## Sizing rulings

- **Pilot (1–3 depts, ≤100 sessions)**: publish solves interactively (<3s).
  Page p95 3.35ms (P76). SQLite + single box is plenty.
- **College (5 depts, ~300 sessions)**: publish takes ~23s. Tolerable for an
  operator-clicked publish; not per-request work. No code change needed today.
- **Beyond 300 sessions**: trigger a new measurement before committing.
  Known levers if it hurts: CP-SAT engine path (flag-gated, P09–P13) or
  per-department scoped solves (P24/P30 mechanism already exists).
- **DB rows**: one `Assignment` row per placed block (~300 rows/college-term).
  SQLite is comfortable into the hundreds of thousands; backups are single-file
  copies taken through the online backup API (`scripts/backup.sh`), so they stay
  one file per snapshot.
- **Container timeout**: gunicorn's worker timeout must exceed the 23s publish
  wall. The shipped image uses `--timeout 120`; the previous command had none and
  fell back to the 30s default, which kills the worker mid-solve past ~300
  sessions. Any future port of this image must keep that flag.

## Stamp

A0, 2026-10-02: Phase 8 exit gate (load test at pilot scale) is met — P73
(300 mixed GETs, 0×500s) + P74 (index seeks) + P75 (query budgets) + P76
(trigger unfired) + P77 (bench guard in CI) + this sizing. **Phase 8 exits.**

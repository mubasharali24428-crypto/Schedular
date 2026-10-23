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
| beyond college (gen large shape, scaled) | 450 | 120 | 450 | 0 | 72s |
| beyond college | 600 | 160 | 600 | 0 | 141s |
| beyond college | 900 | 240 | 900 | 0 | 333s |

Growth is superlinear (~10x wall per 3x sessions past 100; roughly n^2.1–2.8 over
300→900). The 450/600/900 rows were measured 2026-10-23: same machine, one run each,
seed 41, `solver/gen.py` `large` ratios (teachers 0.4/session, rooms 0.27/session, 5 depts)
scaled up, in-process. Treat them as order-of-magnitude, not a promise — generated
load is deliberately light and a real week with tighter windows will differ.
Past 900 sessions is **unmeasured**.

## Sizing rulings

- **Pilot (1–3 depts, ≤100 sessions)**: publish solves interactively (<3s).
  Page p95 3.35ms (P76). SQLite + single box is plenty.
- **College (5 depts, ~300 sessions)**: publish takes ~23s. Tolerable for an
  operator-clicked publish; not per-request work. No code change needed today.
- **Beyond 300 sessions**: a whole-university single solve is not interactive —
  450 ≈ 1 min, 600 ≈ 2.5 min, 900 ≈ 5.5 min. Do not solve that scale as one
  request. Known levers: per-department scoped solves (P24/P30 mechanism already
  exists — the first thing to reach for) or the CP-SAT engine path (flag-gated,
  P09–P13; E3 showed it is not a speed win today).
- **DB rows**: one `Assignment` row per placed block (~300 rows/college-term).
  SQLite is comfortable into the hundreds of thousands; backups are single-file
  copies taken through the online backup API (`scripts/backup.sh`), so they stay
  one file per snapshot.
- **Container timeout**: gunicorn's worker timeout must exceed the 23s publish
  wall. The shipped image uses `--timeout 120`; the previous command had none and
  fell back to the 30s default, which kills the worker mid-solve past ~300
  sessions. Any future port of this image must keep that flag. **120s is itself
  crossed at ~600 sessions (141s measured)** and `--graceful-timeout 60` is below
  the 450-session wall (72s): a publish solve past ~450 sessions needs a larger
  `--timeout`/`--graceful-timeout` or per-department scoped solves — not changed
  here (nobody is near that scale; this is the number to act on when someone is).

## Stamp

A0, 2026-10-02: Phase 8 exit gate (load test at pilot scale) is met — P73
(300 mixed GETs, 0×500s) + P74 (index seeks) + P75 (query budgets) + P76
(trigger unfired) + P77 (bench guard in CI) + this sizing. **Phase 8 exits.**

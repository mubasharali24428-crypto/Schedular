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
- **Beyond 300 sessions**: publish re-solves the **whole database** (not just the
  version's department), so one publish is one solve of everything loaded —
  450 ≈ 1 min, 600 ≈ 2.5 min, 900 ≈ 5.5 min. Not interactive, but it completes
  and the container now lets it (next bullet). **Per-department solves are not a
  drop-in lever**: `solver.scope.for_department` filters sessions only — every
  room is kept and other departments' placements are invisible — so solving the
  departments separately and merging gave ~40 room and ~17 teacher double-bookings
  on the 3-dept `medium` instance (seeds 41/7/99, tested 2026-10-23; the whole-DB
  solve: 0/0) and placed cross-department merged sessions twice. A scoped publish
  needs the other departments' placements fed in as fixed busy slots — a solver
  contract change (risk log 7c), backlog. The other lever is the CP-SAT path
  (flag-gated, P09–P13; E3 showed it is not a speed win today).
- **DB rows**: one `Assignment` row per placed block (~300 rows/college-term).
  SQLite is comfortable into the hundreds of thousands; backups are single-file
  copies taken through the online backup API (`scripts/backup.sh`), so they stay
  one file per snapshot.
- **Container timeouts** (corrected 2026-10-23, all tested with gunicorn 23.0.0 and
  the real solver): under the shipped `gthread` worker class `--timeout` does **not**
  bound a solve — the worker keeps heartbeating while request threads run (the real
  300-session solve with `--timeout 8` returned 200 after 23s; the same app on the
  `sync` class was killed at 8s). The limit that matters is `--graceful-timeout`: how
  long a SIGTERM (deploy, restart, rollback) waits for an in-flight publish before
  SIGKILL. At the old 60s a 450-session publish (72s) was cut off 60s after SIGTERM
  and the client got nothing; at **600s** it completed (200, 450 placed) and the master
  exited 0. 600s covers the 900-session wall (333s) on a host ~1.75× slower than the dev
  box (the CI runner is 1.25–1.76×). `docker-compose.yml` `stop_grace_period` (630s)
  must stay above it — docker's 10s default would SIGKILL first (pinned by
  `tests_e2e/test_gunicorn_timeouts.py`) — and a bare-metal unit needs `TimeoutStopSec`
  ≥ 630. Cost: a restart with a publish in flight can now wait up to 10 minutes;
  idle workers exit immediately. Not verified here: a real `docker compose stop`
  (no image was built) and a reverse proxy in front (its own read timeout applies).

## Stamp

A0, 2026-10-02: Phase 8 exit gate (load test at pilot scale) is met — P73
(300 mixed GETs, 0×500s) + P74 (index seeks) + P75 (query budgets) + P76
(trigger unfired) + P77 (bench guard in CI) + this sizing. **Phase 8 exits.**

# Ops runbook v2 (P91, refreshes the pilot runbook) — 2026-10-02

Rule: this file holds commands; concepts live in the linked doc (one source
of truth — never copy procedures here).

## Install

```
pip install -r requirements.txt        # requirements-lock.txt is the pinned form
python manage.py check
python manage.py migrate && python manage.py seed_mock   # MOCK fixtures only
```

## Configure (staging/prod)

Write `.env` on the box (never in repo): `DJANGO_SECRET_KEY` (≥32 chars),
`DJANGO_DEBUG=0`, `DJANGO_ALLOWED_HOSTS`, `SCHED_API_TOKEN`,
`SCHED_WEBHOOK_SECRET` + URL. Full inventory: `docs/secrets.md`,
`.env.example` is the template. Staging recipe: `docs/deploy_staging.md`.

## Deploy

`scripts/deploy.sh` — preflight (and export `.env`) → verified backup via
`scripts/backup.sh` → pull → migrate → **restart** (`APP_RESTART_CMD`, required, e.g.
`APP_RESTART_CMD="sudo systemctl restart scheduler" scripts/deploy.sh`) → smoke on
port **8001**: `/healthz/` and `/readyz/` 200, `/publish/` 302 (gate on), and `/healthz/`
reports the commit just checked out (proves the restart took). It refuses to continue if
the backup or its integrity check fails. MOCK data is seeded only with `--seed-mock`
(demo/staging DBs). Dry-run any env change first with `scripts/deploy.sh --check` —
read-only: config, repo-drift and database checks, nothing is touched.

### SIGTERM drill (run 2026-10-14: PASS)

`--graceful-timeout` is 600 s (was 60, was 30; a 300-session publish takes ~23 s, 900 sessions ~333 s —
`docs/capacity_sizing.md`). To prove it: on a
box with a seeded 300-session DB start gunicorn as in the Dockerfile, POST a publish, send
SIGTERM to the master mid-request. Pass = the publish returns 200 and the process exits 0
within the timeout. Record the date and result here.

**Result 2026-10-14:** scratch SQLite DB with the seed-41 `large` instance (300 sessions, 80 rooms), gunicorn
exactly as the Dockerfile CMD (3 gthread workers; TLS redirect off, login gate off for the drill). SIGTERM at +4 s
of `POST /publish/<pk>/`: the request completed (HTTP 204, 23.1 s), the version is `published` with 300
assignments, the master exited 0 19.3 s after SIGTERM (idle workers left at once). The success code is 204, not
200 (HX-Redirect). Margin: 60 s timeout vs 23 s publish; the old 30 s would also have passed at this size.
Not covered: a real reverse proxy in front, and sizes past 300 sessions.

**Addendum 2026-10-23** (gunicorn 23.0.0, the real solver, `gthread` × 4 threads, other flags as the Dockerfile):
450-session solve, SIGTERM at +4 s. `--graceful-timeout 60`: the publish was cut off 60 s after SIGTERM (client got
no response; master exit 0). `--graceful-timeout 600`: HTTP 200, 450 placed, master exit 0 at 71 s after SIGTERM.
Whatever stops the process has its own clock: `docker compose` waits `stop_grace_period` (now 630 s; docker's default
is 10 s) and a bare-metal unit waits `TimeoutStopSec` — set it ≥ 630 or the longer gunicorn window is never reached.

## Verify

- Locally, the fast gate (excludes the 100 `slow` solver tests, ~3 min):
  `scripts/test_fast.sh`. The interpreter is resolved, not assumed
  (`scripts/sched_python.sh`); when `python` is not the one with Django installed:
  `SCHED_PYTHON=/path/to/python scripts/test_fast.sh`.
- Everything, including the slow matrix (matrix expansion, dual-engine, goldens,
  properties, profiling — ~9 min):
  `gh workflow run CI --ref <branch> -f full_suite=true`
- A nightly run (`schedule`) always checks out the **default branch**, so a nightly
  green proves `main` only. `full_suite=true` on a `--ref` is the only way to prove
  the slow matrix on a feature branch. This exists because the workflow used to select
  the marker with `${{ github.event_name == 'schedule' && '' || '-m "not slow"' }}`:
  an empty string is falsy in Actions expressions, so the fallback always won and no CI
  run in history ever executed the slow tests. Pinned by `tests_e2e/test_ci_workflow.py`.

## Operate

- Publish: `/publish/` draft → publish (supersedes, never deletes).
  Bad publish → re-publish the archived version (parity proven, P87).
  Once the term's first snapshot is live, each department can be refreshed on
  its own with **Publish dept only**: that solve places just that department's
  sessions and treats every other department's live rows as fixed busy slots,
  so rooms shared across faculties stay collision-free. The action refuses
  rather than double-books (a clash with a live snapshot fails validation).
- Repair: `/reschedule/` preview → apply (new draft) → publish.
- Exports read the published snapshot (`/export/` CSV/ICS/PDF).
- Teachers: request queue + signed ICS (`docs/teacher_quickstart.md`).
- Backups/retention: `scripts/backup.sh` (7 daily + 4 weekly, verified,
  optional off-box push) + audit purge one-liner (see §16 of v1 below).

## Upgrade

1. `scripts/deploy.sh` on staging first; run the P88 pre-release gates
   (`docs/release_checklist_v2.md`).
2. Migration rehearsal already pins the path (`test_migration_rehearsal.py`).
3. Same script on prod. Watch the bench CI artifact for solver drift (P77).

## Rollback

- Code/DB: `scripts/rollback.sh` (integrity-checks the backup, preserves current
  state via `backup.sh`, restores, smokes probes, tells you to restart the
  server). Honest RPO/RTO table — including the unbounded lost-box RPO until
  `BACKUP_REMOTE` is set: `docs/dr_runbook.md`.
- Publish: re-publish archived version. Scenarios table: `docs/dr_runbook.md`.

## V1 pilot steps (kept, still valid)

Import rehearsal, OFFICIAL timings drill, dept-week rehearsal, shadow compare:
steps 10–16 of the v1 runbook, preserved in git history (`git show
phase-7:docs/runbook.md`). Re-add here only when the next pilot needs them.

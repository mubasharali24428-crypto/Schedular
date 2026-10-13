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
(demo/staging DBs).

### SIGTERM drill (not yet run)

`--graceful-timeout` is 60 s (was 30; a 300-session publish takes ~23 s). To prove it: on a
box with a seeded 300-session DB start gunicorn as in the Dockerfile, POST a publish, send
SIGTERM to the master mid-request. Pass = the publish returns 200 and the process exits 0
within the timeout. Record the date and result here.

## Operate

- Publish: `/publish/` draft → publish (supersedes, never deletes).
  Bad publish → re-publish the archived version (parity proven, P87).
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

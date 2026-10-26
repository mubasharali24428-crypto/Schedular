# Postgres trigger (P65, A1+A5 — 2026-10-02; readiness closed by Phase 7 — 2026-10-25)

> Status: **UNFIRED** — production stays SQLite until a trigger below fires.
> What changed in Phase 7: every *readiness* blocker the old note listed is
> gone. The engine choice is now purely operational — flip `DATABASE_URL` when
> a trigger fires; nothing needs building first:
>
> - `DATABASE_URL` override is live in `config/settings.py` (real row locks,
>   publish race guarded by `pg_advisory_xact_lock` — prove with
>   `manage.py pg_race_check` on Postgres);
> - backups: `scripts/backup_pg.sh` (pg_dump -Fc + restore-verify, same
>   retention/off-box/manifest contract) — `docs/backups.md`;
> - the full test suite passes on Postgres (2026-10-25: 1781 passed / 14
>   skipped — skips are SQLite-only drills); `docs/dr_runbook.md` §4a;
> - `scripts/deploy.sh` picks the right backup script per engine.
>
> Mirrors the ISSUE-9 pattern (`s11_upgrade_spec` §7): trigger doc FIRST,
> rehearsal on a copy ONLY after it fires. No pilot running, no scale pain today.

Current: `config/settings.py:121-139` —
`DATABASES` is now driven by `DATABASE_URL` (via `dj-database-url`). Default remains
local SQLite with WAL mode (`PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000; PRAGMA synchronous=NORMAL;`).

## Why SQLite stays

Single-box pilot, zero ops burden, one file to back up; stock SQLite
handles one writer + many readers (WAL mode available later if reads press) — enough until the trigger fires.

## Trigger — ANY ONE fires it

1. Two consecutive pilot terms with >5000 `Assignment` rows on the
   published version. Measure per term (real pilot data only, never gen/bench):
   `python manage.py shell -c "from scheduler.models import TimetableVersion;
   from scheduler.models_assignments import Assignment;
   v=TimetableVersion.objects.get(semester='<TERM>',department='<DEPT>',state='published');
   print(Assignment.objects.filter(version=v).count())"`
   Fires when the count is >5000 for two consecutive TERMs.
2. A second concurrent writer *process* (not thread) serving traffic.
   Measure: `pgrep -af "gunicorn|uvicorn|manage.py runserver"` shows ≥2
   distinct writer PIDs. Threads/workers inside one process do NOT count.
3. A hosted-postgres requirement from the institution. Measure: no command —
   a written requirement (email/contract/ticket) naming the hosted instance,
   link + date recorded in the risk log. No document = unfired.

## Rehearsal plan (ONLY after the trigger fires) — now simplified to 3 steps

1. Set `DATABASE_URL=postgres://...` and run `python manage.py migrate`
2. Run the full test suite: `pytest tests_e2e/ solver/ ai/ scheduler/ -q`
3. Verify all tests pass — done

## Explicit NON-triggers

Never migrate for "best practice"/blog advice, for benchmarks or synthetic
(gen/bench) data, or pre-pilot. No pilot running = no fire. (P66 owns backups.)

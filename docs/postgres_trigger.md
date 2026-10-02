# Postgres trigger (P65, A1+A5 — 2026-10-02)

> Status: UNFIRED — SQLite stays until ANY ONE condition below fires.
> Mirrors the ISSUE-9 pattern (`s11_upgrade_spec` §7): trigger doc FIRST,
> rehearsal on a copy ONLY after it fires. No pilot running, no scale pain today.

Current: `config/settings.py:115` —
`DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3",
"NAME": BASE_DIR / "db.sqlite3"}}` (single file; runbook: file-backed DB).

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

## Rehearsal plan (ONLY after the trigger fires)

1. Leave `db.sqlite3` untouched (read-only source); copy first:
   `cp db.sqlite3 /tmp/db.sqlite3.pre-p65`.
2. Fresh empty postgres: `createdb sched_rehearsal` (postgres ≥14).
3. Point a COPY of the tree (never this checkout) at postgres via a local
   DATABASES override; run `python manage.py migrate` there.
4. Dump from SQLite, load into the copy:
   `python manage.py dumpdata --natural-foreign --natural-primary -o /tmp/pilot.json`
   then on the copy `python manage.py loaddata /tmp/pilot.json`.
5. Full suite green on the copy:
   `pytest tests_e2e/ solver/ ai/ scheduler/ -q`.
6. Row-count parity per table on both DBs (e.g. the step-1 shell count);
   every table equal, or the rehearsal fails.
7. ROLLBACK = delete the override, Django points back at SQLite. No data
   loss possible — the SQLite file is never written by the rehearsal.

## Explicit NON-triggers

Never migrate for "best practice"/blog advice, for benchmarks or synthetic
(gen/bench) data, or pre-pilot. No pilot running = no fire. (P66 owns backups.)

# Backups + restore drill (P66, A5 — 2026-10-02)

> `db.sqlite3` is gitignored (see `.gitignore`) — backups live OUTSIDE the repo (e.g. `~/sched-backups/`).

## SQLite hot-copy (current path — trigger UNFIRED, see `docs/postgres_trigger.md`)

- Backup: `cp db.sqlite3 ~/sched-backups/db.$(date +%F).sqlite3` (quiescent DB only — no writers running).
- Restore: `cp ~/sched-backups/db.<DATE>.sqlite3 db.sqlite3` (stop the server first), then `python manage.py check`.
- Drill: `pytest tests_e2e/test_backup_drill.py -q` (copies the live DB read-only, restores over a tmp file, asserts row-count parity).

## pg_dump path (post-trigger only)

Only after the postgres trigger fires (`docs/postgres_trigger.md`): `pg_dump -Fc sched > ~/sched-backups/sched.<DATE>.dump`, restore with `pg_restore -d sched`. Do NOT install postgres before the trigger.

## Retention

Keep the last 7 daily copies, prune older: `ls -t ~/sched-backups/db.*.sqlite3 | tail -n +8 | xargs rm -f`.

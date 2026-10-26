# Backups + restore (P66/P72, fix #58 — 2026-10-03)

> `db.sqlite3` is gitignored. Backups live in `backups/` on the box, and — once
> `BACKUP_REMOTE` is configured — on a second machine. Nothing is hot-copied.

## One command

```
scripts/backup.sh            # called for you by scripts/deploy.sh, before any change
```

It prints a manifest (source, destination, size, method, integrity result,
off-box status, timestamp) and also writes it to `backups/LAST_BACKUP.txt`.
Exit codes: `0` ok or skipped (no source db) · `1` backup/verify failed ·
`2` bad config · `3` `BACKUP_REQUIRE_REMOTE=1` and no off-box copy happened.

## Why it is not `cp db.sqlite3`

A plain `cp` of a live database copies the main file only. SQLite keeps
recently-committed pages in `db.sqlite3-wal` until a checkpoint, so a copy
taken while the server is running can be missing the last transactions, or fail
to open entirely. `scripts/backup.sh` uses SQLite's **online backup API**:

- `sqlite3 "file:db.sqlite3?mode=ro" ".backup '<dest>'"` when the `sqlite3` CLI
  is present (the box has 3.51.2);
- otherwise an inline `python3 -c` using `sqlite3.Connection.backup()` — stdlib
  only, no extra dependency.

Both copy page-by-page through the pager, so the result is consistent **with a
writer running**, and both open the source **read-only**: a backup never mutates
the database it is protecting.

## Verification

Every run executes `PRAGMA integrity_check` against the new file before calling
it a backup. Anything other than `ok` deletes the file and exits `1` (so
`deploy.sh` stops before it migrates). A backup that is not verified is not a
backup. If the backup step itself fails, the partial file is deleted too —
otherwise `rollback.sh` would happily restore half a database.

`scripts/rollback.sh` runs the same check on the backup it is about to use and
**refuses** to overwrite `db.sqlite3` when it is not `ok`.

## Retention

| env | default | meaning |
|---|---|---|
| `BACKUP_KEEP_DAILY` | `7` | newest backup of each of the newest 7 distinct days |
| `BACKUP_KEEP_WEEKLY` | `4` | then the newest backup of each of the newest 4 weeks |
| `BACKUP_PRUNE` | `1` | `0` disables pruning entirely |

Only files matching this script's own naming scheme (`db.YYYY-MM-DD-HHMMSSZ.sqlite3`)
are ever deleted. Hand-copies and drill fixtures (e.g. `db.good.sqlite3`) are
listed and left alone. Weekly buckets are 7-day blocks derived from the
day-of-year, not ISO weeks: `date`'s `%V`/`%G` are GNU-only and this must run on
macOS. If the date in a filename cannot be parsed, the file is kept — pruning
never deletes something it cannot classify.

## Off-box copy — the open gap (fix #58)

`BACKUP_REMOTE` takes an `rsync`/`scp` destination:

```
BACKUP_REMOTE=ops@offsite:/srv/sched-backups scripts/backup.sh
```

Put it in `.env` (operator-created, gitignored) — `scripts/deploy.sh` exports
`.env`, so every deploy picks it up.

- Unset → the run still succeeds, but it prints a banner, records
  `off_box_copy : SKIPPED — BACKUP_REMOTE is unset` in the manifest, and says
  plainly that the copy exists only on this box. It is not possible to run a
  backup without being told.
- Set → `rsync -az` when available, then `rsync -aznci` must report **zero**
  differences, so a pushed copy is proven byte-identical rather than assumed.
  Without `rsync`, `scp` is used and the manifest says so (no checksum check).
- `BACKUP_REQUIRE_REMOTE=1` turns "no off-box copy" into exit `3`. Wire it into
  cron/CI once a remote exists; until then the honest lost-box RPO is
  **unbounded** (`docs/dr_runbook.md` §1).

Cron entry that closes the gap:

```
17 3 * * *  cd /srv/scheduler && BACKUP_REMOTE=ops@offsite:/srv/sched-backups BACKUP_REQUIRE_REMOTE=1 scripts/backup.sh
```

## Restore

```
scripts/rollback.sh            # restore the newest backups/*.sqlite3
```

It verifies that backup, preserves the current state through `backup.sh` (never
the only copy), restores, re-probes `/healthz/` and `/readyz/`, and tells you to
**restart the server** — SQLite keeps the pre-rollback file handle open, so a
running server keeps serving the old database until it restarts. Override the
probe base with `APP_URL`.

## Drill

```
pytest tests_e2e/test_backup_drill.py -q          # restore parity on a tmp copy
pytest tests_e2e/test_rollback_drill.py -q        # rollback.sh against a scratch server
```

Quarterly procedure + the numbers it must reproduce: `docs/dr_runbook.md`.

## Postgres (Phase 7 — the trigger has fired)

When `DATABASE_URL` points at Postgres, deploy runs the same stages via the
Postgres counterpart:

```
scripts/backup_pg.sh          # called for you by scripts/deploy.sh
```

- **Dump**: `pg_dump --format=custom` — one MVCC snapshot, consistent with
  concurrent writers by construction, read-only against the server. Credentials
  are parsed out of `DATABASE_URL` into `PG*` env vars so the password is never
  in `argv` (`ps`). The file lands as `backups/db.<STAMP>.pgdump`.
- **Verification is stronger than SQLite's**: the dump is `pg_restore`d
  (exit-on-error) into a throwaway **scratch database** on the same server by
  `manage.py verify_backup --backup <file>` — migration history must be
  consistent and at head, and the five probe tables must answer a COUNT — then
  the scratch is dropped. A dump that does not restore is deleted, never kept.
  Exit codes, retention, off-box handling and the manifest format are identical
  to `backup.sh` (the dump suffix is `.pgdump`).
- Scratch databases are named `sched_verify_<random>` and dropped in every exit
  path; two concurrent drills never collide.
- Standalone verification (no new dump taken) works the same way:
  `python manage.py verify_backup --backup backups/db.<STAMP>.pgdump`.

Audit trail: every verification writes `backup_verify` (or `backup_verify_failed`
with the reason) to the audit chain, so the drill is visible in the admin audit
page whether it runs from cron, a deploy, or a hand.

Drill:

```
pytest tests_e2e/test_backup_pg_script.py -q   # usage refusals + full round-trip (needs DATABASE_URL)
```

## pg_dump path (manual, pre-Phase-7 fallback)

Before `scripts/backup_pg.sh` existed the documented path was a manual
`pg_dump -Fc sched > ~/sched-backups/sched.<DATE>.dump` — keep it as the
fallback if the script refuses on an exotic connection string, and verify the
dump with `python manage.py verify_backup --backup <file>`.

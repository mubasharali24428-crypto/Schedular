# DR runbook (P72 — 2026-10-03, RPO/RTO restated against reality; Phase 7 addendum 2026-10-25)

> Single-box deployment — SQLite by default, Postgres once `DATABASE_URL` is set
> (Phase 7 made both first-class). Recovery assets: verified backups in
> `backups/` (`scripts/backup.sh` on SQLite, `scripts/backup_pg.sh` on Postgres —
> keep 7 daily + 4 weekly, called by `scripts/deploy.sh` before any change),
> `scripts/rollback.sh` (SQLite), and the P64 single-box rebuild recipe
> (`docs/deploy_staging.md`).
> **Off-box copies are still not automatic.** Until `BACKUP_REMOTE` is set the
> lost-box RPO is *unbounded*, and this document says so instead of claiming
> otherwise (fix #58; `docs/backups.md`).

## 1. RPO/RTO TARGETS

| target | value | measurement / caveat |
|---|---|---|
| RPO (deploy path) | 0 min — **only** if `scripts/rollback.sh` runs before anything new is published | the pre-deploy snapshot is taken by `scripts/backup.sh` (online backup API + `PRAGMA integrity_check`) at the top of `deploy.sh`. If writes happen after the bad deploy and before the rollback, RPO = the age of that snapshot, i.e. the bad deploy's runtime |
| RTO (bad deploy / lost DB / corrupted) | 15 min | verify backup (`integrity_check`, sub-second on a ~1.2 MB file) + `cp` + restart + probes, per `scripts/rollback.sh`; core timed at 10x margin under RTO in `tests_e2e/test_dr_runbook.py` |
| RTO (lost box) | 1h | rebuild per `docs/deploy_staging.md`, then restore the newest off-box copy |
| RPO (lost box) | **UNBOUNDED while `BACKUP_REMOTE` is unset** — a box failure loses every backup with it | set `BACKUP_REMOTE` (and the cron line in `docs/backups.md`) to make this "age of the last off-box copy". Backups taken only at deploy time also cap this: the newest snapshot is from the last deploy unless a scheduled job runs `backup.sh` |
| RPO (no deploy involved — corruption, bad manual migration) | age of the last backup, i.e. **unbounded without a scheduled `backup.sh`** | run `scripts/backup.sh` from cron/launchd, not only from `deploy.sh` |

"RPO 0" is true for the deploy path only, because the snapshot precedes the
change. It is false for every other failure mode above, and pretending
otherwise is what left this system with a single point of failure.

## 2. Failure scenarios

| scenario | detection | recovery | RPO | RTO |
|---|---|---|---|---|
| bad deploy | smoke probes fail after `deploy.sh` | `scripts/rollback.sh` (integrity-checks the backup, preserves current state via `backup.sh`, restores latest, re-probes, then restart the server) | 0 min if no new publish in between, else the bad deploy's runtime | 15 min |
| lost DB file | server down / `manage.py check` fails | `scripts/rollback.sh` (same path), then `python manage.py check` | 0 min if the loss is the deploy itself, else age of last backup | 15 min |
| lost box | box unreachable | rebuild per `docs/deploy_staging.md`, then restore the newest off-box copy | **unbounded** until `BACKUP_REMOTE` is configured | 1h |
| corrupted data | probe degraded / audit anomalies | restore last known-good backup (`scripts/rollback.sh`) + audit-log review before re-publish | age of last backup | 15 min |

## 3. Drill procedure (quarterly)

1. Copy box state (DB + `backups/`) to a scratch dir — never drill on the live box.
2. Break: pick a scenario from §2 (bad deploy = restore an old snapshot; lost DB = delete the copy; lost box = fresh dir + recipe; corrupted = flip rows).
3. Recover: run the §2 recovery path (`scripts/rollback.sh` on the copy).
4. Verify: probes 200 (`/healthz/`, `/readyz/`) + row parity vs the pre-break copy (`tests_e2e/test_backup_drill.py`, `tests_e2e/test_rollback_drill.py`).
5. Log actuals vs §1 targets (restore time, data loss) in the ops log; a miss = reopen this runbook.
6. Confirm the off-box copy is real: `BACKUP_REMOTE=… scripts/backup.sh` must print
   `PUSHED + checksum-verified`, and a restore from the remote must pass
   `PRAGMA integrity_check`. Until this step has passed once, the lost-box RPO
   above is unbounded, whatever the table says.

## 3a. Drill log

| date | scenario | result |
|------|----------|--------|
| 2026-10-14 | bad deploy / data loss, local only (scratch copy of the repo scripts, seeded dev data) | `backup.sh` took a verified 0600 backup; rooms/sessions/assignments were deleted; `rollback.sh` preserved the broken state, restored, probes 200, row counts back to 4/3/3. Restore time under 1 s at this size. **Not covered:** lost box and off-box restore (step 6, `BACKUP_REMOTE` unset), real data volumes. |
| 2026-10-25 | Postgres drill (Phase 7): `backup_pg.sh` against a live local Postgres 18.4 | pg_dump -Fc + `verify_backup` restore-verify into a scratch DB (createdb → pg_restore exit-on-error → migration-parity → probes → dropdb) passed end-to-end; retention pruned the stale fixture; manifest written. Test: `tests_e2e/test_backup_pg_script.py`. Publish-race proof on the same engine: `manage.py pg_race_check` (one recorder, one idempotent replay, no escaping IntegrityError). **Not covered:** off-box restore on PG, real data volumes, PITR (point-in-time recovery is NOT provided by this path — pg_dump is snapshot-only). |

## 4a. Postgres-specific notes (Phase 7)

- **Rollback differs by engine.** `scripts/rollback.sh` restores a SQLite file
  and is SQLite-only by construction. On Postgres, recovery = create a fresh DB
  (or drop/recreate the target) and `pg_restore -d <db> --clean --if-exists
  <dump>` from the newest verified `backups/db.<STAMP>.pgdump`, then
  `python manage.py migrate` + probes + server restart. The dump itself is
  already proven to restore — that is what `verify_backup` did when it was
  taken.
- **The publish race is guarded, not hoped away**: `pg_advisory_xact_lock`
  (taken first in the publish transaction) + `select_for_update` + the
  conditional unique index. Re-prove after any publish-flow change with
  `DATABASE_URL=postgres://… python manage.py pg_race_check` (SQLite: exits 0
  with a skip note — the lock is a no-op there).
- **The full test suite runs on Postgres** (`DATABASE_URL=… python -m pytest -q`,
  2026-10-25: 1781 passed / 14 skipped — skips are the SQLite-only backup
  drills). Run it on Postgres before any engine-dependent deploy decision.

## 4. Escalation

- Operator role (owner-designated): owns the box, runs drills, owns `BACKUP_REMOTE`.
- Escalate to: project owner (A0) — data loss beyond last backup, lost box, or drill miss.
- Never: destroy the only copy — `scripts/rollback.sh` preserves current state via `backup.sh` before it overwrites anything, and refuses to restore a backup that fails `integrity_check`.

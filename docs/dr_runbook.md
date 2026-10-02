# DR runbook (P72, A5 — 2026-10-02)

> Single-box SQLite deployment. Closes Phase 7. Recovery assets today: on-box
> hot-copy backups in `backups/` (keep-7, taken inside `deploy.sh` BEFORE any
> change), `scripts/rollback.sh`, and the P64 single-box rebuild recipe
> (`docs/deploy_staging.md`). Off-box copies are a HUMAN action — not automated.

## 1. RPO/RTO TARGETS

| target | value | measurement |
|---|---|---|
| RPO (deploy path) | 0 | hot-copy backup taken inside deploy.sh BEFORE any change — worst case = the deploy itself, which is re-runnable |
| RTO (bad deploy / lost DB / corrupted) | 15 min | rollback core = copy latest `backups/*.sqlite3` over `db.sqlite3` + probes, per `scripts/rollback.sh`; core timed in `tests_e2e/test_dr_runbook.py` on a tmp copy |
| RTO (lost box) | 1h | rebuild from `docs/deploy_staging.md` + restore latest backup |
| RPO (lost box) | age of last off-box copy | off-box copy is a HUMAN action — schedule it; until then RPO is unbounded |

## 2. Failure scenarios

| scenario | detection | recovery | RPO | RTO |
|---|---|---|---|---|
| bad deploy | smoke probes fail after `deploy.sh` | `scripts/rollback.sh` (backs up current state first, restores latest, re-probes) | 0 | 15 min |
| lost DB file | server down / `manage.py check` fails | restore latest `backups/*.sqlite3` over `db.sqlite3` (rollback.sh), then `python manage.py check` | 0 | 15 min |
| lost box | box unreachable | rebuild per `docs/deploy_staging.md`, then restore latest backup | age of last off-box copy (human action) | 1h |
| corrupted data | probe degraded / audit anomalies | restore latest backup + audit-log review before re-publish | 0 | 15 min |

## 3. Drill procedure (quarterly)

1. Copy box state (DB + `backups/`) to a scratch dir — never drill on the live box.
2. Break: pick a scenario from §2 (bad deploy = restore an old snapshot; lost DB = delete the copy; lost box = fresh dir + recipe; corrupted = flip rows).
3. Recover: run the §2 recovery path (`scripts/rollback.sh` semantics on the copy).
4. Verify: probes 200 (`/healthz`, `/readyz`) + row parity vs the pre-break copy (per `tests_e2e/test_backup_drill.py`).
5. Log actuals vs §1 targets (restore time, data loss) in the ops log; a miss = reopen this runbook.

## 4. Escalation

- Operator role (owner-designated): owns the box, runs drills, copies backups off-box.
- Escalate to: project owner (A0) — data loss beyond last backup, lost box, or drill miss.
- Never: destroy the only copy — `rollback.sh` backs up current state first, by design.

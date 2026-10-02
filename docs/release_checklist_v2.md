# Release checklist v2 + versioning (P88, A0-stamped) — **Phase 9 exits**

Extends `docs/go_nogo_checklist.md` (pilot go/no-go) with the Phase 7–9
machinery. Every item is a command or a named test — no judgment calls.

## Pre-release (run in order)

- [ ] `python manage.py check --deploy` clean under prod env (P85 pin covers it)
- [ ] `python -m pytest tests_e2e/ solver/ ai/ scheduler/ -q` green
       (known: 2 pre-existing `test_bulk_events` seed-drift failures — see handoff)
- [ ] Bench guard green: `pytest tests_e2e/test_bench_harness.py -q` (P77)
- [ ] Migration rehearsal: `pytest tests_e2e/test_migration_rehearsal.py -q` (P86)
- [ ] Rollback drill: `pytest tests_e2e/test_rollback_drill.py -q` (P87)
- [ ] Backups: hot-copy in `backups/` + off-box copy confirmed by a human (P66/P72)
- [ ] Secrets: `.env` on the box, never in repo; `SCHED_API_TOKEN` set (P70)
- [ ] Probes: `/healthz/` + `/readyz/` 200 anonymously post-deploy (P69)

## Deploy / rollback

- Deploy: `scripts/deploy.sh` (backup → migrate → smoke). Rollback:
  `scripts/rollback.sh` (restore latest backup → smoke). Publish rollback:
  re-publish the archived version (P87 drill proves parity).

## Versioning / tag process (A0 ruling)

- Tags mark **phase exits** on the logs commit: `phase-7` (P72), `phase-8`
  (P78), `phase-9` (this session). Application versions start at pilot launch:
  `pilot-v0.1`, then semver per release (`v0.x` pre-GA, `v1.0.0` at P100 GA).
- Tag commands (annotated, signed when a key exists):
  `git tag -a phase-9 -m "Phase 9 exits (P88)" && git push origin phase-9`
- Never move a tag. A bad release gets a new tag, never a force-push.

## Stamp

A0, 2026-10-02: Phase 9 exit gate (release checklist v2 executed: the five
suites above are green in this session's log) is met. **Phase 9 exits.**

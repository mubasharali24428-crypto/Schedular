# Merge plan — `r0-secure-baseline` → `main`

> **Status:** PREPARED (Batch 2). **Do not merge** until the operator types
> `APPROVE MERGE r0 → main` in chat.

## Summary

| Item | Value (2026-11-19) |
|------|---------------------|
| Base branch | `main` @ `3d5c3d0` (latest on remote nightly CI) |
| Feature line | `r0-secure-baseline` @ `347f3be` + Batch 2 commits (local) |
| Commits ahead | ~89 (post-Batch-1); +Batch 2 |
| `git merge-tree` conflicts | **0** × "changed in both" (dry-run merge at verify time) |
| Risk | Low — needs a merge commit (no fast-forward: `main` has `eb44aa3` + its revert `3d5c3d0`); no file-level conflict signal |

## What `main` is missing

Everything on `r0-secure-baseline` since the R0 secure-baseline program:

- Security audit R0–R4, per-department publish, feed revocation, full CI matrix fix
- UI polish, assistant bridge, Batch 1 (metrics HTML, public student share, term meeting edit, Excel-safe CSV)
- W31 allocation modules (solver-only, experimental)

`main` only receives **scheduled fast CI**; feature-branch proof needs push + optional `full_suite` dispatch.

## Ordered steps (operator or agent after approval)

1. **Pre-merge verify** on `r0-secure-baseline`:
   ```bash
   cd /Users/user/scheduler
   export SCHED_PYTHON=/Users/user/1/bin/python3   # or: scripts/sched_python.sh
   scripts/test_fast.sh
   ```
2. **Push** the line (if not already):
   ```bash
   git push origin r0-secure-baseline
   gh workflow run CI --ref r0-secure-baseline -f full_suite=true
   ```
3. **Merge** (only after `APPROVE MERGE`):
   ```bash
   git checkout main
   git pull origin main
   git merge r0-secure-baseline -m "Merge r0-secure-baseline: pilot-ready engineering line"
   git push origin main
   ```
4. **Post-merge:** confirm scheduled CI on `main`; run `scripts/deploy.sh --check` on the target host with real `.env`.
5. **Tag (optional, user approval):** `pilot-v0.1-rc1` per `docs/RELEASE_RC.md` (Batch 3).

## Rollback

- **Before push to production:** `git reset --hard origin/main` on the deploy checkout (only if merge not yet deployed).
- **After deploy:** `scripts/rollback.sh` per `docs/runbook.md` (pre-deploy backup required).

## Not in this merge

- Human pilot CSVs, `BACKUP_REMOTE` values, signed `go_nogo_v2.md`, P96 live publish.
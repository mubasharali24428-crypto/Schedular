# Batch 2 handoff — executor: Cursor Composer · verifier: Claude Opus 5.5

**Branch:** `r0-secure-baseline` (local only unless user pushed). **Base at Batch 1:** `347f3be`.  
**Merge:** **not executed** (requires operator `APPROVE MERGE r0 → main`).

## Assumptions

- Batch 1 verifier `BATCH1_VERIFY_CURSOR.md` = PASS (prerequisite).
- `deploy.sh --check` uses the repo’s existing `.env` on the dev box; `APP_RESTART_CMD=:` acceptable for diagnostic-only check.
- Bundled pilot CSVs mirror `docs/pilot_data_request.md` §2 samples (OFFICIAL-shaped, not a real department).

## Commits

Batch 2 work is **uncommitted** at handoff time — one logical commit recommended:

```
Batch 2: merge plan, pilot dry-run, deploy record, ops templates
```

**Files touched (staged intent):**

- `docs/prompts/batch_runs/MERGE_PLAN.md`, `BATCH2_HANDOFF.md`
- `scripts/pilot_dry_run.sh`, `fixtures/pilot_rehearsal/*.csv`
- `tests_e2e/test_pilot_dry_run_script.py`
- `docs/ops/BACKUP_REMOTE.template`, `docs/go_nogo_v2_EVIDENCE.md`
- `docs/deploy_staging.md` (§7)
- `CHANGELOG.md`, `AGENTS.md`

## Deliverables

| ID | Item | Evidence |
|----|------|----------|
| B2-1 | Merge readiness | `docs/prompts/batch_runs/MERGE_PLAN.md` |
| B2-2 | Deploy preflight | `docs/deploy_staging.md` §7; `scripts/deploy.sh --check` exit 0 (below) |
| B2-3 | Pilot dry-run CLI | `scripts/pilot_dry_run.sh`, fixtures, `tests_e2e/test_pilot_dry_run_script.py` |
| B2-4 | Ops template | `docs/ops/BACKUP_REMOTE.template` → `docs/backups.md`, `docs/dr_runbook.md` |
| B2-5 | Go/no-go evidence | `docs/go_nogo_v2_EVIDENCE.md` (no false LIVE/signed claims) |

## Named verify (SCHED_PYTHON=/Users/user/1/bin/python3)

```
$ manage.py check
System check identified no issues (0 silenced).

$ manage.py makemigrations --check --dry-run
No changes detected

$ git diff --check
(exit 0)

$ ruff check .
All checks passed!

$ scripts/test_fast.sh
2161 passed, 10 skipped, 100 deselected in 222.65s
exit 0

$ pytest tests_e2e/test_deploy_scripts.py tests_e2e/test_pilot_doc_pins.py tests_e2e/test_pilot_dry_run_script.py -q
(all pass — run by verifier)

$ bash scripts/deploy.sh --check
== check complete: deployable (nothing was changed) ==
exit 0

$ scripts/pilot_dry_run.sh
== pilot_dry_run.sh: PASS (zero REJECTs on bundled samples) ==
exit 0
```

## Risks

- Uncommitted tree — Opus should verify on the same working tree or the commit the user creates.
- `main` still lags until merge approved.
- `BACKUP_REMOTE` unset → lost-box RPO unbounded (`docs/dr_runbook.md`).

## Contract drift: none

## For verifier (Opus — Session D)

1. Read this file; do **not** trust the table without re-running commands.
2. Standard verify block +:
   ```bash
   cd /Users/user/scheduler
   export SCHED_PYTHON=/Users/user/1/bin/python3   # or scripts/sched_python.sh
   pytest tests_e2e/test_deploy_scripts.py tests_e2e/test_pilot_doc_pins.py tests_e2e/test_pilot_dry_run_script.py -q
   test -x scripts/pilot_dry_run.sh && scripts/pilot_dry_run.sh
   APP_RESTART_CMD=: bash scripts/deploy.sh --check
   ```
3. Write `docs/prompts/batch_runs/BATCH2_VERIFY_OPUS.md` with PASS/FAIL table.
4. **Dispute rule:** if outputs differ, user runs tie-break commands; log in `docs/risk_log.md` if needed.

**User:** paste this file (or path) into Claude Code Opus (thinking: medium) with Session D snippet from `MASTER_PRODUCTION_FINISH_3BATCH.md`.
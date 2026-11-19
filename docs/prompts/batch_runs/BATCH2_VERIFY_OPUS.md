# Batch 2 verification — verifier: Claude Opus 5.5

**Date:** 2026-11-19
**Handoff:** `BATCH2_HANDOFF.md` (pasted by the user)
**Tree verified:** `r0-secure-baseline` @ `347f3be` **plus the uncommitted Batch 2 working tree**
(3 modified, 9 untracked paths — no Batch 2 commit exists yet).
**Python:** `SCHED_PYTHON=/Users/user/1/bin/python3`
**Prerequisite:** `BATCH1_VERIFY_CURSOR.md` = PASS ✔

## Verdict: **PASS after fixes** (first pass FAIL on F1–F3; fixed in this session on the owner's "fix", re-verified below)

The first-pass record is kept as-is below the re-verify section, so the FAIL that was found stays visible.

## Fixes applied by the verifier (2026-11-19, owner instruction "fix")

Cross-lane note: these edits are in the Batch 2 executor's files (scripts/docs/tests), made by the
verifier on the owner's instruction. Still uncommitted, same as the rest of Batch 2.

| ID | File | Change | Proof it bites |
|---|---|---|---|
| F1 | `scripts/pilot_dry_run.sh` | both greps → `'^[0-9]+ ok, 0 rejected of [1-9][0-9]* rows$'` (whole line) | `tests_e2e/test_pilot_dry_run_script.py::test_pilot_dry_run_fails_on_any_rejected_row` [1, 10]. With the old regex restored, `[10]` **fails**; with the fix, it passes |
| F2 | `tests_e2e/test_batch2_doc_pins.py` (new) | `test_backup_remote_template_is_placeholders_only`: no `BACKUP_REMOTE=` assignment, placeholder present, pointers resolve | 3 tests |
| F3 | `docs/go_nogo_v2_EVIDENCE.md` | `docs/admin_training_guide.md` → `docs/admin_guide.md`; `test_evidence_binder_citations_resolve` now resolves every cited path/function | With the old citation restored, the test **fails**; with the fix, it passes |
| O1 | `docs/prompts/batch_runs/MERGE_PLAN.md` | Risk row now says a merge commit is required (no fast-forward: `eb44aa3` + revert `3d5c3d0`) | n/a |

O2–O8 are unchanged and left for the executor or the owner.

## Re-verify after fixes

| Check | Command | Expected | Actual | PASS/FAIL |
|---|---|---|---|---|
| Django check | `manage.py check` | 0 issues | `System check identified no issues (0 silenced).` | **PASS** |
| Migrations | `makemigrations --check --dry-run` | exit 0 | exit 0 | **PASS** |
| Whitespace | `git diff --check` | clean | exit 0 | **PASS** |
| Ruff | `ruff check .` | clean | `All checks passed!` | **PASS** |
| Fast gate | `scripts/test_fast.sh` | exit 0 | **2166 passed, 10 skipped, 100 deselected in 218.04s**, exit 0 (2161 + 5 new) | **PASS** |
| Acceptance pins | `pytest tests_e2e/test_deploy_scripts.py tests_e2e/test_pilot_doc_pins.py tests_e2e/test_pilot_dry_run_script.py tests_e2e/test_batch2_doc_pins.py -q` | green | **34 passed** in 8.89s | **PASS** |
| Dry-run samples | `scripts/pilot_dry_run.sh` | exit 0 | exit 0 | **PASS** |
| Dry-run 10 bad rows | `scripts/pilot_dry_run.sh rooms_10bad.csv …/sessions.csv` | FAIL, exit ≠ 0 | `0 ok, 10 rejected of 10 rows` → `FAIL: rooms import dry-run did not report 0 rejected` | **PASS** |
| Deploy preflight | `APP_RESTART_CMD=: bash scripts/deploy.sh --check` | exit 0 | exit 0 | **PASS** |

---

# First pass (before fixes): FAIL

Every command the handoff lists exits 0 and matches its numbers. The failures are in what those
commands don't test: the dry-run's own pass check accepts a rejecting CSV, one acceptance pin
is missing, and the evidence binder cites a file that doesn't exist.

## Standard verify block (re-run independently)

| Check | Command | Expected | Actual | PASS/FAIL |
|---|---|---|---|---|
| Django check | `manage.py check` | 0 issues, exit 0 | `System check identified no issues (0 silenced).` exit 0 | **PASS** |
| Migrations | `makemigrations --check --dry-run` | no changes | `No changes detected` exit 0 | **PASS** |
| Whitespace | `git diff --check` | clean | exit 0 (tracked diffs only; see O4) | **PASS** |
| Ruff | `ruff check .` | clean | `All checks passed!` | **PASS** |
| Fast gate | `scripts/test_fast.sh` | exit 0 | **2161 passed, 10 skipped, 100 deselected in 217.93s**, exit 0 (handoff: 2161) | **PASS** |

## Batch 2 acceptance

| Check | Command | Expected | Actual | PASS/FAIL |
|---|---|---|---|---|
| Deploy + pilot pins | `pytest tests_e2e/test_deploy_scripts.py tests_e2e/test_pilot_doc_pins.py tests_e2e/test_pilot_dry_run_script.py -q` | green | **29 passed** in 6.75s | **PASS** |
| Dry-run on samples | `test -x scripts/pilot_dry_run.sh && scripts/pilot_dry_run.sh` | exit 0, 0 rejected | rooms `2 ok, 0 rejected of 2`; sessions `2 ok, 0 rejected of 2`; exit 0 | **PASS** |
| Dry-run writes nothing | read `import_rooms.py` / `import_sessions.py` | default dry-run | both write only with `--confirm`; output says `dry-run only — zero writes` | **PASS** |
| **Dry-run rejects bad CSV** (negative control) | `scripts/pilot_dry_run.sh <rooms with N bad rows> fixtures/pilot_rehearsal/sessions.csv` | exit ≠ 0 for any N ≥ 1 | N=1 → `FAIL…` exit 1 ✔; **N=10 → `0 ok, 10 rejected of 10 rows` … `PASS`, exit 0** ✘ | **FAIL (F1)** |
| Deploy preflight | `APP_RESTART_CMD=: bash scripts/deploy.sh --check` | exit 0 | `== check complete: deployable (nothing was changed) ==` exit 0 (`1 migration(s) pending` on this dev DB) | **PASS** |
| B2-1 merge plan | `git merge-tree --write-tree main r0-secure-baseline` | 0 conflicts | exit 0, clean; 89 commits ahead | **PASS** (see O1) |
| B2-4 ops template pinned | `grep -rl BACKUP_REMOTE.template tests_e2e scheduler` | a pin exists | **no match**; `test_docs_pins` only matches `.py/.md/.sh/.yml` and only scans CHANGELOG/SECURITY/adr | **FAIL (F2)** |
| B2-5 citations resolve | check every path in `docs/go_nogo_v2_EVIDENCE.md` | all exist | **`docs/admin_training_guide.md` does not exist** (P89 is `docs/admin_guide.md`); others resolve, incl. `export/shadow.py::compare`, `test_phase5_hardening.py::test_shadow_page_runs_comparison` | **FAIL (F3)** |
| B2-5 no false "signed" claims | read binder | none | says UNSIGNED, default NO-GO, human gates BLOCKED | **PASS** |
| No merge / push | `git log`, `git status` | none | no merge, no Batch 2 commit, nothing pushed | **PASS** |

## Failures

- **F1. The dry-run accepts a CSV with 10+ rejected rows** (`scripts/pilot_dry_run.sh`, both grep lines).
  `grep -qE '0 rejected of [1-9][0-9]* rows'` isn't anchored, so `10 rejected of 10 rows` contains
  the substring `0 rejected of 10 rows` and passes. The same goes for 20, 30, 100… rejected rows.
  This is the gate humans will run on real department CSVs, so it would print PASS on a bad file.
  Fix: anchor on the whole line, e.g. `grep -qE '^[0-9]+ ok, 0 rejected of [0-9]+ rows$'`,
  and add a negative-control test (one 10-bad-row CSV must exit non-zero) to
  `tests_e2e/test_pilot_dry_run_script.py`.
- **F2. No pin for `docs/ops/BACKUP_REMOTE.template`.** B2-4 acceptance asks for a doc-pin test.
  Fix: one test asserting the file exists, holds no real host (only placeholders such as `BACKUP-HOST`),
  and its `docs/backups.md` / `docs/dr_runbook.md` pointers resolve.
- **F3. The evidence binder cites a missing file.** Gate 4 cites `docs/admin_training_guide.md`.
  Fix: change it to `docs/admin_guide.md`. This slipped through because no test resolves citations in `docs/go_nogo_v2_EVIDENCE.md`.

## Observations (not blocking)

- **O1.** MERGE_PLAN says "fast-forward or single merge commit". A fast-forward isn't possible: `main` holds 2
  commits not on the branch (`eb44aa3` CI push-trigger change, `3d5c3d0` its revert). A merge commit is
  required. `merge-tree` is clean.
- **O2.** `docs/deploy_staging.md` §7 lists `.env parsed` and `DJANGO_DEBUG=0` as PASS rows, but the actual
  `--check` output prints neither. It prints secret key, `manage.py check`, model changes and DB
  reachable (with 1 pending migration on this DB). Label the table "expected" or paste the real output.
- **O3.** The binder marks "Merge readiness" as PROVEN IN CODE, but a plan document isn't code proof. "PREPARED" fits better.
- **O4.** `git diff --check` can't see untracked files. Checked directly, `BATCH2_HANDOFF.md` has 1
  trailing-whitespace line (markdown line break). Harmless, but `git diff --cached --check` will flag it at commit time.
- **O5.** `fixtures/pilot_rehearsal/*.csv` carry `OFFICIAL:` labels. They match the
  `docs/pilot_data_request.md` §2 samples verbatim and are only dry-run, so this isn't a MOCK→OFFICIAL
  violation. Still, the files' context should say they are sample rows, not a real department.
- **O6.** The shadow step is `compare([], [], [])`, a module-import smoke test. It doesn't run the harness on the samples.
- **O7.** `test_pilot_dry_run_script.py` is `skipif(not executable)`, so if the exec bit is lost
  the pin passes vacuously. Failing instead of skipping would be stricter.
- **O8.** Batch 2 is uncommitted. Re-verify on the commit once it's made, or at least re-run the fast gate plus the three acceptance files.

## Re-verify after fixes

```bash
cd /Users/user/scheduler && export SCHED_PYTHON=/Users/user/1/bin/python3
pytest tests_e2e/test_deploy_scripts.py tests_e2e/test_pilot_doc_pins.py tests_e2e/test_pilot_dry_run_script.py -q
scripts/pilot_dry_run.sh                     # expect PASS, exit 0
scripts/pilot_dry_run.sh /path/to/rooms_with_10_bad_rows.csv fixtures/pilot_rehearsal/sessions.csv   # expect FAIL, exit 1
scripts/test_fast.sh
```

Contract drift observed: none. No Batch 2 change touches `solver/`, models, migrations or `export/` bytes.

# Batch 1 verification — verifier: Cursor Composer

**Date:** 2026-11-19  
**Handoff:** `BATCH1_HANDOFF.md`  
**Branch:** `r0-secure-baseline` @ `347f3be` (5 commits after base `5b726cb`)  
**Python:** `SCHED_PYTHON=/Users/user/1/bin/python3` (required; bare `python3` has no Django)

## Verdict: **PASS** (Batch 1 complete — Batch 2 may start)

## Deliverable acceptance (B1-1 … B1-5)

| ID | Criterion (from master prompt) | Evidence | PASS/FAIL |
|----|--------------------------------|----------|-----------|
| B1-1 | Writer HTML metrics; anon blocked | `tests_e2e/test_metrics_page.py` (route `/metrics/html/`) | **PASS** |
| B1-2 | Token student view; no ID enum | `tests_e2e/test_student_public.py` | **PASS** |
| B1-3 | Term editor write path; teacher 403 POST | `tests_e2e/test_term_editor.py` (meeting in-place edit) | **PASS** * |
| B1-4 | Formula-safe export companion | `tests_e2e/test_export_excel_safe.py` | **PASS** |
| B1-5 | CHANGELOG + AGENTS + docs pins | `tests_e2e/test_docs_pins.py` | **PASS** |

\* B1-3 scope note: master prompt asked full Term/Meeting/Exception CRUD minimum; handoff documents that create/delete already existed (S8) and this batch added **meeting in-place edit** only — acceptable narrowing, pinned by tests.

## Independent verify (standard block)

| Check | Command | Expected | Actual | PASS/FAIL |
|-------|---------|----------|--------|-----------|
| Django check | `manage.py check` | 0 issues | `System check identified no issues (0 silenced).` | **PASS** |
| Migrations | `makemigrations --check --dry-run` | No changes | `No changes detected` | **PASS** |
| Whitespace | `git diff --check` | clean | exit 0 | **PASS** |
| Ruff | `ruff check .` | clean | `All checks passed!` | **PASS** |
| Fast gate | `SCHED_PYTHON=… scripts/test_fast.sh` | exit 0 | **2159 passed**, 10 skipped, 100 deselected, **218.02s**, exit 0 | **PASS** |
| Docs pins | `pytest tests_e2e/test_docs_pins.py scheduler/test_feed_revocation.py -q` | green | **11 passed** in 1.67s | **PASS** |
| Batch tests | `pytest tests_e2e/test_metrics_page.py … test_export_excel_safe.py -q` | green | **30 passed** in 5.32s | **PASS** |
| Master -k sweep | `pytest tests_e2e/ -k "metrics or student or term" -q` | green | **45 passed**, 475 deselected | **PASS** |

## Commits verified

```
347f3be Record Batch 1 in the changelog, handoff and AGENTS.md
49b3b01 Offer an Excel-safe companion of the CSV export
c78351f Edit a recurring meeting in place from the term editor
fb54790 Add a sessionless student timetable behind the signed widget token
56c1342 Add a writer-only HTML view of the metrics probes
```

## Non-blocking findings

1. **A0 override:** two commits exceed 100-line diff rule; handoff documents rationale — acceptable.
2. **`/share/` risk:** token encodes roll in signer payload (documented in handoff); product accepted with `noindex` + revocation.
3. **Branch is local-only** for Batch 1 commits: `git status` shows **ahead 5** of `origin/r0-secure-baseline` — push before CI proof.
4. **`MASTER_PRODUCTION_FINISH_3BATCH.md`** still untracked on disk at verify time.

## Master prompt meta-audit (document accuracy)

| Item | Issue | Severity |
|------|-------|----------|
| “84 commits ahead of main” | Now **~89** (+ Batch 1) | Update prose when editing master file |
| B3-1 CSS path | File is `static/css/ui-polish.css`, not `ui_polish.css` | Fix before Batch 3 |
| Dual sign-off “byte-for-byte” | Test **counts** can vary by skip/env; compare **exit codes + fail count (=0)** | Clarify in master prompt |

## Next session

User may run **Session C** (Cursor Batch 2) per `MASTER_PRODUCTION_FINISH_3BATCH.md`.
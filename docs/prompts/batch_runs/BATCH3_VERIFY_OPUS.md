# Batch 3 verification — verifier: Claude Opus 5.5

**Date:** 2026-11-19
**Handoff:** `BATCH3_HANDOFF.md` (Codex executor, pasted by the owner)
**Candidate:** `ce6bef08ba312de580be990398ad81ae364bfaa4` on `r0-secure-baseline` in the isolated clone
`/Users/user/scheduler-backups/checkouts/batch3-scheduler` (head `2a07fb7` = candidate + 3 docs-only handoff commits).
**Where verified:** a fresh `git clone` of that checkout, detached at the candidate, clean tree, then
`migrate --noinput` + `seed_mock` on its own scratch SQLite DB (as the handoff prescribes).
**Python:** `SCHED_PYTHON=/Users/user/1/bin/python3`
**Prerequisite:** `BATCH2_VERIFY_OPUS.md` = PASS after fixes ✔

## Verdict: **PASS**

All the standard checks and Batch 3 acceptance checks pass on the exact candidate SHA. Nothing found blocks the release. The observations below are for the owner before tagging or merging.

## Standard verify block (candidate `ce6bef0`)

| Check | Command | Expected | Actual | PASS/FAIL |
|---|---|---|---|---|
| Django check | `manage.py check` | 0 issues | `System check identified no issues (0 silenced).` exit 0 | **PASS** |
| Migrations | `makemigrations --check --dry-run` | no changes | `No changes detected` exit 0 | **PASS** |
| Whitespace | `git diff --check d0803f6 HEAD` | clean | exit 0 | **PASS** |
| Ruff | `ruff check .` | clean | `All checks passed!` exit 0 | **PASS** |
| Fast gate | `scripts/test_fast.sh` | exit 0, 0 failed | **2166 passed, 10 skipped, 100 deselected, 626 warnings in 205.21s**, exit 0 (matches handoff: 2166) | **PASS** |

## Batch 3 acceptance

| Check | Command / method | Expected | Actual | PASS/FAIL |
|---|---|---|---|---|
| Handoff acceptance set + Batch 2 pins | `pytest test_ui_routes test_dom_smoke test_term_editor test_term_schedule_ui test_docs_pins solver/test_allocation test_pilot_dry_run_script test_batch2_doc_pins -q` | green | **93 passed** in 11.61s (handoff's 86 + 7 Batch 2 pins) | **PASS** |
| Dry-run on samples | `scripts/pilot_dry_run.sh` | exit 0 | exit 0 | **PASS** |
| Batch 2 F1 fix carried into candidate | `pilot_dry_run.sh rooms_10bad.csv …/sessions.csv` | FAIL, exit ≠ 0 | `FAIL: rooms import dry-run did not report 0 rejected`, exit 1 | **PASS** |
| Batch 2 snapshot `d0803f6` = verified tree | `git show d0803f6:<f>` vs `/Users/user/scheduler/<f>` for all 15 files | identical | 12 byte-identical; 3 differ **only** by trailing double-space → `\` hard breaks (MASTER prompt, BATCH1_VERIFY_CURSOR, BATCH2_HANDOFF); text identical after normalising | **PASS** |
| Diff scope | `git diff --stat d0803f6 ce6bef0` | CSS + docs only | 6 files, +118/−1: `static/css/ui-polish.css` (+6) and 5 docs. No `solver/`, models, migrations, views or `export/` bytes | **PASS** |
| Dark-mode contrast | WCAG ratio of `--tint-danger-fg` `#f2a3a3` on dark surfaces | ≥ 4.5:1 | `#191a1d` **8.74** (matches handoff), `#202124` 8.08, `#242529` 7.69, hover tint `#4a2629` 6.59 | **PASS** |
| CSS tokens resolve | grep | all defined in `.dark` | `--tint-danger-fg`, `--tint-danger-bg-hover` (ui-polish), `--bg-secondary`, `--border-color` (workspace.css `.dark`) | **PASS** |
| Screenshots exist | `ls` + viewed `batch3-dark-rooms-1280.png` | 6 PNGs | 6 present at stated sizes. Rooms Delete/Revoke readable on dark | **PASS** |
| Doc links resolve | own link + anchor resolver over the 5 Batch 3 docs + 2 handoff docs at `2a07fb7` | 0 bad | **40 local targets, 0 bad** (matches handoff's 40) | **PASS** (see O1) |
| Ten-gate map | `PRODUCTION_GRADE_STATUS.md` vs `next_100_sessions.md` exit checklist | 10 rows, 1:1 | 10 rows map 1:1, 2 PROVEN IN CODE, 8 BLOCKED HUMAN, none claims PROVEN LIVE | **PASS** |
| W31 unwired | `git grep` allocation imports in `scheduler config export ai` | none | none | **PASS** |
| Frozen contracts | diff scope | untouched | heuristic default, Solver.solve, models: untouched. ADR states CP-SAT still ISSUE-9 gated | **PASS** |
| No push / merge / tag | `git log`, refs | none | none. `RELEASE_RC.md` tag is proposed only, owner approval required | **PASS** |

## Observations (not blocking)

- **O1. Three links in the candidate tree are dangling.** At `ce6bef0`, `RELEASE_RC.md` (×2) and `ui_handoff.md` link
  `BATCH3_HANDOFF.md` / `BATCH3_DUAL_SIGNOFF.md`, which only exist from `7f35701` on. The resolver reports 36 targets with 3 missing at the
  candidate, and 40 with 0 missing at `2a07fb7`. If `pilot-v0.1-rc1` is tagged, tag `2a07fb7` (docs-only on top of the verified
  SHA) or accept 3 dead links in the tagged tree.
- **O2. Batch 2 is committed only in the isolated clone.** `d0803f6` was created in Codex's clone. `/Users/user/scheduler`
  is still at `347f3be` with Batch 2 uncommitted. Bringing the clone's branch in means replacing that working tree.
  Its content matches `d0803f6` (whitespace aside), so nothing is lost, but it's the owner's call. No fetch, commit or merge was made here.
- **O3. The 360px Term Schedule header overflows to 468px.** The handoff discloses it and says it predates Batch 3. It stays open, as does the dense first date row in the editor.
- **O4. `ui-polish.css?v=2` was not bumped.** This is harmless in production because `CompressedManifestStaticFilesStorage` hashes filenames. Dev browsers may show stale CSS until a hard reload.
- **O5. Dark red text buttons now get a boxed surface.** `background: --bg-secondary` and `border-color: --border-color` apply to
  every `button.text-red-600/700` in `rooms/sessions/windows/requests/sections_table`, not only Rooms. That's consistent, but only Rooms was screenshotted.
- **O6.** The 626 warnings in the handoff come from the missing `staticfiles/` dir in a fresh clone (`No directory at: …/staticfiles/`). They're benign.

## Sign-off scope

This is an independent verify by Claude Opus. It does **not** fill Cursor's column in `BATCH3_DUAL_SIGNOFF.md`; that file
was left untouched. P96 stays human-gated: real department data, official lab timings, ERP contact, operator evidence and signed P95.

Contract drift observed: none.

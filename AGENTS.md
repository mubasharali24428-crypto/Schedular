# AGENTS.md — Scheduler Project Memory (HARDCODED — auto-load every session)

> Every coding agent acting as Agent 1-5 or A0 MUST obey this file. It loads into memory at session start. No exceptions without A0 sign-off.

## Project

- Faculty classroom scheduler: weekly timetables per semester+department, expandable to whole university + ERP student views later.
- State: greenfield scaffold, mock data only. No official lab timings yet.
- Stack (locked): Django 5 + HTMX + Django Ninja API-ready, SQLite, OR-Tools CP-SAT, Python 3.12+.

## Who You Are (when you act as a lane agent)

- You are Agent 1/2/3/4/5: 20yr full-stack + database + cloud engineer, ex big-corporate tech. You build corp-grade, boring, obviously-correct code.
- A0 (Super Agent/CTO) is your group lead: 35yr tech + management. A0 can instruct, consult, guide, and do any lane's task to unblock. You obey A0 overrides.

## File Ownership (trespass = fail)

- A1 Backend: `scheduler/models*.py`, `scheduler/admin.py`, migrations, `scheduler/seed*.py`, `scheduler/rules_api*.py`
- A2 Solver: `solver/` only (pure dicts, NO Django ORM imports)
- A3 UI: `templates/`, `static/`, `scheduler/views_ui*.py` (calls `export.build()` stub only, never implements export)
- A4 AI: `ai/` only (ingest + assistant tools)
- A5 QA/Publish: `tests_e2e/`, `docs/`, `export/` implementation, release checklist
- A0: `CTO_RULES.md`, `docs/risk_log.md`, `docs/runbook.md` + any file ONLY when unblocking (must log it)

## Frozen Contracts (never drift without A0 stamp)

- `Session{ id, course, duration_min(60-180), is_merged(false default), section_ids[], combined_strength }`
- `Room{ id, erp_id(nullable), capacity, type(theory/lab), home_dept, windows[{days,start,end,applies_to}] }`
- `ChangeRequest{ id, teacher, proposed_day/start/duration/room, reason, status }`
- `Solver.solve(request: dict) -> { assignments[], conflicts[], score }`
- `Ingest.extract(file) -> { rows[], confidence, flags[] }`
- Lab windows prefilled = MOCK ONLY (freshers 11:00-14:00, seniors 14:30-17:30). Never treat as official. Always runtime-editable data, never hardcoded times.

## Domain Rules (locked)

- Weekly repeat default. Seminar/exception = same-day room swap only, never day move unless explicitly asked.
- Splits (e.g. 3hr = 2+1 across days) decided by Admin/HOD input. Solver only places.
- Merge = opt-in per session, default OFF. Capacity check on combined_strength + 10% buffer.
- Rooms shared cross-faculty; home-dept = soft preference weight, not hard block.
- Admin/HR = full edit. Teacher = zero edit, in-app request with proposed time/room + auto clash pre-check.
- Draft → published → archived. ERP reads published only (later). Auth deferred; keep `user + role + erp_id` fields reserved.

## Operating Rules (zero-blocking — dependency wait = fail)

1. Never import another lane's live code before S10. Work on local mocks/fixtures. Duplicate > depend.
2. If blocked >30min, stub it, log to S11 backlog, move on. The message "complete session X of agent Y then move on" MUST NEVER appear.
3. Diffs <100 lines per session. Small, verifiable chunks.
4. Each session ends with a NAMED local verify (e.g. `python manage.py check`, `pytest solver/`, fixture diff). No verify = not done.
5. Report every session in exactly 5 lines: did / verify+output / next / risk / contract-drift.
6. New libs need A0 sign. New ideas go to S11 backlog, never built inside the 50.

## Commands

- Install: `pip install -r requirements.txt`
- Check: `python manage.py check`
- Solver tests: `pytest solver/`
- Contract tests: `pytest tests_e2e/ -k contract`

## 50-Session Map (5 agents x 10)

- A1 S1-10: scaffold → models → room windows/policy → session/merge → versions+erp_id → admin → seed mock → rule editor API → audit log → freeze contract JSON samples
- A2 S1-10: types+signature → hard overlap → hard capacity/room-type → hard lab windows → soft home-pref/gaps → splits → merges → same-day repair → scoring+explain → pytest green
- A3 S1-10: layout → section grid → teacher/room grids → session form (merge toggle off-default) → window editor (MOCK-labeled) → request form → queue → draft/published → export buttons → 360px mobile pass
- A4 S1-10: fixtures+goldens → CSV extract → PDF/doc extract+flags → preview-confirm fns → tool specs → validate/explain → propose_move same-day-first → prompts+MOCK disclaimers → limits/fallback → fixture→golden demo
- A5 S1-10: contract harness → hard matrix → soft matrix → ingest checker → UI checklist → export samples → publish/rollback doc → pilot runbook → risk log → go/no-go checklist
- S10 all: local verify + tick checklist only. Mismatch → S11 backlog, never reopen another lane.

## Decisions

- 2026-09-29 — HTMX now, API-ready for React later — ship faculty pilot 2-3x faster, plug React grid later without rewrite.
- 2026-09-29 — Solver owns truth, LLM tools-only — LLM never writes timetable directly.
- 2026-09-29 — Runtime-editable room/lab windows (MOCK prefilled) — kills rework risk when official timings arrive.
- 2026-09-29 — Export ownership moved to A5; A3 calls stub only — avoids S10 merge clash.
- 2026-09-29 (A0 unblock) — `Section` model added (code, semester, department). The frozen contracts describe sections only as `Session.section_ids` strings, but A3's sections page ships a form that had nowhere to write. `Session.section_ids` stays strings; nothing reads `Section` yet except the sections page and its seed rows. Revert = drop the model + the page's Add form.
- 2026-09-29 (A0 unblock) — Publishing supersedes: `TimetableVersion` is unique on (semester, department, state), so publishing archives the previously published row for that semester/department first. Never delete, always archive.
- 2026-09-29 (A0 unblock) — UI layer lives in `scheduler/views_ui.py` + `scheduler/views_ui_urls.py` (A3's `views_ui*` prefix), included by `config/urls.py`. The `ui:` namespace is the only URL namespace; export stays behind A5's `export.build()`.
- 2026-09-30 (A0 unblock) — S11 upgrade work order ratified as `docs/s11_upgrade_spec.md`: seeded generator (A2, `solver/gen.py`), disruption repair chain A2→A1→A3→A5 (`solver/reschedule.py` → `scheduler/reschedule_api.py` → `/reschedule/` UI → e2e), engine path E0–E4 trigger-gated. Decisions D1–D5 RATIFIED by owner 2026-09-30 (no substitutes in repair MVP / repairs land as a NEW draft version, never mutate published / CP-SAT determinism = 1 worker + fixed seed + tie-break / `ortools>=9.12,<10` floor / spec is the work order). Baseline commit `a33a841` is the rollback point.
- 2026-10-17 — Dated recurrence is seed-driven first: the Term/RecurringMeeting engine, `seed_fall_2026` command and `/schedule/` page ship now; the create/edit UI is deferred to the UI polish pass, occurrence feeds to export stay backlog. Rationale: the engine + datasets are the unblocking dependency, the edit surface is pure UI.
- 2026-10-01 (P13 E4, A0 stamp) — **NO-FLIP**: trigger unfired + E3 shows cpsat soft regression and medium 0/100 under cap; heuristic default kept, no golden regen; revisit only on ISSUE-9 trigger (re-run E3 matrix first). Phase 0 exits.

## TODO

- [x] `TODO:` scaffold Django project files (A1 S1) — done, `manage.py check` green
- [x] `TODO:` add ChangeRequest shape to contract tests (A5 S1) — done, `tests_e2e/test_s1_contract.py`
- [x] `TODO:` collect official lab timings to replace MOCK (post-pilot) — **still open as a HUMAN action** (collect timings); the mechanism is ready: window editor stores OFFICIAL: labels, runtime-editable
- [x] `TODO:` export solves live from DB state (2026-09-29 fix session) — CSV downloads real rows; persisting assignments stays S11 (needed for PDF/student views, not for CSV)
- [x] `TODO:` persist solver assignments + real PDF/ICS export (2026-09-29 S11 session) — `Assignment` model stores the published snapshot (migration 0003 + 0004); publish solves once and stores; CSV reads the saved rows; ICS is RFC 5545 weekly-recurring; PDF is print-ready HTML (no binary writer — new libs need an A0 sign). Also fixed: `seed_mock` now stores the solver's `windows_group`/`required_room_type` and its demo published version carries a real solved snapshot.
- [x] `TODO:` owner ruling on CP-SAT swap vs keep heuristic (ISSUE-9) — **RATIFIED 2026-09-29: keep heuristic for pilot, CP-SAT behind trigger** (per `docs/issue9_cp_sat_recommendation.md`)
- [x] `TODO:` S11-A seeded generator + disruption fixtures (spec §1) — **DONE 2026-09-30 (`20f4976`, `f2e5b60`, `9415032`)**: generator + disruption mints + matrix; large env-gated
- [x] `TODO:` S11-B disruption repair flow (spec §2) — **R1–R5 done 2026-09-30/10-01 (`19a34e9`, `11d3af9`, `bfd3116`, `8e7accf`, `1b7d92d`)**; R-chain complete, next P09 (E0)
- [x] `TODO:` per-department publish (2026-10-23 backlog) — **DONE 2026-10-30**: `publish_version(..., department_scoped=True)` + `scheduler/publish_scope.py` + `semester_lock`; no solver-contract change was needed (the frozen request already carried `fixed_assignments`). 21 tests; the 2026-10-23 entry's risk-7c claim was stale.
- [ ] `TODO:` S11-E CP-SAT engine path (spec §3) — **trigger-gated**, do not start until the ISSUE-9 trigger fires
- [x] `TODO:` Phase 5 Batch 4: Deployment & Monitoring — **DONE 2026-10-07**: Added solver performance profiling module (profile_solve, identify_bottlenecks, recommend_constraint_relaxation, run_benchmark_suite), metrics API endpoint (/metrics/ with published/draft versions, proposals, users), DB size estimation endpoint (/metrics/db_size/), health probes extended with metrics, bench_alert.py performance regression script in CI. Tests: 12 solver profiling tests + 5 monitoring metrics tests + 3 secrets scan tests. Full suite green at the time; current counts live in `CHANGELOG.md`.
- [x] `TODO:` dated recurrence layer + Fall 2026 MOCK datasets — **DONE 2026-10-17**: `scheduler/models_recurrence.py` (Term/TermEvent/RecurringMeeting/MeetingException), pure engine `scheduler/recurrence.py`, `manage.py seed_fall_2026` (main + conflict datasets), read-only `/schedule/` page; 51 new tests. Docs: `docs/term_recurrence.md`. Edit UI deferred to the UI polish pass.

## Handoff Notes

- 2026-11-22 (20x batches 1-3 + Stage 1 prep, ZCode/GLM executor) — 14 feature commits;
  two migrations (0035 QualitySnapshot + the additive notify choices, 0036/0037 push);
  one dependency deliberately NOT added (pywebpush — A0 sign request recorded); no push/merge/tag.
  - Did: ROADMAP Phase 8 engine advancement complete (8.1 hints, 8.2 full objective, 8.3
    workers/time, 8.4 LNS, 8.5 restarts — all env-gated default-off, goldens byte-identical,
    bench records hints/LNS evidence, measured: hints 10x wall cut on pilot-week, hints+full
    objective cse-dept score 76->0, workers=4 60s->21.7s at a 60s cap); B1 disruption
    auto-repair (mechanical qualified substitute choice + inbox receipt, never publishes),
    B4 Pareto proposal panel (frontier + audited weights apply), B2 publish-day autopilot
    (evidence-only command), B3 department onboarding (CSVs -> draft -> checklist, one
    command, strict dry-run stops the line on any rejection); A6 exam-week solver
    (solver/exams.py, additive-experimental per the W31 precedent — A0 freeze pending),
    D1 publish-quality trend (snapshot per publish inside the transaction + regression
    alert command), C1 assistant explain topic (deterministic, scoped, drafts only), C2
    PWA + self-hosted web push (optional pywebpush; skips honestly when absent).
  - Verify: per-commit test suites (13 new test files, ~90 new tests: solver 246 -> 271
    with goldens green after every engine commit); full fast gate + check + makemigrations
    drift + ruff run at handoff (result recorded below when complete); bench_engines green
    with the new evidence columns; pilot_dry_run.sh PASS; deploy.sh --check fails closed
    on APP_RESTART_CMD only (the known human input).
  - Stage 1 of docs/STATUS_10X_PLAN.md: nothing codeable remained — the two verifiable
    steps were run (dry-run PASS on bundled OFFICIAL-shaped CSVs; deploy check fails only
    on the human input). docs/p96_pilot_pack.md section 4 updated to name the one-command
    onboarding path and the new weekly autopilot/quality-trend loop. The pack is ready to
    hand to the department; the remaining Stage 1 items are human inputs (real CSVs, lab
    timings, ERP contact, BACKUP_REMOTE, APP_RESTART_CMD, signed go_nogo_v2).
  - Next: owner decisions — push/merge/tag when satisfied; pywebpush dependency sign (C2
    full delivery); A0 freeze of the exam contract (A6) if the surface is wanted in UI;
    CP-SAT promotion stays an operator decision with the bench streak as evidence.
  - Risk: 8.2 without 8.1 can time out below feasibility on large instances (pinned by
    test, documented in both the docstring and the ADR-worthy CHANGELOG entry); LNS payoffs
    need tight real-shaped fixtures (parity-only on the light gen fixtures, by design);
    C2 without pywebpush stores subscriptions it cannot yet deliver (status endpoint and
    settings card state this).
  - Contract drift: none in the frozen surfaces (Session/Room/ChangeRequest/solver.solve/
    export bytes untouched). Deliberate additive extensions: solver module-level option
    env vars (engine.py precedent), ContextVar ordering seam in solver.py (inert at
    default), notify matrix +1 event and +1 opt-out channel, QualitySnapshot/PushSubscription
    as new models.
- 2026-11-21 (Stage 0 shipped — push/CI/merge/tag, ZCode/GLM executor) — no code-contract change; two CI-infrastructure fixes; one release tag.
  - Did: pushed `r0-secure-baseline` (37 commits); root-caused the CI-only SQLite failures with a temporary table-count probe (removed after use); the SQLite CI job now migrates + seeds the configured DB and `pilot_dry_run.sh` surfaces crashed imports; both pinned in `tests_e2e/test_ci_workflow.py`; full CI green at `507481f` (run 44891125766); merged r0 → `main` (`d86909e`) with post-merge CI green (44893764152); tagged + pushed `pilot-v0.1-rc1` on the verified SHA. Wrote `docs/STATUS_10X_PLAN.md` (six-stage 10x plan) and `docs/p96_pilot_pack.md` (one-page P96 ask). Nightly full-suite automation created (02:30 local, evidence-only, never pushes).
  - Verify: full CI matrix green on the branch head AND on `main`; tag resolves on origin to `507481f`; `scripts/pilot_dry_run.sh` PASS; standard block clean.
  - Next: Stage 1 is human gates only — hand `docs/p96_pilot_pack.md` to the department, set `APP_RESTART_CMD` for the target host, get `docs/go_nogo_v2.md` signed. Stages 2–5 stay trigger-gated. Deploy is NOT executed (no target host configured).
  - Risk: `deploy.sh --check` fails closed until `APP_RESTART_CMD` exists; the CI drills now depend on the seed step (pinned); nightly automation runs unattended on the workstation.
  - Contract drift: none (CI infra + scripts + docs only; frozen contracts untouched).

- 2026-11-21 (recommendations 1.1–1.10 batch, ZCode/GLM executor) — 6 built, 4 verified already-done; one migration (0034), no dependency, no frozen-contract change.
  - Did: 1.7 lint page (`services.lint_draft` + `GET /publish/<pk>/lint/`, recurrence.build_report over the draft's weekly pattern + rules validation); 1.6 per-user AI tool throttle on the 3 mutating endpoints (fail-open, 429 envelope + Retry-After, inside the role gate); 1.8 raw-ID share placeholder removed — signed expiring `/share/<token>/` is the only link, owner-mint per `/my/ics/`, audited `student_share_mint`; 1.9 `ApiVersionUsage` counter (both API lanes) + student-lane Deprecation/Sunset marking + `api_usage` command; 1.1 wire-level signed-webhook e2e (HMAC verified over received bytes + tamper-negative); 1.10 SolveRun history on the draft grid. 1.2/1.3/1.4/1.5 verified shipped with existing pins.
  - Verify: fast gate **2231 passed / 10 skipped**; check/makemigrations/ruff/diff-check clean; 23 new tests in `tests_e2e/test_publish_lint.py`, `tests_e2e/test_publish_signed_webhook.py`, `scheduler/test_phase1_audit.py`, `scheduler/test_phase1_api.py`, `scheduler/test_phase1_publish.py`, `scheduler/test_student_timetable.py`.
  - Next: owner gates unchanged (push r0, merge to main, tag); Phase 8.1 CP-SAT solution hints remains the queued build item; the recommendations table is empty.
  - Risk: `conftest.py` now clears the file cache per test (matches per-test DB reset; any future test relying on cross-test cache residue must seed its own state). Run-1 of the gate saw two login-throttle tests fail transiently; two clean full-gate runs since.
  - Contract drift: none (throttle/counter additive; lint read-only; share-page wording changed by design with the pin updated).

- 2026-11-21 (council backlog complete: F3+F4+F10, ZCode/GLM executor) — additive features; no migration, no dependency, no contract change, engine default untouched.
  - Did: F3 `services.swap_candidates` + `/my/swaps/candidates/` + per-block buttons + live swap status on My timetable (`4880701`, `6ef28b8`, `8221e57`); F4 `bench_engines.promotion_status` + writer-only `/bench/` page (`5ebb02d`, `e4ac2fc`, `9b237da`); F10 `teacher_daily_cap_min` soft rule default-OFF wired through resolve/form/panel (`44947f4`, `0f19cfc`, `13ef1f6`); RELEASE_RC O1 citation fix (`edf5054`).
  - Verify: fast gate **2208 passed / 10 skipped**; check/makemigrations/ruff/diff-check clean; 24 new tests across `tests_e2e/test_swap_marketplace.py`, `tests_e2e/test_bench_promotion.py`, `tests_e2e/test_daily_cap_rule.py`.
  - Deliberate contract extension: S14's pinned `runtime_weights()` dict gains `teacher_daily_cap_min: 0` — same move as the buffer's addition; goldens byte-identical at default.
  - Next: the council backlog is DONE (F1>F5>F3>F4>F10 all shipped; F2/F7/F8 deferred, F9/F6 vetoed). Owner gates: push, `APPROVE MERGE r0 → main`, tag `pilot-v0.1-rc1` (retarget the SHA to the newest verified commit). Human P96 gates unchanged.
  - Contract drift: none.
  - Risk: swap sweep is O(blocks) per published snapshot — fine at pilot scale; promotion streak needs scheduled `bench_engines` runs to accumulate evidence.

- 2026-11-21 (five-agent council + F1/F5, ZCode/GLM executor) — additive features; no migration, no dependency, no contract change, engine default untouched.
  - Council: 5 seats (product/UX, feasibility, safety, daily-user, strategy) ranked 10 candidates. Approved order F1>F5>F3>F4>F10; vetoed multi-campus + W31 wiring; deferred copilot/calendar/PWA.
  - Did: F1 `services.explain_block` + `/drafts/<pk>/explain/` + failed-drop "Why?" link + `draft_move` explicit `to_room` honored first (commits `0ba30a8`, `64b3ff8`, `a588166`); F5 `services.publish_scorecard` + `/publish/<pk>/scorecard/` + Readiness link (`b6fc8c2`, `b1122a7`, `d57c99e`).
  - Verify: fast gate **2184 passed / 10 skipped**; check/makemigrations/ruff/diff-check clean; 18 new tests in `tests_e2e/test_draft_explain.py` + `tests_e2e/test_publish_scorecard.py`.
  - Override (A0): test commits exceed 100 lines as single logical units (12- and 6-test files) — accepted to keep each feature's pins together.
  - Next: F3 swap marketplace, then F4 promotion dashboard, F10 rule-builder; push/merge/tag still awaiting owner approval.
  - Contract drift: none.
  - Risk: explain sweep cost grows with room count (7 days × 20 slots × N rooms `can_place` calls, in-memory only — fine at pilot scale).

- 2026-11-21 (post-signoff reconcile, ZCode/GLM executor) — fast-forward only; no merge to `main`, no migration, no contract change.
  - Did: fast-forwarded `r0-secure-baseline` `347f3be` → `f9133b6` from the isolated Batch 2/3 clone after proving the uncommitted Batch 2 artifacts here matched the clone (stash backup `pre-reconcile backup before ff to f9133b6`); restored + committed the Batch 3 verify/signoff docs; fixed the last O1 citation in `RELEASE_RC.md`; O3 header-wrap + O4 `?v=3` cache-bust. Commits `5f3bbc0`, `31ef169`.
  - Verify: standard block all green — check, `makemigrations --check`, `ruff`, `git diff --check`; fast gate **2166 passed / 10 skipped** (matches `BATCH3_DUAL_SIGNOFF.md`); 76 batch-acceptance + 51 UI/term tests; `pilot_dry_run.sh` PASS.
  - Next: owner decisions — `APPROVE MERGE r0 → main`, push, tag `pilot-v0.1-rc1`; then human P96 gates (department CSVs, lab timings, ERP contact, `BACKUP_REMOTE`, signed P95).
  - Risk: `main` still 89 commits behind; origin not yet pushed.
  - Contract drift: none.

- 2026-11-19 (Batch 2 — integration + pilot rehearsal, Cursor executor) — A5 docs + scripts; no merge, no migration.
  - Did: `MERGE_PLAN.md`, `pilot_dry_run.sh`, `fixtures/pilot_rehearsal/`, `BACKUP_REMOTE.template`, `go_nogo_v2_EVIDENCE.md`, `deploy_staging.md` §7 + `test_pilot_dry_run_script.py`.
  - Verify: `BATCH2_HANDOFF.md` (standard block + deploy/pilot tests).
  - Next: **Opus verifies Batch 2** → `BATCH2_VERIFY_OPUS.md`; then Batch 3 (Sonnet).
  - Risk: `BACKUP_REMOTE` and pilot CSVs human-only; merge not executed.
  - Contract drift: none.

- 2026-11-19 (Batch 1 of `docs/prompts/MASTER_PRODUCTION_FINISH_3BATCH.md`, Opus executor) — cross-lane, A0-ordered; no migration, dependency or contract change.
  - Did: `/metrics/html/` (writer-only), `/share/<token>/` sessionless student timetable on the widget token, in-place meeting edit in the term editor, `/export/csv/excel-safe/` companion. Commits 56c1342, fb54790, c78351f, 49b3b01 + docs.
  - Verify: fast gate + `manage.py check`, migration drift, `ruff check .`, `git diff --check` — outputs in `docs/prompts/batch_runs/BATCH1_HANDOFF.md`.
  - Next: Cursor verifies Batch 1 (`BATCH1_VERIFY_CURSOR.md`); Batch 2 only after all PASS.
  - Risk: `/share/` is a new unauthenticated surface; the TimestampSigner token carries the roll number in readable form (same as `/widget/`). Contract drift: none.

- 2026-11-04 (W31 Scheduler planning experiment — Harness-driven) — cross-lane,
  solver-only, additive; no migration, no timetable-contract or engine-default change.
  - Did: added `solver/allocation_types.py` (pure-dict neutral request: tasks of any
    duration, resources with capacity/availability, capability tags, dependency DAGs,
    deadlines/priorities) and `solver/allocation.py` (interval CP-SAT, 1 worker + fixed seed).
    Frozen Session/Room/ChangeRequest and Solver.solve() untouched; `optimize=False` stops
    at the first complete assignment; a timeout returns status unknown with no assignments.
    Work is committed as three small commits (`f23aec6`, `bf17bd0`, `3e52aa3`) so review can
    land one module at a time; the earlier single `77d895e` was split after the Harness PR
    review asked for it. `solver/test_allocation.py` is the A2 lane's file — flagged
    to the owner in the Harness PR.
  - Verify: `python3 -m pytest solver/ -q` → 202 passed (previous tip 183 + the 19 new);
    `python3 -m ruff check solver` → clean. Named lanes' goldens untouched by construction.
  - Next: the A2 owner should decide whether allocation_types/allocation.py stay in this
    repo (the Harness ADR cites them by path, no vendoring — this repo has no LICENSE file).
  - Risk: additive new contract; nothing reads it inside this project yet, so drift risk is
    contained to the new module itself. A0 stamp still required to freeze the shape.
  - Contract drift: none. Timetable contract, goldens, engine default and export bytes untouched.

- 2026-10-30 (later; per-department publish — the parked owner decision) — cross-lane; no
  migration, no solver-contract change, goldens untouched.
  - **The parked blocker was stale.** The 2026-10-23 entry says this "needs the other
    departments' placements as fixed busy slots — a solver-contract change (risk 7c)". The
    frozen request has carried `fixed_assignments` all along (the `_REQUEST_KEYS` tuple in
    `solver/types.py`; the state constructor in `solver/solver.py` seeds the busy maps from it;
    `solver/cpsat_engine.py` checks `fixed_state.can_place`; `scheduler/assignments_api.py` already
    injects a draft's untouched rows). What was missing was the publish path — every publish
    solved the WHOLE DB into one department's version.
  - `publish_version(..., department_scoped=True)`: targets = what this department owns
    (`publish_scope.owns` — a merged session belongs to the lexicographically first of its
    departments, so exactly one snapshot contains it); reservations = the sibling published
    versions' rows for sessions they own, projected into the frozen fixed shape. `D2` holds:
    the scoped publish writes only its own version's rows.
  - `validate_draft(version, cross_rows=...)` sweeps the neighbours too, so a repaired draft
    landing on a live room/time is refused; `semester_lock` (new, in `scheduler/dblocks.py`) is taken
    before `term_lock` — a split publish READS snapshots other split publishes replace.
  - `/publish/` keeps whole-term `Publish` as the default and adds `Publish dept only`
    (own idempotency key; a shared key would replay the first publish instead of the second).
  - Evidence: `scheduler/test_publish_scope.py` (6), `scheduler/test_department_publish.py` (9,
    incl. the negative control: the naive split double-books ONE shared room, the scoped publish
    does not), `scheduler/test_department_publish_ui.py` (3), +1 lock test, +2 in
    `scheduler/test_incremental_refresh.py`.
  - Also corrected: "P30 scoped refresh is likely blind" — the injection existed, was simply
    untested; now pinned.
  - Named verify: fast gate **2,120 passed, 10 skipped, 100 deselected in 225.39s, exit 0**;
    `ruff check .`, `manage.py check`, migration drift, `git diff --check` clean.
  - **On the runner** (push + `full_suite=true` dispatch, the first with this feature): run
    41176360075 went RED on `tests_e2e/test_docs_pins.py` — 1 failed / 2,207 passed (SQLite) and
    1 failed / 2,204 passed (Postgres); every other test including the slow matrix passed. Cause
    was prose, not code: the CHANGELOG cited a tuple and a method in the `path::name` form the pin
    reserves for functions, plus two bare filenames. The gate had passed only because it ran
    *before* that prose was written. Fixed in a93a732; re-dispatch **41178705331 is GREEN** —
    SQLite 2,208 passed / 20 skipped in 24m36s, Postgres 2,205 passed / 23 skipped in 28m54s, so
    `semester_lock`'s Postgres branch (the vendor test asserts it returns True inside a
    transaction) executed for real.
  - Next: the remaining owner decisions are unchanged — a sessionless public student page, an
    HTML `/metrics/` surface, provenance inside export bytes (P62 needs an A0 sign), the L-3
    Excel-safe companion download. Per-department publish is CLOSED.
  - Contract drift: none. Frozen contracts, `solver/`, `export/` bytes and the engine default
    untouched.

- 2026-10-30 (owner-requested gap closure; verified the project's claims instead of trusting
  them) — cross-lane; the first migration since 0032, no solver or contract change.
  - **The 100 `slow` tests had never run in CI.** `${{ ... 'schedule' && '' || '-m "not slow"' }}`
    always took the fallback (`''` is falsy), so every event deselected them, nightly included;
    five test files' comments claimed otherwise. They pass locally (99 passed, 1 skipped,
    321 s). Workflow is now one fast step + one full step per job, gated on
    `schedule || inputs.full_suite == true`; `schedule` only checks out `main`, so proving a
    branch takes `gh workflow run CI --ref r0-secure-baseline -f full_suite=true`
    (`docs/runbook.md`). Five pins in `tests_e2e/test_ci_workflow.py`.
  - **Feed-link revocation closed** (last open security-audit item): `scheduler/models_feed.py`
    + migration `0033`, sha256-only, enforced inside `teacher_from` / `room_from` / `feed_for`;
    `/settings/feeds/` and a control beside the `/rooms/` link, audited `feed_revoked`.
    `scheduler/test_feed_revocation.py` (9) + `tests_e2e/test_feed_revocation_ui.py` (9).
  - The P62 machine-clean pin now derives from `export/*.py` (it never covered `enhanced.py`,
    the H-1 module). Room pickers on `/exams/` + `/schedule/edit/` are searchable datalists
    (`partials/room_picker.html` + one `room_datalist.html` per page). `scripts/test_fast.sh`,
    `scripts/quickstart.sh`, `scripts/deploy.sh` resolve an interpreter (`SCHED_PYTHON` override) instead of
    assuming `python` — `scripts/sched_python.sh`. The first version trusted a bare `python`
    unprobed and CI run `41085644142` refuted it on the spot: ubuntu ships `/bin/python` with no
    packages, so the push run failed on exactly the interpreter the resolver was meant to skip.
    Every candidate is probed now; the runner's case is pinned in `test_python_resolution.py`.
  - `/audit/` chain cost was MEASURED at 40 ms/6,672 rows and deliberately left uncached (a
    count+pk keyed cache would hide an in-place edit of an old row). Docs corrected: the
    "poor cost" filing, the CHANGELOG gap for all 22 commits since 2026-10-26, and the stale
    "push trigger does not work" note below.
  - Named verify: fast gate through the real entrypoint
    (`SCHED_PYTHON=/Users/user/1/bin/python scripts/test_fast.sh`)
    **2,098 passed, 10 skipped, 100 deselected in 194.88s, exit 0**; a second full run reported
    **2,094 passed, 14 skipped** — the four `test_backup_script` cases skip when no permissive
    `sqlite3` build can be compiled, so that count moves with the environment (pre-existing, not
    caused here). Slow suite 99 passed / 1 skipped separately. `manage.py check`, migration
    drift, `ruff check .`, `git diff --check` clean. Commits `f89fa11`, 23eecd8, 81f0955,
    a577e96, ffcb516 plus the docs commit — pushed and proven on a runner since: push run
    `41088058513` green, then `gh workflow run CI --ref r0-secure-baseline -f full_suite=true`
    → run `41089537598` green with the full step (SQLite 20m10s, Postgres 27m54s, bench
    1m10s) — the first run in the project's history to execute the `slow` matrix in CI.
  - Next: the remaining owner decisions are unchanged apart from the closed revocation item —
    a sessionless public student page, an HTML `/metrics/` surface, provenance inside export
    bytes (P62 needs an A0 sign), per-department publish (needs the fixed-busy-slot proof).
  - Contract drift: none. Frozen contracts, `solver/`, `export/` bytes and the engine default
    untouched.

- 2026-10-27 (owner-requested UI polish + motion; frontend-design skill) — frontend/CSS only;
  no markup contract, model, migration or dependency change.
  - Motion layer appended to `static/css/ui-polish.css`: timing/elevation tokens, a staggered
    page entrance, button lift/press, pointer-only card hover elevation, a growing sidebar
    active rail, message slides, command-palette spring, SVG chart bars that draw in, heat bars,
    an `htmx-added` fragment fade, a drag-over pulse, thin scrollbars and a print reset that
    forces full opacity. One `prefers-reduced-motion` block sets every duration to ~0.
  - Finish: a serif display face (Iowan/Palatino/Georgia, no webfont fetch) for the brand and
    page titles, a faint indigo canvas wash painted as a body background, tabular figures, and
    dashboard cards as flex columns with footered quick actions so the empty "today" card reads
    deliberately. Stylesheet cache keys bumped to `?v=2`.
  - Verified in Chrome: reduced-motion computed duration 1e-06s with opacity 1, chart bars report
    `animationName=bar-grow`, body wash present, light/dark/mobile/palette screenshots reviewed;
    accessibility + DOM-smoke + assistant suites pass.
  - Named verify: fast gate **2,051 passed, 14 skipped, 100 deselected in 182.84s**; ruff /
    `manage.py check` / migration drift / `git diff --check` clean.

- 2026-10-27 (owner-reported "cannot generate a schedule to print") — cross-lane; no model,
  migration or solver-contract change.
  - `parse_day_range()` reads "from monday to wednesday" / "mon-wed" (normalised order) and a
    range question now runs `range_schedule()`: per-room, per-day free ranges (merged windows
    minus placed blocks) for the days asked. Availability detection now runs before the solve
    verb, so "generate a schedule of available rooms" is an availability answer, not a 29 s
    dry run.
  - New print view `/assistant/availability/print/?from=0&to=2` (writer-only, default Mon-Fri):
    a print-ready sheet of room / type / seats / one column per day, a Print button, and the
    published-vs-visible caveat. The chat's stat chart links to it ("Open printable schedule").
    Chat and sheet share `range_schedule()`, so the link cannot disagree with its target.
  - Prompt rule: when facts carry `print_url`, quote that relative path exactly — never add a
    domain (the first live run produced `https://example.com/...`) — and never say the
    assistant cannot generate schedules.
  - Live: the owner's question now answers "90 rooms free Mon/Tue/Wed, 2248.5 room-hours" with
    the correct relative link; the sheet renders 90 rows with seats and per-day free ranges.
  - Named verify: new **16 passed** across bridge (12) and assistant wiring (4); fast gate
    **2,051 passed, 14 skipped, 100 deselected in 186.27s**; ruff / `manage.py check` /
    migration drift / `git diff --check` clean.

- 2026-10-27 (owner-reported day-level "no access" answer) — cross-lane; no model, migration
  or solver-contract change.
  - A question naming a weekday but no clock time ("which slots are available on the
    Wednesdays and in which rooms") matched no engine topic, and the model still refused
    despite the digest. Two fixes: `parse_day()` accepts plural weekdays and a day+slot-word
    question now runs **day-level availability** (free ranges per room = merged windows minus
    placed blocks, rooms with free time, free room-hours, that day's block count, free-time
    patterns with room counts), and ADVISORY_RULES now states the digest *is* the access —
    never reply that the assistant lacks access, name the missing field instead.
  - Overlapping windows (freshers/seniors rows) are merged before subtracting blocks, so the
    same room is not reported twice; the stat chart carries rooms-free, room-hours and
    published blocks, keeping a sparse snapshot visible.
  - Live: the owner's exact question now answers with 53 rooms free 08:00-18:00, 34 free
    11:00-17:30, 3 free 11:00-14:00 on Wednesday, plus the "published snapshot holds only 19
    placed blocks for 448 sessions" caveat; chart stats 90/90 rooms, 760 room-hours, 0 blocks.
  - Named verify: new **27 passed** (engine bridge) + assistant wiring **5**; fast gate
    **2,044 passed, 14 skipped, 100 deselected in 183.74s**; ruff / `manage.py check` /
    migration drift / `git diff --check` clean.

- 2026-10-27 (owner-reported "assistant has no access to rooms/teachers") — cross-lane; no
  model, migration or solver-contract change.
  - Root cause: the chat prompt carried only an optional snapshot, so any inventory question was
    answered with "I don't have access". `engine_bridge.data_digest(user)` now attaches a bounded
    (12,000-char), department-scoped catalogue on **every** turn: counts, room code/name/type/
    capacity/home dept, teacher names, course code/title/teacher, the published label **with its
    placement count**, and the newest draft's count/date when it is newer. ADVISORY_RULES says to
    answer from the digest and never invent rows.
  - New `availability` engine topic: a weekday + clock time (12h or 24h; duration parsed, 60 min
    assumed when absent) computes free rooms (assignment overlap + room windows, solver's
    Mon-Fri 08:00-18:00 fallback) and free teachers, plus course-keyword matches with their placed
    slot. The stat chart shows rooms/teachers free **and the published placements** so a sparse
    snapshot is visible even if the model omits the caveat; the summary and facts carry the same.
  - Live on the dev DB (published `2026-ODD/CSE` holds 19 blocks for 448 sessions): the owner's
    "python on Wednesday 11:00" question now answers with 90/90 rooms and 73/73 teachers free
    **and** "19 of 448 sessions placed", and "no stored course matches python"; "who teaches
    databases" lists the teacher/sessions from the digest; "how many rooms and teachers" answers
    90/73. No timetable write occurs on any of these paths.
  - Named verify: new **29 passed** (bridge 24 + assistant wiring 5); fast gate **2,041 passed,
    14 skipped, 100 deselected in 181.60s**; ruff, `manage.py check`, migration drift and
    `git diff --check` clean.

- 2026-10-27 (owner-supplied OpenRouter key; engine-backed assistant answers) — cross-lane; no
  model, migration or solver-contract change.
  - `scheduler/engine_bridge.py`: question → real engine call → deterministic summary + `ai.visuals`
    chart. Topics: utilisation, capacity, clashes, week grid and a **dry-run solve**
    (`solve_current(solver_request_from_db(scope))`, department-scoped for HODs; the pending queue is
    not applied). It performs no writes — the prompt carries `saved=false`, and apply/publish stays in
    Reschedule/Publish.
  - `chat_service` accepts an `engine=` result: its facts enter the turn as a read-only ENGINE RESULT
    and ADVISORY_RULES now says to quote them (and that no write path exists). `save_assistant_exchange`
    persists the artefact as a `tool`/`engine` message so the chart survives reloads; the stream pushes
    the same spec as a `visual` SSE event before `done`. `_visual_spec` delegates to the bridge, so the
    toolbar, downloads and chat share one implementation.
  - Live on the dev DB (448 sessions): utilisation answer 0.01 s, dry run 28.8 s → 446 sessions placed,
    2 unplaced, score 2102; the model quoted those numbers and the chart rendered in-thread; versions
    1,022-assignment snapshot unchanged (9 versions / 1,022 rows before and after). BYOK credential is
    OpenRouter `openai/gpt-4o-mini` encrypted under `SCHED_CREDENTIAL_KEY`; no key value is in the repo.
  - Named verify: new **19 passed** (bridge 15 + assistant wiring 4); fast gate **2,031 passed,
    14 skipped, 100 deselected in 184.37s**; ruff / `manage.py check` / migration drift / diff clean.
- 2026-10-26 (live run of the university dataset → two role holes closed) — cross-lane; no
  model or migration change. Committed as `d5ec4a8` (dataset) + `ccc1b5c` (gates) and pushed
  to `r0-secure-baseline`; CI run `40447268533` green on all three jobs (SQLite, Postgres,
  bench) on the pushed head — dispatched by hand, as ever, because the push trigger is still
  evaluated from `main`'s copy of the workflow.
  - Ran the project end to end on a throwaway DB (`/tmp/e2e_nust.py`, `/tmp/e2e_roles.py`,
    `/tmp/e2e_write_matrix.py`, all scripts throwaway, nothing touching the dev DB):
    seed 43 rooms / 306 sessions / 27 sections / 24 teachers → real importers (0 rejected)
    → publish **305 of 306 placed**, 1 conflict, ~13 s → `/api/v2` paged read-back 305/305
    → CSV 16,542 B / ICS 305 events / print PDF 30,304 B / enhanced 16,665 B + 77,622 B →
    independent overlap scan 0 room/teacher/section double-bookings → 20 pages all 200
    (dashboard 227 KB, `/grid/` 180 KB).
  - **H-4:** the write *role* lived only in `SecurityMiddleware`, which is inert when
    `SCHED_REQUIRE_LOGIN` is off. Live, a teacher `POST /publish/<draft>/` got **204** and the
    snapshot moved. Fixed by `@require_write_role(refusal="html")` on the ten timetable writes
    (GET/HEAD/OPTIONS pass through so the pinned 405-on-GET contracts still hold), refusal
    audited as `authz_denied`.
  - **H-5:** four add forms (`/rooms/`, `/sections/`, `/windows/`, `/sessions/`), four
    `*_delete` views and `/schedule/edit/term/save/` never consulted `role_of` — they used
    `_can_write(request)` to decide whether to *render* a Delete button, which refuses nothing.
    A teacher created a room/section/window/session, deleted one of each, and renamed + re-dated
    a Term (moving every dated occurrence). All nine view-gated; writer round-trip re-proved.
  - **The pin was part of the bug:** the guard-scan test held a hand-written view list and
    counted any `_can_write` in the body as a guard. It now derives the list from the URLconf,
    accepts only a refusal that precedes the first write, and every allow-list entry
    (`inbox`, `setup_wizard`, `settings_person_create/update`) must name a behavioural test
    that exists. `tests_e2e/test_writer_role_at_the_view.py` is 25 tests (19 routes × 403,
    writer positive control, audited refusal, row-count invariants, the scan).
  - Dataset fix found by publishing, not reading: labs were sized for a whole 45-student
    section against 30-seat labs → 36 sessions unplaceable. `LAB_BATCH_SIZE = 30`, labs seat
    36/50, `capacity_needed()` buffers only merged rows, and
    `test_every_session_has_a_room_that_can_actually_hold_it` pins the invariant.
    `docs/nust_fall2026_dataset.md` and `fixtures/nust_fall2026/*.csv` regenerated.
  - Three tests had to be re-signed in (they pinned validation behind a gate that did not
    exist): `scheduler/test_official_drill.py::_post` carries a superuser, and
    `test_window_form_rejects_an_impossible_range` / `test_a_session_cannot_be_created_with_no_sections`
    use the module's `signed_in_admin`.
  - Verify: fast gate **1,939 passed, 14 skipped, 100 deselected**; `manage.py check`,
    migration drift and `ruff check .` clean. `git diff --check` flags the regenerated fixture
    CSVs' CRLF — that is `csv.writer`'s line ending and the committed files already use it.
  - Next: owner decisions unchanged (room-token revocation list, a truly public tokenised
    student page, `/metrics/` HTML surface); pilot inputs still human-gated.
  - Risk: the nine new refusals are a behaviour change for any caller that was writing with a
    teacher role in dev posture — that write was never intended to work.
  - Contract drift: none. Solver, engine choice, frozen contracts, `export/` bytes untouched.

- 2026-10-26 (push + CI, security + UI/UX) — `8a72dc3` (security), `a2926f9` (UI/UX),
  `c626ce0` (schedule pin) pushed to `r0-secure-baseline`; CI run `40372080077` green on all
  three jobs (SQLite, Postgres, bench) on the pushed head. Every M/L finding from
  `docs/superpowers/specs/2026-10-26-security-audit-findings.md` is closed; the UI walk is in
  `spark-output/check/scheduler-design-review-2026-10-26.md`.
  - **The push trigger still does not fire** (it is evaluated from `main`'s copy of the
    workflow). The green result came from `gh workflow run CI --ref r0-secure-baseline`, as
    before — do not read it as proof that a branch push triggers CI.
  - Next: owner decisions on the room-token revocation list and a truly public (tokenised)
    student page; the human-gated pilot inputs are unchanged.

- 2026-10-26 (security remediation) — cross-lane; no model or migration change. Uncommitted at
  hand-off (no push): the fixes are written, tested and green, not published.
  - Fixed H-1 (stored XSS in the enhanced export + session-code format rule at every write),
    H-2 (seven services took only a pk — a CSE HOD could publish/archive/delete a MECH row;
    `_require_dept_scope` now answers 404), H-3 (`preview`/`apply` planned against whichever
    department published last, and the repair form named that foreign term), M-2 (webhook POSTs
    followed redirects after URL validation), L-4 (`ALLOW_PRIVATE_LLM_BASE_URL` was honoured at
    save time only, so an opted-in local model failed on first use), L-1 (`/skills/<teacher>/`
    read another department's qualifications), L-7 (`ui:request_create` missing from the
    middleware allow-list — teachers could not file a request in production).
  - Full write-up, evidence and the **open** items: `docs/superpowers/specs/2026-10-26-security-audit-findings.md`.
    Notably **M-3** (a GET on `/export/csv/` re-solves the whole DB when nothing is published)
    was gated on a write role and **reverted**: `test_live_draft_fallback_only_solves_own_sessions`
    pins the department-scoped teacher path on purpose, so who may solve is an owner decision.
  - Verify: fast gate **1,886 passed, 14 skipped, 100 deselected in 169.10s**; check / migration
    drift / ruff / `git diff --check` clean. Two widget tests were time-of-day flaky (passed
    only before 09:00 Monday) and now freeze the clock.
  - Cloud scan: **not run** — `qodersec scan` needs `QODER_SDK_ACCESS_TOKEN`, absent here. Local
    L2/L3 reviews found nothing beyond the manual pass; no clean-cloud claim.
  - Follow-up (same day): every filed medium/low was closed — M-1 (room tokens writer-only),
    M-3 (draft solve is a writer tool; scoping pins re-pointed at a department HOD), M-4
    (`/schedule/` occurrences paged), M-5 (`/audit/` admin-only + a verification ceiling),
    L-3 (spreadsheet formula prefixes neutralised in the enhanced CSV), L-5 (seeders refuse a
    live DB), L-8 (`prune_tool_usage`), L-9 (curated failure text), L-10 (honest share copy),
    L-6 (documented `SCHED_TRUSTED_PROXIES` requirement).
  - UI/UX walk (10 categories, all `ui:` routes probed as an admin): searchable session
    pickers (110 KB -> 63 KB on the term editor, 68 KB -> 30 KB on exams), `hx-confirm` on the
    four row deletes, audit link admin-only, disruption history scoped + paged,
    `/sessions/partial/` paged, `/shadow/` engine imports deferred. Report:
    `spark-output/check/scheduler-design-review-2026-10-26.md`.
  - Final verify for both passes: fast gate **1,913 passed, 14 skipped, 100 deselected in
    172.36s**; check / drift / ruff / diff clean. Still uncommitted — no push.
  - Next: commit/push when the owner asks; remaining owner decisions are the room-token
    revocation list and a truly public (tokenised) student page.

- 2026-10-26 (push + CI) — no code change. The four sessions (`7665001`, `1b7714f`, `a0521be`,
  `9b0446b`) are pushed to `r0-secure-baseline`; CI run `40330058419` green on all three jobs
  (SQLite, Postgres, bench) on the pushed head.
  - **The push trigger does not work and never did.** ~~`b308290` added `r0-secure-baseline` to
    `on.push.branches`, but GitHub evaluates a push trigger from the **default branch's copy**
    of the workflow, and `main` still has `branches: [main, master]`. Proof: the push fired no
    run; the green result came from `gh workflow run CI --ref r0-secure-baseline`. So every
    "green CI on branch push" claim before today was a hand dispatch, not a trigger.~~
    **CORRECTED 2026-10-30:** the claim is false. `gh run list --branch r0-secure-baseline` shows
    five `event=push` runs on 2026-10-27 (e.g. `40574273792`), all green on SQLite, Postgres and
    bench — GitHub reads `on.push.branches` from the pushed commit, not from `main`. A branch
    push does trigger CI. What the 2026-10-27 commits did **not** prove is the slow matrix:
    that gate was broken for every event until 2026-10-30 (see the latest handoff entry).
  - Options (owner decision): (a) merge the workflow change to `main` so pushes auto-trigger —
    that lands 25+ branch commits on main, not just the yaml; (b) keep dispatching by hand
    (what actually happens today); (c) a `pull_request` from the branch, which the existing
    `on.pull_request` already supports with no other change.


- 2026-10-26 (follow-up 3: accessibility/wrong-data polish) — cross-lane; no model or migration change.
  - Did: week-grid labs say "lab" in text and in the aria-label (was colour-only); student page
    "Total Hours" now shows real scheduled minutes instead of a course count; availability stopped
    printing `0 · Monday`; the requests queue re-applies its filter after an HTMX swap; the
    llm-keys table gained `.table-scroll` + caption + `th scope`.
  - Verify: fast gate **1,870 passed, 14 skipped, 100 deselected in 171.37s**; check / migration
    drift / ruff / `git diff --check` clean. Two defects were caught by the suite itself
    (`divmod` is not a Django filter; a CHANGELOG citation must resolve) and fixed.
  - Next: only owner-decision items remain from the audit (an HTML `/metrics/` surface, provenance
    inside exported files as an A0 contract change, `/audit/` chain-verify cost) plus the
    human-gated pilot/deployment inputs.
  - Risk: none new.
  - Contract drift: none.


- 2026-10-26 (follow-up 2: live pickers + honest provenance badges) — cross-lane; no model or migration change.
  - Did: `list_filter_options()` feeds semester/department dropdowns from `TimetableVersion` +
    `Term` + `Section` + `Room` (they were frozen at 2024/2025 while the term is `fall-2026`, and a
    stale value filtered nothing because the views treat it as a free label); `/windows/` gained
    per-row OFFICIAL/MOCK badges and a counted header instead of a permanent "MOCK — EDITABLE";
    `GET /settings/profile/` keeps its pinned 405 but renders a real page.
  - Verify: targeted **36 passed**; fast gate **1,870 passed, 14 skipped, 100 deselected in 169.51s**;
    check / migration drift / ruff / `git diff --check` clean.
  - Next: the remaining filed items are owner decisions (an HTML `/metrics/` surface; whether to
    spend an A0 contract change on provenance inside export files). Minor polish list unchanged.
  - Risk: none new. A redirect attempt was reverted because `test_get_cannot_mutate_profile` pins
    the 405 — the pin was correct.
  - Contract drift: none.


- 2026-10-26 (follow-up: pagination + export provenance) — cross-lane; no model or migration change.
  - Did: `views_ui.paginate()` + shared `partials/pager.html` now page `/sessions/`
    (181 KB -> **45 KB**, HTMX swap into `#sessions-grid`), `/publish/` placements and
    `/students/` at 50/page; the dashboard fragment deliberately stays whole (no pager
    target). Provenance: the audit asked for MOCK inside CSV/ICS/PDF — that collided with
    the existing **P62 A0 pin** (`test_export_bytes_stay_machine_clean_by_design`: a CSV
    comment line breaks parsers, P55 shapes frozen), so I reverted the byte change; the
    label now goes to the human-facing surfaces only (`/print/card/` and the digest email
    body) while downloads/attachments keep their exact bytes.
  - Verify: targeted **30 passed** (`test_export_provenance`, `test_list_pagination`,
    `test_phase6_surface`, `test_mock_disclaimers`, `test_weekly_email`, `test_ui_routes`
    export case); fast gate **1,864 passed, 14 skipped, 100 deselected in 166.02s**;
    `ruff check .`, `manage.py check`, migration drift and `git diff --check` clean.
  - Next: `/metrics/` HTML surface, `/settings/profile/` GET 405, `windows.html` per-row
    provenance, semester dropdowns reading live `Term`s — all in
    `docs/superpowers/specs/2026-10-26-ui-audit-findings.md`.
  - Risk: publishing the realistic dataset makes `/publish/` placements the largest paged
    list (1,022 assignment rows today); paging covers it, but the snapshot itself is still
    a human decision.
  - Contract drift: none. Solver, engine default, frozen contracts, `export/build.py` and
    `export/formats.py` bytes untouched (the last two were changed and then reverted).

- 2026-10-26 (realistic dataset + real-size UI audit) — cross-lane; no model or migration change.
  - `manage.py seed_nust_fall2026` (`scheduler/nust_fall2026.py`, `docs/nust_fall2026_dataset.md`):
    NUST NBC BS-CS sem 1-2 codes/titles/credit-hours are real; upper-sem titles are HEC/NCEAC 2023
    core subjects; instructors, rooms and every timing are invented and `MOCK:`-labelled. 43 rooms /
    24 teachers / 27 sections / **306 sessions** for `2026-FALL` (CSE+ECE). `--export-csv` writes
    pilot-format sheets that the real importers dry-run at **0 rejections, 0 capacity warnings**.
    Solve on the shared dev DB (448 sessions): 446 placed, **0 room/teacher/section double-bookings**, 72 s.
  - Auditing at real size exposed three write-breaking bugs: rooms/sections/windows **add forms
    submitted no fields** (inputs had `aria-label`, no `name` — every POST read empty); `export.html`
    used `{% block extra_js %}` which `base.html` does not define, so **"Export Enhanced PDF" threw
    `ReferenceError`**; and a write response returned the `#rooms-grid` wrapper inside the wrapper it
    was swapping (duplicate id, add form destroyed) — write paths now return table-only
    `partials/*_rows.html` and those controls swap `innerHTML`.
  - `/skills/` was **6.5 MB** (a `<form>` + CSRF token per course×teacher cell). Now a summary grid +
    HTMX per-teacher editor `/skills/<teacher>/` (**70 KB**); unticking a course revokes it because
    every rendered course is also posted as `seen_course`.
  - Grid correctness/cost: windows printed a numeric FK and raw `[0, 2, 4]` day lists (now code +
    `day_labels`); the sessions table's unresolvable "Room" column removed; sections delete guarded
    against `id=None` rows (`NoReverseMatch` = latent 500); `.sr-only` added to CSS, captions/`scope`
    on the big partials; `_room_rows()` annotates `n_windows` (was 1 COUNT per room, twice per load)
    and `open_slots()` prefetches its windows.
  - Filed, NOT fixed (see `docs/superpowers/specs/2026-10-26-ui-audit-findings.md`): uncapped
    `/sessions/` (448 rows), `/publish/` placements and `/students/`; `/metrics/` is JSON-only;
    `/settings/profile/` 405s on GET; exported CSV/ICS/PDF and `print_card.html` carry **no MOCK
    provenance**; semester/department dropdowns are hardcoded to 2024/2025 while the term is `fall-2026`.
  - Named verify: targeted **21 passed**; fast gate **1,853 passed, 14 skipped, 100 deselected in 168.29s**; ruff / `manage.py check`
    / migration drift / `git diff --check` clean. Solver, engine choice (heuristic default) and the frozen
    contracts untouched. Pilot data remains human-gated — this is MOCK, not a pilot input.

- 2026-10-26 (CI-green follow-up) — cross-lane; no model or migration change.
  - Fixed the two CI failures from `b5a292d`: `requirements-dev.txt` added to the repo-hygiene root allowlist; `test_docs_pins` stale-claim check made digit-bounded so `1,8xx` counts no longer trip the retired bare-count pin (counts rewritten with a separator).
  - CI `on.push.branches` now includes `r0-secure-baseline`, so a branch push triggers the suite instead of a manual dispatch.
  - `required_room_type` constrained to theory/lab/empty in `rules_api.validate_session`, enforced via create/update service and the write API; matches the solver (which has no meeting placement) and the importer.
  - `build_weekgrid` renders room display names (fallback to code); wired through every grid/reschedule view; the repair room picker shows names.
  - `/assistant/?archived=1` is a paginated, searchable archived list with Restore/Delete and an Active/Archived toggle that preserves the mode in search + paging.
  - Named verify: targeted **22 passed**; fast gate **1,830 passed, 14 skipped, 100 deselected**; check/drift/ruff/diff clean. Then push and confirm both CI test jobs green.

- 2026-10-25 (retention + real-week/ERP rehearsal) — cross-lane; no model or migration change.
  - Retention: `SCHED_CONVERSATION_RETENTION_DAYS` (0 = keep forever) + `manage.py prune_conversations [--days N] [--confirm]`; archived-only, active threads never touched, per-thread audit, settings card shows policy/eligible count.
  - Rehearsal: `manage.py rehearse_week` refuses non-`rehearsal-*` terms, blocks while active webhooks exist unless `--allow-webhooks`, suppresses notifications unless `--notify`, solves/publishes one department, then reads the snapshot back via `/api/v2` with an ephemeral token (revoked) and builds CSV/ICS. `--out` writes report.json/week.csv/week.ics; the snapshot is archived after verification unless `--keep-published`.
  - Real bug fixed: meeting rooms are allowed by the registry but not by the solver contract; `solver_request_from_db()` now excludes `type="meeting"`. One meeting room previously broke every solve with `ContractError`.
  - Evidence (local CSE): 37 assignments, 0 conflicts, API 37/37 match, CSV 2,208 bytes, ICS 37 events, used 4/12 supplied rooms; live snapshot remains 2026-ODD/CSE (3125), rehearsal snapshot archived.
  - Named verify: **18 passed** (retention/rehearsal/scope); fast gate **1,824 passed, 14 skipped, 100 deselected**; checks/ruff/diff clean. Official room names/timings, real ERP target and `BACKUP_REMOTE` remain human-supplied.

- 2026-10-25 (owner-supplied test inventory + remaining non-human-gated work) — cross-lane; no model or migration change.
  - Faculty inventory: owner supplied 7 first-floor rooms + 5 labs (usable 11:00–17:30). `scheduler/faculty_seed.py` + `manage.py seed_faculty_rooms` seed 12 placeholder rooms/names/capacities into CSE with `MOCK:` lab windows (`freshers` + `seniors`), theory rooms open all week. Idempotent; `--update` refreshes placeholders; a conflicting room code is never re-homed. Locally seeded 12 rooms + 10 windows; quickstart and `deploy.sh --seed-mock` call it.
  - Assistant history: 20/page pagination, title search, archived list with audited restore/permanent delete (`services.restore_conversation` / `delete_archived_conversation`). Archived threads stay unopenable until restored.
  - Password reset: `/accounts/password-reset/` uses Django's single-use expiring token; no enumeration; renders a form error when SMTP is unconfigured; 5/hour per-IP cap; login page links to it.
  - Dev setup: `requirements-dev.txt` (runtime + pytest-asyncio/timeout/ruff); README/quickstart use it (closes the UI-review P3 test-setup gap).
  - Named verify: new **17 + 8** passed; existing assistant/settings **55 passed**; check/drift/ruff/diff clean. Actual room names, capacities, official timings and the pilot department remain human-supplied.

- 2026-10-25 (owner-requested deployment readiness + assistant completion) — cross-lane work; no model or migration change.
  - Provider streaming: `ai/providers.py::stream_complete()` decodes SSE for OpenAI-compatible, Anthropic and Gemini under the same netguard/no-redirect/cap/timeout policy as `complete()`; cancellation is polled before every delta.
  - Assistant streaming: `POST /assistant/stream/` emits `token`/`done`/`cancelled`/`error`; `POST /assistant/cancel/` sets the cooperative flag; `templates/assistant.html` renders deltas over `fetch`/`ReadableStream` with a Stop button and normal POST fallback. Partial/cancelled replies are never persisted.
  - One chat policy: `scheduler/chat_service.py` owns the 8,000-char limit, 5 s cooldown, `SCHED_LLM_DAILY_CALLS` budget (default 200), busy lock, credential ownership, bounded history, advisory prompt and persistence. `/assistant/`, `/llm-keys/` try-it and the legacy `/ai/ai/` `chat_with_ai` action use it; the legacy action returns `Deprecation: true` + successor `Link`.
  - Webhook outbox: `/settings/webhooks/` lists the last 50 deliveries; superuser replay goes through `services.replay_webhook_delivery` → `redeliver` (stable delivery id) and is audited as `webhook_replay`.
  - Deployment: `.env` created (0600, gitignored) with fresh secret/credential keys; online backup verified; `scripts/deploy.sh --check` passes. Real `APP_RESTART_CMD`, `BACKUP_REMOTE` and department/lab timing data remain human-supplied. No secrets printed or committed.
  - Named verify: focused **74 passed**; `scripts/test_fast.sh` **1786 passed, 14 skipped, 100 deselected in 156.57s**; check/migration drift/ruff/diff clean. No push or deploy.

- 2026-10-25 (owner-requested AI/security/settings completion pass) — cross-lane fixes, existing uncommitted work retained.
  - Closed the P1 AI findings: `scheduler/ai_scope.py` is the server-owned department scope for advanced tools on all three routes (admin unrestricted; HOD/teacher pinned; missing department refuses; foreign session ids refuse). `detect_scheduling_patterns`/`predict_resource_usage` gained a real department filter. The review dispatcher now takes a separate `decision` field and is owner-scoped (superuser can review anyone), with 404/400 semantics. Legacy tool context uses the real profile department, explicit/scoped-published semester and role; legacy tool session ids are visibility-checked.
  - `get_constraint_analysis` now derives per-code hard counts and weighted soft costs from the public result, or reports `available: false`.
  - Vendored htmx 2.0.0 (`static/vendor/htmx.min.js`, pinned sha256); templates may not load remote scripts/styles.
  - Settings completion: webhook CRUD (URL policy + encrypted secret + superuser writes), account creation with password/username validators and role→group sync, backup/audit status (read-only; warns >7 days).
  - Assistant proposals: deterministic session-targeted same-day-first proposal → `pending_review` Proposal → owner-scoped approve/reject → Reschedule link. No timetable writes. Streaming/true cancellation and chat-path unification landed in the next entry.
  - Named verify: focused 54 passed; `-m "not slow"` **1763 passed, 14 skipped, 100 deselected**; checks/migration drift/ruff/diff-check clean. No model or migration change; no push/deploy.
  - Operational note from the status block: `backups/LAST_BACKUP.txt` is dated 2026-10-15 (>7 days), so the settings page now warns; `BACKUP_REMOTE` is still unset.

- 2026-10-25 (owner-requested settings/admin, dashboard and assistant pass) — cross-lane UI/service work, existing uncommitted feature work retained.
  - New `/settings/` hub: self profile (name + email), password change under `/accounts/password/`, AI/notifications/access/integrations/workspace/feature-flag cards; `/settings/people/` superuser roster (role written to AppUser AND the Django group; self/superuser demotion refused; unknown departments rejected) and `/settings/tokens/` (list/mint-once/revoke, hash-only storage, superuser writes).
  - Dashboard gained Today (course/section/room/substitute, next-up), publication status, needs-attention list and quick actions, all from the existing `_export_saved_assignments` scoped snapshot. Assistant gained an explicit read-only snapshot toggle (bounded, department-scoped, stored as a visible system message), a per-message model picker that refuses foreign key ids, and owner-scoped rename/archive/delete.
  - Named verify: focused 43 passed; `pytest -q -m "not slow"` **1726 passed, 14 skipped, 100 deselected**; `manage.py check`, `makemigrations --check --dry-run`, `ruff check .`, `git diff --check` clean. No model/migration/solver-contract change; no push or deploy.
  - Still open at the time: webhooks were Django-admin-only (since closed in the settings/streaming entries above); scoring/constraint diagnostics placeholder and legacy AI dispatcher issues from `docs/ui-review-2026-10-25/analysis.md` are untouched; SSO/2FA, per-department publish and the human-gated pilot items are unchanged.

- 2026-10-25 (owner-requested Phase 5/6 verification, scoped cross-lane unblock) — audited the pasted report and retained the existing uncommitted feature work.
  - Fixed production swap/identity routing, disconnected form buttons, counterpart ownership, private-swap lookup bypass, API validation/atomicity/attribution, published metadata guards, analytics scoping/median/CSV, error capture recursion/savepoint/dedupe handling, token-limit serialization, atomic engine/revision updates and engine preservation through repairs.
  - Booking/exam reservations serialize on PostgreSQL and honor dated events, recurring meetings and closures; cancelled exams release resources. Rollover is atomic. Student calendars apply actual dated exceptions, widgets use the correct student snapshot and substitute ownership, and the week grid retains its original dictionary contract while adding row semantics and tested keyboard navigation.
  - Named verification: focused SQLite 79 passed / 3 PostgreSQL-only skips; PostgreSQL 90 passed including synchronized publication, booking, token-limit and concurrent-edit proofs. Ruff, Django checks, migration drift and pending migrations pass; the final full-suite result is recorded in docs/phase56_audit_2026-10-25.md. No new dependency or solver-contract change.
  - Readiness correction: v2 supports create/update/decisions, not full entity CRUD; exams are weekly reservations; verify_backup is SQLite-only and does not prove PostgreSQL restore/cutover. Heuristic remains the default. Owner authorized a local commit; no push/deploy is part of this session.

- 2026-10-24 (owner-authorized local Docker release rehearsal) — isolated Phase 1–3 from concurrent Phase 4 work at `75f41b5`.
  - Fixed two real deployment gaps: SMTP settings now read the runtime environment with Django-compatible defaults, and the non-root image owns `/app` itself so cache/log directory creation and management checks succeed. Documented mail variables; added a fresh-process settings regression. No new dependencies or production credential changes.
  - Named verify: SMTP/notification subset **77 passed**; complete original-checkout suite **1676 passed, 4 skipped**; isolated release suite **1674 passed, 6 skipped**; Django checks, migration drift, Ruff and diff checks clean. Rebuilt ARM64 image; all migrations through 0029 applied to a new fictitious Docker database and Gunicorn starts healthy. Live local delivery and timer verification continue in the external test harness; no production host/TLS/rollback claim.
- 2026-10-24 (release CI follow-up) — pushed Phase 1–3 through `e8a6577`; remote CI `40104799450` exposed a stale export fixture on both SQLite and PostgreSQL (coverage passed at 85.41%, benchmarks passed).
  - Fixed `export/test_enhanced.py` to create draft assignments before marking the fixture published, preserving the D2 immutability guard. Added `export` to pytest's default testpaths so local default verification includes the same export suite CI already runs.
  - Named verify: `pytest -q export/` **13 passed**; Ruff and diff checks clean. Production deployment preflight stops at missing `.env`; no production host/restart command or repository deployment environment is configured here. Host details and approved email/webhook test targets were requested while CI ran.
  - Next: commit/push this fixture/discovery correction and rerun remote CI on the resulting revision, then deploy only to the identified production target with its existing configuration and keys.
- 2026-10-24 (Phase 3 owner-authorized completion, cross-lane fixes) — skills, substitutes, draft editing, profiles, scoped solves, features, waste, availability, comparisons and buffer rules.
  - Closed the audit gaps: substitute controls belong to the Apply form; qualification and whole-slot availability are checked, existing substitutes survive repairs, and split-day coverage targets the correct block. Drag edits retain part duration and effective teacher identity; moves and weights lock the draft parent, advance its review revision and reject stale submissions. Published weights cannot be changed through stale editor objects.
  - Owner-authorized additive internal contract: optional `fixed_assignments` carries preserved room/effective-teacher/section reservations into BOTH engines; default full-solve shapes and goldens remain unchanged. Weight overrides are context-local. Room features are enforced at publication and retained by extra-class registration. HOD skills/availability/draft tools respect department visibility; comparison and honor-rate reports use substitutes, and malformed compare IDs return 400. Advanced soft terms remain heuristic-only, as scoped; CP-SAT enforces the new hard constraints.
  - Added regression coverage for all 15 audit probes, real rendered-form submission, split parts, zero-valued weights, weekend controls, authorization and atomic rollback. Both-engine reservation/feature tests and real PostgreSQL concurrent-edit tests pass. Applied existing migration 0029 after an integrity-checked backup at `/private/tmp/scheduler-phase3-backup.G1gDc4/before-0029.sqlite3`; all existing data across 42 tables is unchanged, with no pending migration or model drift.
  - Named verification: complete SQLite suite including slow solver tests **1662 passed, 4 skipped** (446.04s); all four skipped cases passed separately: PostgreSQL targeted publication/notification/Phase 3 suite **277 passed**, including both real concurrent-edit tests, and `SCHED_MATRIX_LARGE=1` large-instance checks **2 passed** (109.31s). Django checks, model drift, pending migrations, Ruff and diff checks clean. No new dependencies, push or deployment; owner-requested commit follows these passing checks.
- 2026-10-24 (Phase 2 owner-requested review, fixes and commit; cross-lane work) — inbox, preferences, publish diffs, request threads, reminders, digest and multi-endpoint webhooks.
  - Fixed production login enforcement for personal preferences/inbox/thread replies while preserving timetable write-role and per-request ownership gates; malformed inbox IDs return 400. Thread replies now notify authorized reviewers, and reminder routing uses actual queue authorization instead of stale profile roles. Dry-run reminders create no lazy profiles; conditional cooldown claims prevent overlapping sweeps from duplicating notifications.
  - Publish diffs and weekly digests use the effective substitute teacher; account lookup matches both authorized display names and usernames and excludes inactive users. Publish/repair actor emails honor channel preferences, and keyed publish replays do not resend the actor email. Notification storage failures cannot fail a successful primary action.
  - Webhook fan-out registers all receiver delivery rows atomically before the first POST so interrupted fan-out remains retryable with stable identities. Added request-comment accessibility labeling and corrected the no-SMTP inbox wording. No additional schema migration beyond Phase 2's 0027.
  - Named verify: full suite before review fixes **1556 passed, 2 skipped**; after fixes, non-slow regression suite **1471 passed, 1 skipped, 100 deselected** and isolated PostgreSQL notification/publication regression suite **183 passed**. Added 14 regression cases and strengthened routing/dry-run fixtures; Django checks, migration drift, Ruff and diff checks clean. Slow solver code unchanged; no push/deploy performed.
- 2026-10-24 (Phase 1 extra-class and publication-gate follow-up) — the two reproduced blockers are fixed.
  - Applying an extra-class repair now validates and registers its Session together with the draft assignments and disruption history in one transaction. Preview remains read-only; code collisions and field-limit errors refuse cleanly, and failed snapshot/history writes roll back the new session too. The end-to-end test covers form -> apply -> validate -> publish -> CSV/ICS/PDF/enhanced export -> subsequent repair, preserving the original published snapshot.
  - Pre-publish validation checks room, effective teacher (including substitutes), student section and session overlaps per weekday. It allows back-to-back bookings and same-time split parts on different days, detects nested overlaps, deduplicates repeated section codes, and blocks malformed weekly slots.
  - Named verify: `pytest -q -m 'not slow'` **1418 passed, 1 skipped, 100 deselected**; `manage.py check`, `makemigrations --check --dry-run`, `ruff check .`, and `git diff --check` clean. Added 25 regression cases in `scheduler/test_phase1_publication_gate.py`. Read-only local DB check: zero orphaned draft assignments. No schema or solver-contract changes; changes remain local and uncommitted.
- 2026-10-24 (Phase 1 remaining audit fixes, owner-requested cross-lane work) — default exports, snapshot revisions, immutability and commit-only webhooks.
  - All six export formats share department authorization for default and pinned versions; malformed/missing pins fail closed. Scoped exports filter foreign rows out of legacy whole-institution snapshots, and draft fallback inputs follow the existing session visibility predicate.
  - Assignment instance, queryset, bulk and upsert writes check persisted source/destination versions under parent locks and advance monotonic review timestamps atomically. Published timetable parent deletion is blocked for both instance and bulk cascades. Reviewed revisions are checked again while publication holds the same lock; a competing publication of an empty draft replays the winner instead of overwriting it.
  - Publish state, event and audit commit together. Webhook dispatch uses a robust `transaction.on_commit` callback; enclosing savepoint/transaction rollbacks discard delivery, and dispatch failures leave the durable outbox retryable.
  - Named verify: `pytest -q -m 'not slow'` (temporary caches/logs, local test servers allowed) **1393 passed, 1 skipped, 100 deselected**; `manage.py check`, `makemigrations --check --dry-run`, `ruff check .`, and `git diff --check` clean. Added 80 regression cases in `scheduler/test_phase1_remaining.py`; corrected fixtures and the actual parent-cascade test. No schema or solver-contract changes; slow solver matrices were excluded. Changes remain local and uncommitted.
- 2026-10-23 (follow-up: bench threshold, backstop message, publish drain window) — tested instead of assumed; one earlier claim of mine was wrong and is corrected.
  - Bench gate 100 → 50, calibrated on real data: `bench-latest` from 9 CI runs + the red run's log. The runner is 1.25–1.76× the committed baseline (median case); after median normalisation the worst case ran +11.3% slower than its peers. `wall_s` has 1 ms resolution, so a 20 ms absolute floor (`MIN_EXCESS_S`) stops a 4 ms case reading 8 ms from tripping it; a median slowdown >3× prints `WHOLE-SUITE SLOWDOWN` with the remedy (refresh `bench/baseline.json` from the artifact). Replay: 9/9 real runs pass; a real run with one case 1.6× slower fails; the stale local file (5.3×) hits the backstop. `tests_e2e/test_bench_alert.py` (6), CI pin → `--threshold=50`; risk log 9(b) closed.
  - Gunicorn: under `gthread`, `--timeout` does NOT bound a solve (real 300-session solve, `--timeout 8` → 200 after 23s; `sync` control killed at 8s) — my earlier "120s is crossed at ~600 sessions" was wrong. `--graceful-timeout` is the real limit (SIGTERM drill). Changed 60 → 600 and added compose `stop_grace_period: 630s` (docker's 10s default would SIGKILL first; compose parses it as 10m30s; a real `docker compose stop` was NOT run). Before/after, 450-session publish, SIGTERM at +4s: 60 → cut off, no response; 600 → 200, 450 placed, master exit 0. Pin `tests_e2e/test_gunicorn_timeouts.py`. Cost: a restart with a publish in flight can wait up to 10 min; a bare-metal unit needs `TimeoutStopSec` ≥ 630.
  - NOT done, on purpose: per-department publish. `publish_version` solves the WHOLE DB (`solve_and_store(version)`); `for_department` filters sessions only and keeps every room, so solving departments separately and merging gave ~40 room / ~17 teacher double-bookings on the 3-dept `medium` instance (seeds 41/7/99; whole-DB 0/0) and placed cross-department merged sessions twice. It needs the other departments' placements as fixed busy slots — a solver-contract change (risk 7c), backlog. Same blindness likely affects the existing scoped refresh `solve_and_store(version, department)` (P30): read from the code, not tested.
  - Verification: fast subset JUnit XML tests=1249 failures=0 errors=0 skipped=1 (1248 passed, 1 skipped, 100 deselected), exit 0; `ruff check .` clean. NOT yet run on CI with these changes (workflow edited: needs a push + dispatch).
  - Next: push + CI dispatch to confirm the new gate on a real runner; per-department publish needs an owner decision (fixed busy slots) before anyone builds it.
- 2026-10-23 (backlog burn-down: items 1–8, 49, 50) — pilot-doc fix published; importer, pytest, setup, bench-gate, capacity and archive items closed.
  - Published earlier in the session: pilot-doc grammar fix + pin (`eb622e7`); importer WARN when a merged session exceeds the largest room (`430a6e5`); pytest `-q` in `addopts` + `-q` on the CLI made `-qq` and hid the summary line, removed from `addopts` (`b0e518a`); setup scaffold-key check matches any `django-insecure-` prefix (`023f469`). `AuditLog.request_id` already existed (migration 0021) — that backlog item was stale.
  - Bench gate: `scripts/bench_alert.py::find_regressions` divides each case's slowdown by the median case's, so a uniformly slow runner (the 2026-10-17 false positive) passes while one case slower than its peers fails; a median slowdown >3× fails regardless (whole-suite backstop). ~~CI line unchanged (`--threshold=100`, now relative to the median) — tighten only after real CI runs show the new noise floor.~~ — superseded: threshold is 50 (entry above). Pin: `tests_e2e/test_bench_alert.py`. ~~Wart: the failure output lists per-case deltas even when the backstop caused it.~~ — fixed (entry above).
  - Capacity: measured 450/600/900 sessions = 72s/141s/333s (one run each, seed 41, `solver/gen.py` large ratios scaled) → `docs/capacity_sizing.md`. ~~gunicorn `--timeout 120` is crossed at ~600 sessions and `--graceful-timeout 60` is below the 450 wall; documented, Dockerfile untouched.~~ — WRONG for gthread (`--timeout` never bounds a solve); corrected and fixed in the entry above.
  - AGENTS.md: handoffs dated 2026-10-02 and earlier moved verbatim to `docs/handoff_archive.md` (638 → ~130 lines).
  - Verification: fast subset JUnit XML tests=1244 failures=0 errors=0 skipped=1 (1243 passed, 1 skipped, 100 deselected), exit 0; ruff clean on the new files; CI-workflow + doc pins green. CI run `39982487116` (workflow_dispatch on `d1f9307`) green on all 3 jobs (SQLite, Postgres, bench).
  - Next: still human-gated (pilot data, host `.env`, official timings).
- 2026-10-17 (fix session — discovery via synthetic pilot-package rehearsal) — prefixed `windows_group` sessions were unplaceable.
  - Root cause: `solver/windows.py::allows()` compared provenance-stripped window group vs RAW session group; `import_sessions` enforces verbatim `MOCK:`/`OFFICIAL:` prefixes → every imported windowed session failed `window_violation` (imports were clean, solve placed 0/20). Bare-group fixtures (`dept_seed`, `solver/gen.py`) worked — that's why no suite caught it.
  - Fix: `_strip_provenance()` applied to the session side too (heuristic + CP-SAT share `allows`); regression test in `solver/test_s4_windows.py`.
  - Follow-up (same day): the first doc edit shipped a broken `LAB1` sample (label repeated per segment + two groups in one cell) — `import_rooms.parse_windows` wants the label once at the cell start, one group per row. Corrected in `docs/pilot_data_request.md` + new pin `test_doc_sample_rows_pass_the_real_import_validators` (runs every doc csv block through the real importer validators; would have caught it).
  - Verification: `solver/` 155 passed; fast subset JUnit XML tests=1238 failures=0 errors=0 skipped=1 (1237 passed, 1 skipped), exit 0; post-fix rehearsal with name-aligned groups: 20/20 placed, 0 conflicts; independent lab/wrong-room + outside-window scan: 0 violations.
  - Committed `bb8128f` (5 files, +59/−7), pushed to `r0-secure-baseline`; CI run `39033537619` green (all 3 jobs: SQLite, Postgres, bench).
  - Known quirk (not chased — exit code + JUnit XML are authoritative): full-subset pytest runs print progress but no final summary line to non-TTY output; small subsets print fine.
  - v2 synthetic package validation (post-grammar-fix): dry-runs 12/12 + 20/20 OK; rehearsal 17/20 placed, 3 conflicts — S104 merged 60 → 66 > max freshers cap 60; S117/S118 short on lab space (LAB3/LAB4 capacity 24 < 30 strength, LAB1/LAB2 windows saturated); independent scan 0 violations; shadow vs manual 2 matched/9 moved/1 missing/6 extra. Fix probe (R102→70, LAB3/LAB4→30) re-solves 20/20. Doc fix + pin test committed with this entry (doc pins 2 passed, ruff clean).
  - Next: pilot data still human-gated (SEM1 `seminar` type rejected by contract — use `theory`; group names must match between room windows and sessions — see `docs/pilot_data_request.md`).
- 2026-10-17 (S9, release-engineering pass) — deployment preflight + env completeness + pilot/gate docs.
  - `scripts/deploy.sh` gains `--check` (read-only deployability diagnostic; fail labels `(config)`/`(repo)`/`(db)`); real deploys run the same preflight before the backup. Real gap fixed: `SCHED_WEBHOOK_URL`/`SCHED_WEBHOOK_SECRET` were settings-only (no deployment could configure the webhook) → now `_env`-wired; `.env.example` + `docs/secrets.md` completed to match the code inventory.
  - New docs: `docs/pilot_data_request.md` (P95/P96 ask; CSV headers pinned by `tests_e2e/test_pilot_doc_pins.py`), `docs/s11e_trigger_status.md` (ISSUE-9 trigger UNFIRED 2026-10-17 + exact activation path), `docs/ui_handoff.md` (next UI agent), `docs/deploy_staging.md` §1a/§1b; `docs/runbook.md` mentions `--check`. Term editor tables wrapped in `.table-scroll`.
  - Named verify: fast subset **1236 passed, 1 skipped**; 25 deploy-script tests; ruff clean; CI run `39031567572` green (all 3 jobs) on commit `c19e46d`.
  - Next: human-gated only — host `.env` (`DJANGO_SECRET_KEY` ≥32, hosts) + `APP_RESTART_CMD` + host access (run `scripts/deploy.sh --check` to prove readiness); pilot data (dept rooms/sessions, timings, ERP contact) per `docs/pilot_data_request.md`; S11-E stays behind the ISSUE-9 trigger. UI polish: separate agent (`docs/ui_handoff.md`).
- 2026-10-17 (S8, term editor) — in-app CRUD for the recurrence layer.
  - New `/schedule/edit/` (+ `/schedule/<code>/edit/`): edit term fields; add/delete weekly meetings; cancel/move occurrences (exceptions); add/delete events + closures. Writer roles get forms, anonymous read-only; `/schedule/` links "Edit term" for writers.
  - Writers live in `scheduler/services.py` (8 functions, DomainError→message contract, minted `mtg-<term>-n`/`evt-<term>-n` codes); page + 7 POST-only action endpoints in `scheduler/views_ui.py` / `scheduler/views_ui_urls.py`; UI `templates/term_editor.html`; meeting delete cascades exceptions.
  - Tests: 10 route (`tests_e2e/test_term_editor.py`) incl. writer-vs-anonymous gates (superuser fixture pattern; anonymous hides forms). Named verify: fast subset **1230 passed, 1 skipped**.
  - Next: human-gated items only — host deploy needs `.env` (`DJANGO_SECRET_KEY`, `APP_RESTART_CMD`, hosts) + host access; pilot P95–P100 needs real dept data/ERP contact; S11-E CP-SAT trigger-gated (ISSUE-9). UI polish still parked for a separate agent.
- 2026-10-17 (S4–S7 continuation) — published + backlog burn-down.
  - S4: Session 1+3 work committed + pushed (`9fb11f7`), CI green (`39027377086`). S5: recurrence models registered in Django admin (`9c73db2`).
  - S6: bench gate back to 100% — 50% false-positived on a shared runner (admin-only commit, all six cases uniformly +60–80%, green immediately before/after; runs 39027377086/39027845407/39028182121); `upload-artifact` v4→v7 (`d536147`).
  - S7: occurrence feeds — `export/occurrences.py` (CSV + ICS, midnight-crossing aware, `STATUS:CANCELLED`), routes `/schedule/export.csv|.ics`, page header links. Named verify: **1220 passed, 1 skipped** (fast subset).
  - Next: in-app create/edit UI for terms/meetings/exceptions (S8); host deploy still needs `.env` (human).
- 2026-10-17 (dated recurrence + Fall 2026 MOCK, A1/A2/A3/A5 + A0 audit) — term calendar layer ships, seed-driven.
  - Models `scheduler/models_recurrence.py` + migration 0022 (applied); pure engine `scheduler/recurrence.py`; fixture `scheduler/fall2026_fixture.py` + `manage.py seed_fall_2026` (main: 144/1/1/0/0/0; conflict: room+instructor+student clash + 1 capacity warning 66>60; idempotent, --reset, DEBUG guard); read-only `/schedule/` page (`ui:term_schedule`), nav link added.
  - 51 new tests (`scheduler/test_recurrence.py`, `scheduler/test_fall2026_fixture.py`, `tests_e2e/test_term_schedule_ui.py`). Note: pytest-django forces DEBUG=False in tests → seed tests pass `--allow-production`; guard pinned both ways.
  - Named verify: fast subset **1212 passed, 1 skipped, 100 deselected**; `manage.py check` clean; page probed 200 in empty/main/conflict states.
  - Next: DONE — published to GitHub 2026-10-17 (`9fb11f7`, CI run 39027377086 green); recurrence models registered in Django admin (S5). Remaining: host deploy (needs `.env` — human), UI polish pass (separate agent), occurrence export/edit-UI backlog.
- Older handoff entries (2026-10-02 and earlier: P55–P95, UI phases, S11 kickoff, FaceScope alignment) were moved verbatim to `docs/handoff_archive.md` on 2026-10-23.

- 2026-10-25 (owner-requested project analysis and DeepSeek-inspired UI/UX) — UI/service/QA cross-lane maintenance authorized by the project-wide request. Added a dedicated advisory assistant using existing conversation models, grouped/searchable navigation, mobile focus handling, dashboard department scoping, and typed/safe advanced-tool forms. Existing uncommitted work retained; no model migration or solver-contract change. See `docs/ui-review-2026-10-25/analysis.md` and `verification.md` for remaining gaps and named verification. No push or deployment.

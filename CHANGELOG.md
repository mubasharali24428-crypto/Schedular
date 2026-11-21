# Changelog

Pre-pilot; no tagged releases. Newest first. Audit findings (F-nn) and roadmap items (Rn.n) refer to
`docs/audit_roadmap_2026-10-13.md`.

## 2026-11-22 — the 20x batches: engine advancement (8.1-8.5), workflow automation (B1-B4), new surface (A6/D1/C1/C2) — all default-off or additive

The owner approved the 16-item 20x map; every item shipped as a separate commit,
each with its own tests, nothing pushed (owner gates unchanged). Heuristic goldens
byte-identical throughout (pinned by the golden suite after every engine commit).

**Batch 1 — the CP-SAT engine stops being a shadow (ROADMAP Phase 8, all env-gated
default-off):**
- **8.1 hints** (`SCHED_CPSAT_HINTS`, 7533f90): warm_starts become AddHint calls;
  tolerant intake (minutes or HH:MM); bench evidence: pilot-week cpsat wall
  0.555s -> **0.054s (10x)**.
- **8.2 full objective** (`SCHED_CPSAT_FULL_OBJECTIVE`, 7533f90): all soft.py terms
  mirrored — waste/availability per candidate, gap as span-minus-covered per
  (resource, day), daily-cap as one final-state overrun var, room-change/buffer as
  once-per-adjacent-pair cost vars with fixed rows as always-placed sides.
  Measured: cse-dept score **76 -> 0** when hinted. Pinned caveat: on large
  instances the full model needs a hint to reach feasibility inside the cap —
  the 8.1 -> 8.2 dependency is real.
- **8.3 workers/time** (`SCHED_CPSAT_WORKERS` clamped 1-8, `SCHED_CPSAT_MAX_S`):
  default stays 1 worker + fixed seed (D3 determinism); sweep evidence: workers=4
  cut the cse-dept wall 60s -> **21.7s** at a 60s cap.
- **8.4 LNS** (`SCHED_LNS_PASSES`, 591fdcd): destroy one day/dept/room-type window,
  re-optimize with the CP-SAT engine, keep only strict wins; seed conflicts carry
  through. Parity on the light gen fixtures (never regresses); payoff case is
  tight real-shaped instances.
- **8.5 restarts** (`SCHED_RESTARTS`, 2311cf1): failure-driven reordering behind a
  ContextVar seam in solver.py that is None by default (goldens cannot move);
  crafted greedy-trap fixture: frozen order leaves the small lab-only session
  unplaced, one restart resolves it.
- Bench (ac29f17/431d080): every case records cpsat+hints evidence
  (wall_vs_cpsat_s, hints_green) and an env-gated lns row; the all_green
  promotion rule is unchanged and the engine default stays heuristic (ISSUE-9).

**Batch 2 — workflow automation composed from shipped parts:**
- **B1 auto-repair** (f1010c4): `services.disruption_auto_repair` + POST
  `/reschedule/auto-apply/` — qualified, free substitutes chosen mechanically
  (fewest same-day blocks, then name), draft minted, inbox receipt; uncoverable
  blocks reported, never silent. Never publishes.
- **B4 Pareto panel** (06d5066): `services.pareto_proposals` + POST
  `/drafts/<pk>/pareto/` — every SOLVER_PROFILES preset plus the draft's own
  weights solved from scratch, non-dominated frontier shown, "Use these weights"
  rides the existing audited weights endpoint.
- **B2 autopilot** (78b1d13): `manage.py autopilot_week` — per published
  department: mint draft, solve, lint, scorecard, notify HODs (new `autopilot`
  notify event under the NOTIFY_ON_REPAIR master). Evidence-only; skips
  departments without a live snapshot; refuses under read-only mode.
- **B3 onboarding** (dfeae7b): `manage.py onboard_department --dir <csvs> --
  department <dept>` — the real importers dry-run first (ANY rejection stops the
  line), `--apply --semester` imports, solves, lints, scorecards, prints the
  go/no-go checklist. One command replaces the page-hopping pipeline.

**Batch 3 — new surface:**
- **A6 exam solver** (41e3691): `solver/exams.py` (pure dicts, W31-precedent
  additive-experimental contract, A0 freeze pending) + `manage.py plan_exams`
  (dry-run default; `--confirm` writes through the validated
  create_exam_sitting). Hard capacity/type/window/room/section/invigilator
  overlap; spread objective (a cohort sitting two exams in one day costs 5).
- **D1 quality trend** (a76704c): QualitySnapshot (migration 0035) recorded
  INSIDE the publish transaction; `manage.py quality_trend` prints the series
  and exits 1 on a score drop beyond --alert-threshold (default 10) — the
  numeric guard for the 4-week zero-violation clock.
- **C1 copilot plumbing** (22ba0ac): deterministic `explain` topic in the
  assistant bridge — "why is <code> ..." routes to the F1 explain sweep over
  the caller's newest department draft; bare "why" never touches the engine.
- **C2 PWA + push** (71dc7c5): installable manifest + minimal service worker +
  PushSubscription (0036) + login-gated subscribe endpoints; the preference
  matrix gains an opt-out `push` channel (0037); deliver_notification fans out
  via `services.send_push`, which requires BOTH SCHED_VAPID_* keys and
  pywebpush — without either it skips with an honest reason. **pywebpush is
  deliberately NOT in requirements: adding it needs the A0 dependency sign;
  until then the feature degrades to the in-app inbox.**

**Docs:** `docs/p96_pilot_pack.md` section 4 now names the one-command onboarding
path (B3) and the new weekly autopilot/quality-trend loop.

## 2026-11-21 — Stage 0 shipped: r0 pushed, full CI green on both DBs, merged to main, pilot-v0.1-rc1 tagged

The 10x plan's biggest multiplier is done (`docs/STATUS_10X_PLAN.md` Stage 0). Two
CI-only gaps were root-caused and fixed on the way — both invisible locally because a
dev checkout carries a migrated, seeded `db.sqlite3` while a fresh CI checkout did not:

- **The SQLite CI job had no migrate step** — `test_pilot_dry_run_script` failed with
  "no such table: scheduler_room" (runs 44880039947 / 44883524805). A temporary
  table-count probe (run 44887080856, uploaded artifact) proved tables=0 from the very
  first test: the step had simply never existed on that job, and pytest's real order
  (alphabetical across suites) is why ~1,600 tests ran before the script test. Fixed:
  both test jobs migrate the configured DB (`3fd9327`), pinned in
  `tests_e2e/test_ci_workflow.py`.
- **The live_db drills then ran for the first time and needed a seeded configured DB**
  ("no published version in backup", run 44889386572) — they had always skipped silently
  on the fresh checkout's empty file. Fixed: the SQLite job migrates AND seeds (`507481f`),
  pinned alongside the migrate step.
- Also surfaced by the first CI run: `scripts/pilot_dry_run.sh` swallowed a crashed import
  under `set -e` (`41c3f0a`) — a non-zero import now echoes everything it captured before
  failing, which is what made the root cause visible at all.

Full CI green on `r0-secure-baseline` at `507481f` (run 44891125766: SQLite full suite
including the slow solver matrix, Postgres, bench). Merged to `main` (`d86909e`), with
post-merge CI green (run 44893764152), and tagged `pilot-v0.1-rc1` on the verified SHA
per `docs/RELEASE_RC.md`. Deploy itself remains gated: `scripts/deploy.sh --check` fails
closed on `APP_RESTART_CMD` (a target-host value) and the P96 human inputs
(`docs/p96_pilot_pack.md`) are unmet.

Named verify: full CI matrix green on the pushed head and on `main`; the tag resolves on
origin to `507481f`; `scripts/pilot_dry_run.sh` PASS; check / `makemigrations --check` /
ruff clean.

## 2026-11-21 — Recommendations 1.1–1.10 finished: pre-publish lint, AI throttle, signed-share completion, v1 usage counter, wire-level webhook proof

The 10-item recommendations table audited and finished: four items were already shipped
and only needed verification (1.2 extra_class, 1.3 export version picker, 1.4 rules API
served, 1.5 assistant thread persistence — each pinned by existing tests); six got their
missing half. One migration (0034), no new dependency, no frozen-contract change.

- **1.7 — Pre-publish lint** `services.lint_draft` runs `recurrence.build_report` over a
  draft's weekly pattern (each assignment expanded as a one-week meeting, Mon..Sun of the
  current local week) plus `scheduler/rules_api.py::validate_session` over every scheduled
  session. Read-only results page `GET /publish/<pk>/lint/` with the Validate precedent
  (dept-scoped 404, one `lint_draft` audit row, deterministic output), linked "Lint" from
  the publish table and the draft grid. Pinned in `tests_e2e/test_publish_lint.py`.
- **1.6 — AI tool throttle** `scheduler/security.py::ai_tool_rate_limited` bounds the three
  mutating AI endpoints (`/ai/ai/`, `/ai/advanced/execute/`, `/ai/advanced/api/tools/`) at
  30 calls / 5 min per user (`SCHED_AI_TOOL_RATE_LIMIT` / `SCHED_AI_TOOL_RATE_WINDOW`),
  fail-open exactly like the login throttle. The 429 carries the standard envelope +
  `Retry-After`, and the limiter sits inside the role gate so refusals are free and one
  budget spans all three lanes. WRITE_ROLES gating and the error envelope were already
  done (P1.7 / R1.5); the throttle was the missing third leg.
- **1.8 — Student share tokens** the share page's raw-ID placeholder is gone: the only
  link handed out is the signed expiring `/share/<token>/` URL, minted by whoever
  `AppUser.can_view_student` admits (admin, own-dept HOD, the linked student themselves —
  the `/my/ics/` owner-mint pattern), audited as `student_share_mint`. My timetable gains
  a self-serve "Share my timetable" entry point. Pins in `scheduler/test_student_timetable.py`.
- **1.9 — v1 usage counter** `ApiVersionUsage` (one row per version-day, `F()` increment,
  best-effort by the same contract as `ApiToken.request_count`) totals authenticated calls
  on `/api/v1/*` and `/api/v2/*` across BOTH lanes: the ninja API records in
  `V1AwareNinjaAPI.create_temporal_response`, the session-auth student API in
  `_api_login_required` — which now also carries the same `Deprecation`/`Sunset` marking
  as the ninja lane. `manage.py api_usage` prints the inventory; anonymous 401s are
  probes, not usage, and count for nothing.
- **1.1 — wire-level webhook proof** the outbox wiring existed (P1.6); the missing pin is
  `tests_e2e/test_publish_signed_webhook.py`: a real publish POST captured at the
  transport boundary verifies `X-Sched-Signature` as HMAC-SHA256 over the exact received
  bytes with the endpoint secret, plus a tamper-negative half.
- **1.10 — solve telemetry on the version page** the draft grid lists the version's
  `SolveRun` history (engine, status, placed/conflicts, score, runtime, input-hash
  prefix) with an honest empty state — telemetry recorded since P1.8 is finally visible
  where the solve happens.
- Test infra: `conftest.py` clears the file cache before every test. The cache outlives
  test DBs and its keys repeat (the trap `test_phase5_hardening` documents locally); the
  per-test reset matches the DB's per-test behavior and un-poisons throttle/budget tests.

Named verify: check, `makemigrations --check`, `ruff`, `git diff --check` clean; fast gate
**2231 passed / 10 skipped** (23 new tests, zero regressions).

## 2026-11-21 — Council backlog complete: F3 swap marketplace, F4 promotion dashboard, F10 daily-cap rule

The remaining three council-approved features ship, completing the five-seat backlog
(F1 explainability and F5 scorecard shipped earlier today). No migrations, no new
dependencies, no contract changes; the engine default stays heuristic.

- **F3 — Swap marketplace** `services.swap_candidates` sweeps one published snapshot
  read-only: a colleague qualifies only when they hold another block, both sides are free
  at the other's slot (my busy set spans every name linked to the login), and both
  directions pass the `TeacherSkill` matrix when the matrix is in use at all (empty matrix
  = vacuous, the honor_rate precedent). Same-day swaps sort first. `GET
  my/swaps/candidates/` renders the panel; each card posts through the existing two-party
  `request_swap`, which notifies the counterpart. My timetable gains per-block
  "Find swap candidates" buttons and a live swap-status card (awaiting consent /
  consented / decided). Pinned in `tests_e2e/test_swap_marketplace.py`.
- **F4 — Engine promotion dashboard** `bench_engines.promotion_status` parses the
  append-only bench JSONL into the trailing all-green streak (10-run bar). Writer-only
  page at `bench/` gates like the metrics page and keeps provenance honest: bench evidence
  is MOCK fixture data, the heuristic remains the default engine, the flip is named as the
  operator's manual decision. Pinned in `tests_e2e/test_bench_promotion.py`.
- **F10 — Rule-builder v1: daily teaching cap** `solver/soft.py::daily_cap_cost` scores a
  teacher's total daily minutes over `teacher_daily_cap_min` (8 points per full half-hour
  over). Default 0 = off, so goldens stay byte-identical; the pinned S14 runtime dict
  extends deliberately, exactly as it did for the buffer. Wired through
  `scheduler/assignments_api.py::resolve_weights` (fail-safe per key), the weights form
  and the panel with its legend entry. Pinned in `tests_e2e/test_daily_cap_rule.py`.
- `docs/RELEASE_RC.md` cites the dual signoff and independent verify instead of the
  never-written Batch 3 executor handoff (O1, uncommitted until now).

Named verify: check, `makemigrations --check`, `ruff`, `git diff --check` clean; fast gate
**2208 passed / 10 skipped** (9 F3 + 8 F4 + 7 F10 new tests, zero regressions).

## 2026-11-21 — Five-agent council ranks the 10x backlog; ships F1 explainability + F5 readiness scorecard

A five-seat agent council (product/UX, engineering feasibility, correctness & safety,
daily-user, strategy) ranked ten candidate features against the frozen contracts.
Unanimous top pick: explainability. Approved order: F1 explainability, F5 publish-readiness
scorecard, F3 swap marketplace, F4 CP-SAT promotion dashboard, F10 rule-builder.
Vetoed: multi-campus tenancy (frozen model shapes), W31 wiring (ADR stands). Deferred:
NL copilot (no edit-plan seam yet), calendar write-back + PWA push (dependency policy).

- **F1 — "Why can't this block go here?"** `services.explain_block` sweeps the solver's own
  `_State` read-only: per-room verdicts verbatim from `can_place` (first failing constraint,
  fixed label map — no paraphrasing layer), nearest legal alternatives capped at 12, split
  parts refuse their sibling's day. GET `drafts/<pk>/explain/` renders the panel; a failed
  drop offers "Why? Show reasons & free slots" instead of dying silently; `draft_move` now
  honors an explicit `to_room` first when legal. Zero writes, zero audit rows, deterministic.
  Pinned in `tests_e2e/test_draft_explain.py`.
- **F5 — Publish-readiness scorecard** `services.publish_scorecard`: score =
  100 × (0.4·coverage + 0.3·warning_free + 0.3·honor), renormalized when honor has no data;
  any hard violation blocks at score 0 exactly like `validate_draft`. GET
  `publish/<pk>/scorecard/` + a Readiness link in the draft table, scoped and audited like
  the Validate Draft page beside it. Golden scores pinned (0 blocked / 51 clean / 53
  honor-less) in `tests_e2e/test_publish_scorecard.py`.

Named verify: check, `makemigrations --check`, `ruff`, `git diff --check` clean; fast gate
**2184 passed / 10 skipped** (12 F1 + 6 F5 new tests, zero regressions).

## 2026-11-21 — Reconcile the verified Batch 2+3 tree into the canonical checkout

Housekeeping after the dual signoff: `r0-secure-baseline` fast-forwarded `347f3be` → `f9133b6`
(the verified tree from the isolated Batch 2/3 clone), so the canonical checkout now contains
every batch deliverable. The Batch 3 verify/signoff docs that only existed untracked here are
restored and committed. No migrations, no contract changes, no solver or export-path bytes touched.

- Restored the final batch-run docs (`docs/prompts/batch_runs/BATCH3_DUAL_SIGNOFF.md`,
  `docs/prompts/batch_runs/BATCH3_VERIFY_OPUS.md`, and the whitespace-clean MASTER /
  BATCH1_VERIFY / BATCH2_HANDOFF files the clone had snapshotted earlier).
- Fixed the last dangling O1 citation: `docs/RELEASE_RC.md` now cites the dual signoff and
  the independent verify instead of a never-written Batch 3 executor handoff.
- O3/O4 polish: the Term Schedule header wraps on 360px viewports; `ui-polish.css` cache-bust
  bumped to `?v=3` after Batch 3 changed the sheet.

Named verify: `manage.py check` clean, `makemigrations --check` clean, `ruff` clean,
fast gate **2166 passed / 10 skipped** (matches the dual signoff), 76 batch-acceptance tests,
51 UI/term tests, `scripts/pilot_dry_run.sh` PASS (2 ok, 0 rejected).

## 2026-11-19 — Batch 2: merge plan, pilot dry-run, deploy preflight record, ops templates

Integration and pilot-rehearsal prep (no merge, no P96). No migrations or contract changes.

- **MERGE_PLAN** (`docs/prompts/batch_runs/MERGE_PLAN.md`) for `main` ← `r0-secure-baseline`;
  merge gated on operator `APPROVE MERGE`.
- **`scripts/pilot_dry_run.sh`** + `fixtures/pilot_rehearsal/`; pinned in
  `tests_e2e/test_pilot_dry_run_script.py`.
- **`docs/go_nogo_v2_EVIDENCE.md`**, **`docs/ops/BACKUP_REMOTE.template`**, `docs/deploy_staging.md` §7.

Named verify: `docs/prompts/batch_runs/BATCH2_HANDOFF.md`.

## 2026-11-19 — Batch 1: metrics page, public student link, meeting edit, Excel-safe CSV

Four owner-backlog items from the 2026-10-30 handoff. No model, migration, dependency,
solver-contract or engine-default change; `export/build.py` bytes untouched.

- **HTML metrics (B1-1).** `/metrics/html/` (`scheduler/views_ui.py::metrics_page`) renders
  the JSON probes by calling them, so the page and a scraper read the same numbers. Anonymous
  is sent to login, a teacher gets 403; `/metrics/` itself stays anonymous JSON.
  Pinned in `tests_e2e/test_metrics_page.py`.
- **Sessionless student timetable (B1-2).** `/share/<token>/`
  (`scheduler/views_student.py::student_public`) resolves the existing signed `student:` widget
  token through `scheduler/widget_tokens.py::resolve` — the same signer, TTL and revocation as
  `/widget/<token>.json`. Forged, expired, revoked and teacher tokens are 404; there is no
  integer in the URL. The page shows day, time, course and room only. Writers get the link on
  the student share page; `/settings/feeds/` accepts the pasted URL to cut it off.
  Pinned in `tests_e2e/test_student_public.py`.
- **Meeting edit (B1-3).** `scheduler/services.py::update_meeting` edits a recurring meeting's
  room, days, times and date range in place, so its exceptions stay attached; create and update
  share `scheduler/services.py::_meeting_fields`. Writer-only; a teacher POST to every editor write
  is pinned 403 in `tests_e2e/test_term_editor.py::test_teacher_post_to_every_editor_write_is_403`.
  An exception edit is still delete + re-add.
- **Excel-safe CSV (B1-4, L-3).** `/export/csv/excel-safe/` wraps the CSV export (same rows,
  scope and audit row) and rewrites each cell through `export/formats.py::excel_safe_csv`, so
  `=`, `+`, `-`, `@`, tab and CR leading a cell read as text. Pinned in
  `tests_e2e/test_export_excel_safe.py`.

Named verify: see `docs/prompts/batch_runs/BATCH1_HANDOFF.md`.

## 2026-11-04 — neutral allocation contract beside the timetable shapes (W31)

Additive, solver-only, no Django. The timetable contract models classes in rooms on a
week grid (60-180 minute blocks, no dependencies); this adds the shape a general
orchestrator has: `solver/allocation_types.py` (tasks, durations, capability tags,
dependencies, deadlines, priorities, resources with capacity and availability) and
`solver/allocation.py` (interval CP-SAT over that contract). The frozen shapes are
untouched. `optimize=False` returns the first complete assignment; an expired time
limit returns `unknown` with no assignments. Infeasibility is a result, not an
exception; drift raises ContractError as elsewhere.

Named verify: `python3 -m pytest solver/ -q` — 202 passed; `python3 -m ruff check solver` —
clean. Importable by path from the Harness experiment (`SCHEDULER_ROOT`); no code is copied
out of this repository.

## 2026-10-30 (later) — per-department publish, and the blocker that was not one

The 2026-10-23 handoff parked this on "a solver-contract change (risk 7c)". Reading the code
first said otherwise: the frozen request already carries `fixed_assignments` (the
`_REQUEST_KEYS` tuple in `solver/types.py`), the heuristic seeds its busy maps from it (the state
constructor, `_State.__init__`, in `solver/solver.py`), CP-SAT consults `fixed_state.can_place`,
and the scoped refresh already injects it. Nothing in the solver had to change — what was missing
was the publish path, which solved the WHOLE DB into every department's version.

- **`publish_version(..., department_scoped=True)`** publishes one department and plans around
  the others' live rows: the target set is what that department owns, and every other
  department's snapshot contributes fixed busy slots. D2 untouched — a scoped publish writes
  only its own version's rows.
- **Ownership is decided once**, in `scheduler/publish_scope.py`: a single-department session
  belongs to its department; a merged CSE+ECE session belongs to the lexicographically first
  of its departments, which is what stops the split placing it twice. Pure dicts, no ORM, so
  the rule is testable without a database.
- **The validator sees the neighbours.** `validate_draft(version, cross_rows=...)` folds the
  other departments' rows into the same sweep, so a repaired draft that lands on a live
  room/time is refused before it ships.
- **`semester_lock`** (new, in `scheduler/dblocks.py`) serialises every department's publish for one
  semester and is taken before `term_lock`; the per-department lock alone only ordered writers
  of the SAME department, which is not enough when a publish READS its siblings' snapshots.
- **The page offers both actions**: `Publish` (whole term — still the default, and what a
  term's first publish has to be) and `Publish dept only`, with its own idempotency key.
- 21 new tests. The acceptance test publishes CSE, ECE and MECH one at a time on the
  3-department MOCK dataset, then scans the union of the published snapshots with code that
  re-reads the stored rows: 0 room / 0 teacher / 0 section clashes, every session in exactly
  one snapshot. A **negative control** keeps it honest — the same split without neighbour
  reservations double-books a single shared room, so the scan is capable of failing.
- Corrected while here: the 2026-10-23 note's "P30 scoped refresh is likely blind". The
  reservation injection was already there, just untested; `scheduler/test_incremental_refresh.py` now
  pins that a supplied reservation is never handed back to a targeted session.

Named verify: fast gate **2,120 passed, 10 skipped, 100 deselected in 225.39s, exit 0**
(baseline 2,099 — the 21 new tests). `ruff check .`, `manage.py check`, migration drift and
`git diff --check` clean. No migration, no solver-contract change, goldens untouched.

**The dispatch then failed, and the gate was right to.** Run 41176360075 (`full_suite=true`, both
databases) went red on `tests_e2e/test_docs_pins.py`: this entry cited a tuple and a method as if
they were functions — the pin only accepts a `::name` that resolves to a `def name(` — and two
further citations named files that do not exist at the repo root. The fast gate that passed did so
*before* this prose was written: the five touched test files were re-run after the commit, the
whole gate was not. Citations now point at real paths, with the tuple and the constructor named in
prose, and the same pin re-checks them.

## 2026-10-30 — checking the project's own claims found four gaps

Started as a status read ("is the project actually green?"), turned into closing what the
claims did not survive. Each fix is test-first and its own commit.

- **The slow solver matrix had never run in CI.** Both test jobs selected their marker with
  `${{ github.event_name == 'schedule' && '' || '-m "not slow"' }}`; an empty string is falsy
  in the Actions expression language, so the fallback always won and all 100 `slow` tests were
  deselected on every event, including the nightly whose comment promised them. No run in CI
  history had executed the matrix, goldens, dual-engine or property suites; five test files
  asserted otherwise in comments. They pass locally (99 passed, 1 flag-skipped, 321 s), and the
  workflow is now two explicit gated steps plus a boolean `full_suite` dispatch input, because
  a `schedule` event only ever checks out the default branch (`main`) and cannot prove a
  feature branch. Five new pins in `tests_e2e/test_ci_workflow.py`; `docs/runbook.md` names the
  branch command.
- **A leaked feed link could not be revoked** (the last open item from the 2026-10-26 security
  audit). `/my/ics/`, `/room/ics/` and `/widget/` authenticate by signed token alone; a copy
  that escaped stayed live for its full 365-day TTL, and the only lever was rotating
  `DJANGO_SECRET_KEY`. `FeedRevocation` (migration `0033`, sha256 only) is enforced inside the
  three resolvers — the only paths a feed token has — with cutoffs at `/settings/feeds/` (paste
  the URL or the token) and beside the link `/rooms/` shows, each audited as `feed_revoked`.
  Cutoffs are per token; the next mint for the same room works.
- **The machine-clean export pin did not cover `export/enhanced.py`**, the module the audit
  found writing unescaped session ids into HTML (H-1). It now derives its file list from the
  directory, so a new export module cannot slip past it.
- **`/audit/` cost was measured, not assumed:** `verify_chain()` re-hashes 6,672 rows in 40 ms
  on the dev DB (page total ~48 ms), so the filed "poor cost" finding does not hold at this
  scale and no cache was added — caching the verdict would blind tamper detection for nothing.
  The 200k ceiling stays. Recorded in `docs/superpowers/specs/2026-10-26-ui-audit-findings.md`.
- Room pickers on `/exams/` and `/schedule/edit/` got the searchable datalist the session
  pickers already had (four fields, one option list per page). Safe because both write paths
  already refuse an unknown room code — pinned, including that the refusal names the code.
- `scripts/test_fast.sh`, `scripts/quickstart.sh` and `scripts/deploy.sh` resolve their
  interpreter instead of assuming `python`: `SCHED_PYTHON` verbatim, else a repo venv, else the
  first `python` / `python3` / `python3.1x` on PATH that can actually import Django. On a box
  with a Django-less `python3` the gate used to die on `No module named pytest`; it now names
  the override. The 300 s hang guard and the `not slow` selection are pinned as still present.
  The first version of this fix trusted a bare `python` without probing it, and the push proved
  that wrong: GitHub's ubuntu image ships `/bin/python` with no packages, so CI picked exactly
  the interpreter the resolver exists to avoid (run `41085644142`). Every candidate is probed
  now, `python` included, with that scenario pinned as a test.

Named verify: the fast gate through `scripts/test_fast.sh` returned **2,098 passed, 10 skipped,
100 deselected in 194.88s, exit 0**; a second full run reported 2,094 passed / 14 skipped — the
four `test_backup_script` cases skip when no permissive `sqlite3` build can be compiled, so that
count moves with the environment. The 99 slow tests were run separately (1 flag-skipped);
`manage.py check`, migration drift, `ruff check .` and `git diff --check` clean.

## 2026-10-27 — assistant answers from real engine data, and a UI/motion pass

Two days of work that had handoffs in `AGENTS.md` but no entry here. Grouped, not itemised:

- **Assistant answers instead of refusing.** `scheduler/engine_bridge.py` turns a question into
  a real engine call — data digest on every turn, slot/day/range availability, utilisation,
  capacity, clashes, week grid and a dry-run solve — and the prompt quotes the result rather
  than the model guessing. Read-only throughout: no timetable write exists on any of these
  paths. `/assistant/availability/print/` renders the answer as a printable sheet and the
  chat links to it.
- **Opt-in visuals.** `ai/visuals` charts the engine's result (never the schedule), streamed
  live over SSE and persisted so the chart survives a reload.
- **Client surface:** import drag-and-drop with a machine picker and DOCX/PDF parsing, bulk
  request triage, a keyboard command palette, audit-log CSV export honouring the active
  filters, conversation transcript export, an admin system-health page, and a grouped
  navigation rail.
- **UI polish + motion layer** (`static/css/ui-polish.css`): timing/elevation tokens, staggered
  page entrance, pointer-only card hover, an active-rail animation, chart bars that draw in,
  and one `prefers-reduced-motion` block that zeroes every duration. Verified in Chrome:
  reduced-motion duration 1e-06 s, bars report `animationName=bar-grow`.

Named verify at the time: fast gate 2,051 passed, 14 skipped, 100 deselected; every branch
push green on all three CI jobs.

## 2026-10-26 — running the project against the university dataset found two role holes

The dataset work (`seed_nust_fall2026`) was followed by an actual end-to-end run on a
throwaway database — seed → real importers → publish → `/api/v2` read-back → all five
exports → 20 pages as an admin → role probes as a teacher. Three findings, all from
running rather than reading. Full write-up:
`docs/superpowers/specs/2026-10-26-security-audit-findings.md` ("third pass").

- **H-4 a teacher could publish.** `SecurityMiddleware` was the only place the write *role*
  was checked, and it is inert whenever `SCHED_REQUIRE_LOGIN` is off — which is the default
  and the local posture. `POST /publish/<draft>/` returned 204 and repointed the live
  snapshot. The refusals moved to the view: `@require_write_role(refusal="html")` on the ten
  timetable writes, GET/HEAD/OPTIONS passed through so the pinned 405-on-GET contracts stay,
  every refusal audited as `authz_denied`.
- **H-5 a teacher could edit their own department's reference data.** Four add forms
  (`/rooms/`, `/sections/`, `/windows/`, `/sessions/`), four delete views and
  `/schedule/edit/term/save/` never consulted `role_of` — they used `_can_write(request)` to
  decide **whether to render a Delete button**, which refuses nothing. Live before the fix:
  a room was created, a room/section/session/window were deleted, and a Term was renamed and
  re-dated (moving every dated occurrence). All nine are view-gated now; the writer
  round-trip still works.
- **The guard-scan test was the reason the suite stayed green.** It held a hand-written list
  of view names and counted any `_can_write` in the body as a guard. It now derives the list
  from the URLconf, accepts only a refusal that precedes the first write, and its
  allow-list entries each name a behavioural test that must exist (`inbox`, `setup_wizard`,
  `settings_person_create/update`).
- **Dataset defect:** publishing exposed 36 unplaceable lab sessions — labs were sized for a
  whole 45-student section against 30-seat rooms. Labs now run as `LAB_BATCH_SIZE = 30`
  batches and lab rooms seat 36/50; `capacity_needed()` buffers only merged sessions, and
  `test_every_session_has_a_room_that_can_actually_hold_it` pins the invariant for every
  generated row. A publish now places **305 of 306** (the one is genuine window scarcity on
  `MOCK:` timings, reported in `conflicts[]`), with 0 room/teacher/section double-bookings,
  305 of 305 rows readable through the paged `/api/v2`, and CSV 16.5 KB / ICS 305 events /
  PDF 30 KB from the same snapshot.
- Named verification: fast gate **1,939 passed, 14 skipped, 100 deselected in 179.08s**;
  `manage.py check`, migration drift, `ruff check .` clean. `git diff --check` flags only the
  regenerated fixture CSVs' `CRLF`, which is what `csv.writer` emits and what is already
  committed. No model, migration, solver-contract or `export/build.py` byte change.
  Pushed as `d5ec4a8` + `ccc1b5c`; CI run `40447268533` green on all three jobs.

## 2026-10-26 — security remediation (three highs, two mediums, two lows)

Full write-up with evidence and open items: `docs/superpowers/specs/2026-10-26-security-audit-findings.md`.
The cloud scan could not run (`qodersec scan` needs `QODER_SDK_ACCESS_TOKEN`, which is not
configured here), so nothing below claims a clean cloud result.

- **H-1 (stored XSS → HTML injection).** `export/enhanced.py` interpolated `session_id` into
  `<td>` unescaped while escaping every neighbour. The cell is escaped, and session codes are
  now constrained at every write (`rules_api._CODE`, `import_sessions._CODE_RE`:
  `^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$`) — the rule rooms already had.
- **H-2 (cross-department writes).** `publish_version`, `archive_version`, `delete_session`,
  `delete_section`, `delete_room`, `delete_room_window` and `set_room_features` took only a pk,
  so a CSE HOD could publish/archive/delete a MECH row. A shared `_require_dept_scope()` now
  refuses these with `NotFound` (hidden looks missing, 404), and the views pass `user=`
  (CLI paths pass `None` and are unchanged).
- **H-3 (unscoped repair).** `preview()` / `apply()` planned against whichever department
  published last, and `apply` minted a draft from it; the `/reschedule/` header named that
  foreign term. `department=` is threaded through the API and the views, the header and
  teacher list resolve through the caller's scope, and an unresolvable department is refused.
- **M-2 (webhook redirect SSRF).** Outbound POSTs followed 301/302/307 after URL validation
  had passed. `webhooks._OPENER` now carries a `_NoRedirect` handler (same pattern as
  `ai/providers.py`), so a redirect is a failed, retryable delivery.
- **L-4 (`ALLOW_PRIVATE_LLM_BASE_URL` was inert).** The save-side check honoured it; the
  request path did not, so an opted-in local model failed on first use. One
  `ai.netguard.is_loopback_url()` now backs both halves, the request-side policy is injected
  from `apps.ready()`, and only a literal loopback URL passes (RFC1918/metadata unchanged).
- **L-1** `/skills/<teacher>/` took the teacher from the URL without `power_teacher_names`.
- **L-7** `ui:request_create` was missing from the middleware's POST allow-list, so teachers —
  the one role whose single permitted write *is* a request — got a 403 in production.
- Two time-of-day-flaky widget tests (`test_phase6_surface`, `test_phase56_audit`) now freeze
  "now" to Monday 00:30; they passed only before 09:00 Monday because the feed drops blocks
  that already started.
- Named verification: fast gate **1,886 passed, 14 skipped, 100 deselected in 169.10s**;
  `manage.py check`, migration drift, `ruff check .` and `git diff --check` clean. No model,
  migration, solver-contract or export-byte change. (The mediums and lows filed at this point
  were closed in the next entry.)

## 2026-10-26 — the remaining audit mediums and lows, then a UI/UX walk

- **M-1** a room ICS URL is a 365-day bearer credential and `/rooms/` handed one to every
  reader; only a write role sees the token now.
- **M-3** a GET on `/export/csv/` (and `/enhanced/`) re-solved the whole DB when nothing was
  published. It is a writer's preview now, and the "own sessions only" pins were re-pointed at
  a department HOD so that assertion still means something.
- **M-4** `/schedule/` occurrences page at 100 with the full count in the heading.
- **M-5** `/audit/` is admin-only (the log spans every department) and past
  `AUDIT_CHAIN_VERIFY_MAX_ROWS` (200,000) it says "chain not checked" and names
  `manage.py verify_audit` instead of implying a clean chain.
- **L-3** enhanced-CSV free text is neutralised against spreadsheet formula prefixes
  (`export/build.py` bytes stay frozen).
- **L-5** `seed_mock` / `seed_department` / `seed_faculty_rooms` refuse a DEBUG-off database
  unless `--allow-production`; test/in-memory databases are always allowed.
- **L-8** `manage.py prune_tool_usage --days N [--confirm]` (dry-run default).
- **L-9** a failed re-solve no longer prints the exception's text; curated contract errors stay,
  anything else is audited and the page says so.
- **L-10** the "shareable link" page no longer claims anyone can open it.
- **L-6** is a deployment setting, documented in `docs/secrets.md`: behind a proxy,
  `SCHED_TRUSTED_PROXIES` must list it or every client shares one throttle bucket.
- UI/UX walk (10 categories, every `ui:` route probed as an admin): the session pickers on
  the term editor and exam form became searchable datalists fed by a scoped
  `/sessions/options/` (`/schedule/edit/` 110 KB -> 63 KB, `/exams/` 68 KB -> 30 KB); four
  row-delete buttons gained `hx-confirm`; the sidebar no longer offers `/audit/` to roles the
  page refuses; disruption history is department-scoped and paged; `/sessions/partial/` (147 KB)
  is paged; `/shadow/` no longer imports OR-Tools on a plain GET. Report and findings:
  `spark-output/check/scheduler-design-review-2026-10-26.md`.
- Named verification: fast gate **1,913 passed, 14 skipped, 100 deselected in 172.36s**;
  `manage.py check`, migration drift, `ruff check .` and `git diff --check` clean. No model,
  migration, solver-contract or `export/build.py` change.

## 2026-10-26 — colour stops carrying meaning, wrong labels, and the queue filter

- **Week grid**: a lab block was distinguishable from a theory block only by CSS colour.
  It now says `lab` in words (`.wg-kind-badge`) and in the block's accessible name; the
  existing pin `scheduler/test_weekgrid.py::test_kinds_and_badges` asserts both.
- **`student_timetable.html` "Total Hours" was printing a course count.** The page now shows
  real scheduled time (`Xh Ym across N blocks`), summed in `views_student` (the template has
  no sum filter, and `divmod` is not one — the first version of this fix threw
  `TemplateSyntaxError` and the existing tests caught it).
- **`availability.html` printed the day twice** (`0 · Monday`); the raw integer is gone.
- **The requests queue filter no longer resets on approve/reject.** HTMX swaps
  `#requests-grid` wholesale, so the client-side filter is re-applied on `htmx:afterSwap`
  instead of leaving the row set unfiltered while a button still looked active.
- **`llm_keys.html`** table gained the project's `.table-scroll` wrapper, a caption and
  `th scope` (it was the last app-shell table without one). The skills check/— glyphs no
  longer need labels — that grid was replaced by the per-teacher editor earlier today.
- Named verification: fast gate **1,870 passed, 14 skipped, 100 deselected in 171.37s**;
  `manage.py check`, migration drift, `ruff check .` and `git diff --check` clean. Two
  mistakes were caught by the suite itself (a `divmod` "filter", and a CHANGELOG path
  citation that did not resolve) and fixed here. No model, migration, solver or contract change.

## 2026-10-26 — pickers and badges now describe the stored data

- **`views_ui.list_filter_options()`** replaces the hardcoded semester/department lists in
  `export.html` and `advanced_ai_scheduling.html`, which offered `Fall 2024 / Spring 2025 /
  Fall 2025` and `CSE/ECE/MECH/CIVIL` while the stored term is `2026-FALL` / `fall-2026` and
  no MECH/CIVIL data exists. Both views treat the value as a free label, so a stale choice
  silently filtered nothing. Options now come from `TimetableVersion`, `Term`, `Section` and
  `Room.home_dept`; an empty list renders an honest "no semesters stored yet".
- **`/windows/` provenance is per row.** The page permanently stamped "MOCK — EDITABLE" even
  after an OFFICIAL window was recorded. Rows now carry an OFFICIAL/MOCK badge from
  `is_official`/`source` and the header counts them (`1 official · 1 mock`).
- **A 405 is now a page, not an empty body.** `GET /settings/profile/` keeps returning 405
  (the method contract is pinned by
  `scheduler/test_settings_hub.py::test_get_cannot_mutate_profile`),
  but renders the app shell with a route home via `templates/method_not_allowed.html`.
  An earlier attempt to redirect instead was reverted when that pin failed — the pin was
  right, the blank body was the actual defect.
- New tests: `tests_e2e/test_live_picker_options.py` (6).
- Named verification: targeted **36 passed** (`test_settings_hub`, `test_live_picker_options`,
  `test_mock_disclaimers`); fast gate **1,870 passed, 14 skipped, 100 deselected in 169.51s**;
  `manage.py check`, migration drift, `ruff check .` and `git diff --check` clean. No model
  or migration change; solver, contracts and export bytes untouched.

## 2026-10-26 — paged list grids + provenance on the human-facing exports

- **`views_ui.paginate()` + `templates/partials/pager.html`** (50 rows/page) now page
  `/sessions/` (**181 KB -> 45 KB**, HTMX swap into `#sessions-grid`, so a delete or an
  add re-renders one page), `/publish/` "Published placements" and `/students/` (plain
  links, since neither swaps a fragment). The dashboard's `sessions_partial` deliberately
  stays whole — it has no pager target, so paging it would silently drop rows.
- **Provenance went the honest way.** The audit asked for `MOCK` inside CSV/ICS/PDF; that
  collided with the existing **P62 A0 pin**
  (`test_export_bytes_stay_machine_clean_by_design` — a CSV comment line breaks parsers and
  the P55 shapes are frozen), so the byte change was **reverted** (`export/build.py` and
  `export/formats.py` are untouched). The label now rides on the two surfaces a human reads:
  the printed card (`/print/card/`) and the weekly digest email body, while downloads and
  attachments keep their exact previous bytes. Wanting it in the files themselves is an A0
  contract change (a `PROVENANCE` column, or one companion `.txt` per export), not a drive-by.
- New tests: `tests_e2e/test_list_pagination.py` (page 2 shows *different* rows, an
  out-of-range page clamps instead of 500-ing, the fragment stays whole, a write response
  comes back paged), `tests_e2e/test_export_provenance.py` (pins **both** halves: card and
  email are labelled, machine bytes are not), plus one assertion added to the existing
  printed-card test.
- Named verification: targeted **30 passed**; fast gate **1,864 passed, 14 skipped,
  100 deselected in 166.02s**; `manage.py check`, migration drift, `ruff check .` and
  `git diff --check` clean. No model or migration change; solver and contracts untouched.

## 2026-10-26 — realistic NUST-shaped dataset + UI audit against real-sized data

- **New dataset: `manage.py seed_nust_fall2026`** (`scheduler/nust_fall2026.py`,
  `docs/nust_fall2026_dataset.md`). Course codes, titles and credit hours for
  semesters 1-2 are taken from the public NUST NBC BS-CS study plan; upper-semester
  titles are HEC/NCEAC 2023 core subjects. Instructors, rooms, capacities and every
  timing are **invented and `MOCK:`-labelled** — no real academic is named as teaching
  anything. Scale: 43 rooms (21 theory + 2 halls + 20 labs), 24 teachers, 27 sections,
  **306 sessions** (80 lab blocks, 10 merged freshman lectures) for `2026-FALL`, CSE+ECE. `--export-csv` writes pilot-format sheets and the **real**
  importers dry-run them with **0 rejections and 0 capacity warnings** (43 rooms +
  24 teachers + 306 sessions).
- **Solve evidence (shared dev DB, 448 sessions after seeding):** 446 placed,
  **0 room / 0 teacher / 0 section double-bookings**, 58 of 91 rooms used, 72 s wall.
  The 2 unplaced are two sections of one course (`CS-343` block 2) — the dataset
  deliberately leaves room pressure visible rather than hiding it.
- **UI audit at real size found three write-breaking bugs.** (a) Rooms/Sections/Windows
  **add forms submitted nothing** — inputs had `aria-label` but no `name`, so the view
  always read empty strings; all three are now named, labelled and tested by submitting
  the *rendered* fields. (b) `export.html` opened `{% block extra_js %}`, which
  `base.html` does not define, so **"Export Enhanced PDF" threw `ReferenceError`**.
  (c) A write response returned the `#rooms-grid` wrapper *inside* the wrapper it was
  swapping, nesting a duplicate id and deleting the add form; write responses now return
  table-only fragments and those controls swap `innerHTML`.
- **`/skills/` went 6.5 MB -> 70 KB.** It rendered a full `<form>` + CSRF token per
  course x teacher cell (~10k cells). It is now a summary grid with an HTMX per-teacher
  editor (`/skills/<teacher>/`); unticking a course revokes it because every rendered
  row is also submitted as `seen_course`.
- **Wrong/absent data in grids:** windows printed a numeric FK (`w.room_id`) and raw
  `[0, 2, 4]` day lists — now room code + `day_labels`; the sessions table's "Room"
  column could never resolve (`Session` has no room field) and was removed; the
  sections delete button raised `NoReverseMatch` on unmapped codes (`id=None`) and is
  now guarded; `.sr-only` did not exist in CSS, and the big partials gained `caption`
  + `th scope`.
- **Query cost:** the rooms grid ran one `COUNT` per room **twice** per load (`_room_rows()`
  annotates `n_windows`), and `open_slots()` looped windows per room on the dashboard
  (now `prefetch_related`).
- Named verification: targeted **21 passed**; fast gate **1,853 passed, 14 skipped,
  100 deselected in 168.29s**; `ruff check .`, `manage.py check`, migration drift and `git diff --check`
  clean. No model or migration change; solver, engine choice and the frozen contracts
  untouched. Filed-not-fixed items (uncapped `/sessions/`, `/publish/`, `/students/`,
  missing MOCK provenance in exported files, hardcoded semester dropdowns) are listed in
  `docs/superpowers/specs/2026-10-26-ui-audit-findings.md`.

## 2026-10-26 — CI green: doc/repo pins, meeting-room guard, grid names, archived paging

- **The two CI failures were ours and are fixed.** `requirements-dev.txt` is added
  to the repo-hygiene root-file allowlist; the `test_docs_pins` stale-claim check
  is now digit-bounded (regex `(?<![\d,])824 passed`) so a current count like
  `1,824`/`1830` can never be mistaken for the retired bare `824 passed`, and the
  counts in `AGENTS.md`/`CHANGELOG.md` are written with a thousands separator.
- **CI now runs on a push to `r0-secure-baseline`** (the trigger was main/master/
  PR/dispatch/nightly only, so branch pushes needed a manual dispatch).
- **A session can no longer demand a meeting room.** `required_room_type` is
  constrained to theory/lab (or empty) in the pure `rules_api.validate_session`,
  enforced through `create_session`/`update_session` (and therefore the write API)
  and already the importer rule — matching the solver, which has only theory/lab.
- **Room display names surface in the schedule.** `build_weekgrid` takes a
  `room_names` map and renders the display name (falling back to the code when it
  is empty or equals the code) in the block subtitle/aria-label, and the repair
  room picker shows the name. Wired through the dashboard, published grid, draft
  editor, teacher timetable and reschedule before/after grids.
- **Archived conversations paginate and search.** `/assistant/?archived=1` is now
  a first-class list with the same 20-per-page pagination and title search as the
  active list, plus the per-thread Restore/Delete actions; an `Archived (N) →` /
  `← Active (N)` toggle switches between them, and search/pagination preserve the
  mode.
- Named verification: targeted suites **22 passed**; fast gate **1,830 passed, 14
  skipped, 100 deselected in 164.87s**; `ruff check .`, Django check and migration
  drift clean. No model or migration change.

## 2026-10-25 — conversation retention, real-week/ERP rehearsal, meeting-room solve fix

- **Conversation retention**: `SCHED_CONVERSATION_RETENTION_DAYS` (default 0 = keep
  forever) plus `manage.py prune_conversations` (dry-run by default, `--confirm` to
  delete). Only archived threads older than the window are eligible; active threads are
  never touched, every removed thread gets an audit row, and the settings health card
  shows the configured policy and eligible count.
- **Real-week + ERP rehearsal**: `manage.py rehearse_week` targets a `rehearsal-*`
  semester only, refuses to publish while active webhook endpoints exist unless
  `--allow-webhooks`, suppresses teacher notifications by default, solves one
  department against the full room inventory, validates and publishes, then reads the
  snapshot back through the real `/api/v2` HTTP surface with an ephemeral read token
  (revoked afterwards). CSV/ICS exports and room-use are reported; `--out` writes
  `report.json`, `week.csv`, `week.ics`. By default the rehearsal snapshot is archived
  after verification so it never becomes the live dashboard (`--keep-published` opts
  out).
- **Meeting rooms no longer break every solve**: the registry accepts `meeting` rooms,
  but the solver contract is theory/lab only, so `solver_request_from_db()` now excludes
  them. The rehearsal exposed this with a real `room-library-3` row: a single meeting
  room previously turned any solve into `ContractError`.
- **Rehearsal result (local CSE, 2026-10-25)**: 37 assignments, 0 conflicts, 0 hard
  validation issues, `/api/v2` list + assignments matched the snapshot (37 rows), CSV
  2,208 bytes / 37 ICS events, 4 of the 12 supplied rooms used (3 labs + 1 theory room:
  `F1-L01`, `F1-L03`, `F1-L05`, `F1-R01`). The rehearsal version was archived; the live
  published snapshot remains `2026-ODD/CSE` (version 3125).
- Named verification: retention/rehearsal/scope suites **18 passed**; fast gate
  **1,824 passed, 14 skipped, 100 deselected in 160.59s**; Django check, migration drift,
  `ruff check .` and `git diff --check` clean; no model or migration change.

## 2026-10-25 — test faculty inventory, assistant history search/restore, password reset

- **Faculty inventory (owner-supplied test data)**: `scheduler/faculty_seed.py` +
  `python manage.py seed_faculty_rooms` load 7 first-floor theory rooms and 5 labs.
  Codes/names/capacities are placeholders; every lab row is `MOCK:` (`freshers` and
  `seniors`, Mon–Fri 11:00–17:30) with `source=MOCK`, `is_official=False`; theory rooms
  have no window rows (open all week). The command is idempotent, refuses to re-home a
  conflicting room code, and `--update` is the only path that refreshes placeholder
  metadata. Seeded locally into CSE: **12 rooms + 10 lab windows**; wired into
  `scripts/quickstart.sh` and the `deploy.sh --seed-mock` empty-DB path.
- **Assistant history**: recent threads are paginated (20/page) and searchable by title
  (`/assistant/?q=…`), still owner-scoped. Archived threads now have a Restore and a
  permanent Delete action (`services.restore_conversation`,
  `services.delete_archived_conversation`, both audited); an archived thread remains
  unopenable until restored.
- **Password reset** (`/accounts/password-reset/`): Django's single-use, expiring token
  flow with generic answers for known and unknown addresses (no account enumeration), a
  form error instead of a 500 when the SMTP backend still points at `localhost`, and a
  5-per-hour per-IP request cap. Login page links to it.
- **Dev/test setup**: `requirements-dev.txt` adds `pytest-asyncio`, `pytest-timeout` and
  `ruff` on top of the runtime requirements; README and `scripts/quickstart.sh` use it.
  This closes the P3 quickstart/test-tooling gap from the UI review.
- Named verification: new suites **17 passed** (seed + thread lifecycle) and **8 passed**
  (password reset); existing assistant/settings suites **55 passed**; Django check,
  migration drift, `ruff check .` and `git diff --check` clean. No model or migration
  change.

## 2026-10-25 — assistant streaming, one chat policy, webhook outbox, deploy preflight

- **Provider streaming** (`ai/providers.py`): `stream_complete()` decodes SSE deltas for
  OpenAI-compatible, Anthropic and Gemini endpoints under the same rules as `complete()` — public
  HTTPS port 443 validation before the socket, redirects refused, bounded bytes/events, response
  timeout below the worker timeout, and explicit cancellation polled before every delta. Errors
  keep the `ProviderError` contract.
- **Assistant UI streams and can stop**: `POST /assistant/stream/` emits `token`, `done`,
  `cancelled` and `error` SSE events; `POST /assistant/cancel/` flips a per-user cooperative flag.
  The page renders deltas with `fetch`/`ReadableStream` (normal POST remains the no-JS fallback),
  shows Stop, and never saves a cancelled or failed partial reply. The non-streaming POST still
  works.
- **One chat policy** (`scheduler/chat_service.py`): question limit (8,000 chars), 5 s cooldown,
  daily call budget (`SCHED_LLM_DAILY_CALLS`, default 200), one-reply-at-a-time lock, credential
  ownership (`resolve_credential`), bounded history, shared advisory prompt and persistence rules.
  `/assistant/`, the `/llm-keys/` try-it box (no transcript write) and the legacy
  `POST /ai/ai/` `chat_with_ai` action all route through it. The legacy action is deprecated via
  `Deprecation: true` + `Link: </assistant/>; rel="successor-version"` and no longer has its own
  200k-character limit or unthrottled path.
- **Webhook delivery outbox** (`/settings/webhooks/`): the last 50 `WebhookDelivery` rows show
  event/version, endpoint, result, attempts, next attempt and last error. A superuser can replay a
  row; it calls `services.replay_webhook_delivery` → `redeliver` (same `delivery_id`, so receivers
  deduplicate) and writes a `webhook_replay` audit row. Non-superuser admins are refused.
- **Deployment preflight**: `.env` created with fresh random secret/credential keys (0600,
  gitignored), an online SQLite backup taken and integrity-verified, and `scripts/deploy.sh --check`
  run. Remaining human-supplied items: the real `APP_RESTART_CMD`, `BACKUP_REMOTE` (off-box copy)
  and real department/lab timing data. No secrets were printed or committed.
- Named verification: focused suites **74 passed**; `scripts/test_fast.sh` **1786 passed, 14
  skipped, 100 deselected in 156.57s**; Django check, migration drift, `ruff check .` and
  `git diff --check` clean. No model or migration change.

## 2026-10-25 — AI scope enforcement, review dispatcher, vendored HTMX, settings completion

- **Advanced-AI scope is now enforced server-side** (`scheduler/ai_scope.py`). Both
  `/ai/advanced/execute/`, `/ai/advanced/api/tools/` and the legacy `/ai/ai/` action route the
  arguments through a caller-derived scope: admin unrestricted; HOD/teacher pinned to their own
  department (missing department refuses). `plan_semester` cannot request another department,
  `detect_scheduling_patterns` only accepts department scope, `predict_resource_usage` is filtered,
  and any referenced session id must be visible. The pattern/usage functions gained an explicit
  `department` filter; the room list stays shared by design. The UI selectors are no longer
  described as access control.
- **AI review dispatcher fixed**: `review_proposal` now reads a separate `decision` field
  (`approve`/`reject`) instead of reusing the `action` the dispatcher matched on (the old branch was
  unreachable). Review is owner-scoped (a superuser may review anyone's), unknown ids are 404,
  invalid transitions are 400, and a complete authenticated HTTP request is tested.
- **Legacy tool context is real**: the executor no longer invents `Unknown` department or
  `Fall 2024` semester; it uses the caller's profile department, explicit semester or the scoped
  published semester, plus the resolved role. Session ids in legacy tool args are visibility-checked.
- **Constraint diagnostics are real**: `solver/profile.py::get_constraint_analysis` derives hard
  counts by conflict code, soft costs from the same `solver.score` weights publication uses, and
  `available: false` with a note when no result was supplied — no empty-but-authoritative dicts.
- **HTMX is vendored** (`static/vendor/htmx.min.js`, 2.0.0, sha256 pinned in
  `htmx-2.0.0.sha256`); `base.html` loads it locally. `tests_e2e/test_vendored_assets.py` pins the
  hash and fails if any template loads a remote script/stylesheet again.
- **Settings completion**: in-app webhook CRUD (`/settings/webhooks/`) with the same public-HTTPS
  outbound policy as BYOK endpoints, encrypted write-only secrets and superuser-only writes;
  superuser account creation on `/settings/people/` (validated username/password, role written to
  both places, department checked against real codes); and a read-only backup/audit status block
  (manifest age, integrity, off-box copy, audit row count) that warns when the last verified backup
  is older than 7 days — it never runs a backup.
- **Assistant proposals**: a deterministic, validated “create proposal” form targets one visible
  session and stores a `pending_review` Proposal with same-day-first alternatives; owner-scoped
  approve/reject records the decision and links to Reschedule. It never writes the timetable and
  creates no Assignment rows. Streaming and true cancellation were still open; both landed in the
  streaming entry above.
- Named verification: new focused suites 54 passed (scope/dispatcher, constraint diagnostics,
  assistant proposals, settings, vendored assets); broad `-m "not slow"` **1763 passed, 14 skipped,
  100 deselected in 151.71s**; full suite including the 100 slow solver tests **1862 passed,
  15 skipped in 496.27s**; Django check, migration drift, `ruff check .` and `git diff --check` clean.
- Added `scripts/test_fast.sh` (2.5-min fast gate, hard 300 s watchdog) and corrected the README
  test section, which previously documented the 8-minute full suite as the everyday command.

## 2026-10-25 — settings/admin console, dashboard overview, assistant context

- **Settings hub (`/settings/`)**: one in-app surface for what was previously split across Django admin
  and CLI-only tooling. Self-service profile (display name + notification email; department and role stay
  administrator-set because they are authorization boundaries), a real password-change page (mounted
  under `/accounts/` so a teacher is not blocked by the roster write gate), and cards for AI keys,
  notification preferences, access, integrations, workspace health and feature flags. Admin cards are
  hidden for non-admins. No new model or migration.
- **People & roles (`/settings/people/`)**: searchable account roster with effective role, department,
  active state and last login. Superusers can write role to BOTH `AppUser.role` (roster) and the Django
  group `role_of()` resolves (authorization) — writing one only is how a person is shown as HOD but
  refused as a teacher. Non-superuser admins see their department read-only; self-edits and superuser
  demotion/deactivation are refused; unknown department codes are rejected.
- **API tokens (`/settings/tokens/`)**: list/mint/revoke integration tokens in-app instead of only
  `manage.py api_token`. Plaintext is returned once and never stored (hash only, as before); minting and
  revoking are superuser-only and audited; read-only admins can inspect. Revoking keeps the row so the
  caller stays attributable.
- **Dashboard**: a “Today” panel from the same department-scoped snapshot the grid uses (course, section,
  room, substitute, next-up marker), a workspace-status card (published label, last update, pending
  requests, needs-attention list for no department / nothing published / waiting requests / newer draft /
  MOCK lab windows / missing AI key), and quick actions. `_export_saved_assignments` remains the single
  scoping predicate, so an institution-wide publication cannot leak another department's placements.
- **Assistant**: an explicit **Attach snapshot** toggle sends a bounded, read-only, department-scoped
  snapshot (published label, today's placements for visible sessions, pending request count — never
  student names). It is stored as a visible `system` message so the transcript records what the model was
  shown; with the toggle off no timetable data is sent, and the page still says chat does not read live
  data. Added a per-message model picker (a foreign/unknown key id is refused, never silently substituted)
  and owner-scoped thread rename/archive/delete.
- Named verification: focused new tests **43 passed** (17 settings/tokens, 8 assistant extras, 5 dashboard,
  13 existing assistant/route); broad `-m "not slow"` **1726 passed, 14 skipped, 100 deselected**; Django
  check, migration drift, `ruff check .` and `git diff --check` clean. No push or deployment.

## 2026-10-23 — ops: bench gate judged against the median case; publish gets a real drain window

- **Bench gate** (`scripts/bench_alert.py`, CI `--threshold=50`, was 100): the CI runner is 1.25–1.76x the
  committed baseline and drifts, which is what false-alarmed on 2026-10-17. Each case is now compared
  with the *median case's* slowdown. Calibrated on 10 real CI runs (artifacts + the red run's log): the
  worst case was +11.3% slower than its peers, so 50 has ~4x headroom. A 20 ms absolute floor keeps
  1 ms-resolution tiny cases (4 ms reading 8 ms) from tripping it, and a median slowdown past 3x fails
  on its own with an explicit `WHOLE-SUITE SLOWDOWN` message. Replaying the gate over all 9 downloaded
  real runs: 9/9 pass; a real run with one case made 1.6x slower: fails. `tests_e2e/test_bench_alert.py`.
- **Container timeouts**: under the shipped `gthread` class `--timeout` does *not* bound a solve (tested
  with the real 300-session solve); `--graceful-timeout` does, and publish re-solves the whole DB
  (333 s at 900 sessions). `--graceful-timeout` 60 → 600 and compose `stop_grace_period: 630s` (docker's
  10 s default would SIGKILL first). Before/after on a 450-session publish with SIGTERM at +4 s: 60 → cut
  off, no response; 600 → HTTP 200, 450 placed. Pinned by `tests_e2e/test_gunicorn_timeouts.py`.
  `docs/capacity_sizing.md` corrected (it had claimed 120 s is crossed at ~600 sessions — untrue for gthread).
- **Not done, on purpose**: per-department publish. `for_department` keeps all rooms and cannot see other
  departments' placements; solving departments separately and merging gave ~40 room / ~17 teacher
  double-bookings on the 3-dept `medium` instance (0/0 whole-DB). Needs fixed busy slots from the other
  departments — a solver-contract change, backlog.

## 2026-10-23 — import: warn when no room can seat a merged session (S104 rehearsal finding)

- `import_sessions` dry-run/confirm now prints one `WARN` per over-capacity row using the solver's
  own rule (`combined_strength` + 10% for merges, via `solver.solver.capacity_needed`). The S104
  rehearsal case — merged 60 needs 66 in a hall that holds 60 — used to import cleanly and fail at
  solve time; now the dry-run names it. Warnings never reject and see only rooms already imported.
- Doc gained the merge-buffer rule + "import rooms first" ordering note.
- Verification: `scheduler/test_import_sessions.py` 24 passed; doc pins 2 passed; ruff clean.

## 2026-10-17 — docs: pilot-request samples shipped an invalid `windows` grammar (follow-up)

- The fix entry's `docs/pilot_data_request.md` samples were still wrong: `LAB1` repeated the
  `OFFICIAL:` label on every segment and packed two groups into one cell. `import_rooms.parse_windows`
  wants the label **once at the start of the cell** — later segments are bare
  (`LABEL Day HH:MM-HH:MM|Day HH:MM-HH:MM`) — and one room row carries **one** group. A supplied
  package copied from the broken sample dry-ran 0 ok / 12 rejected (`bad window syntax`).
- Samples corrected (label-once; `LAB1` → `OFFICIAL:lab-a`; sessions sample gains a lab row); the
  grammar rules are now stated in the doc: repeat-per-segment rejected, one row = one group (extra
  groups via the window editor after import), label = matching key, session group must match ≥1
  room group.
- `tests_e2e/test_pilot_doc_pins.py`: new pin extracts every fenced csv block from the doc and runs
  the rows through the real importer validators — a broken sample now fails tests, not the user.
- Verification: doc pins 2 passed; ruff clean; resubmitted synthetic package dry-runs 12 ok / 0
  rejected (rooms) + 20 ok / 0 rejected (sessions).

## 2026-10-17 — fix: prefixed `windows_group` sessions were unplaceable (import ⇄ matcher mismatch)

- Found during a synthetic pilot-package rehearsal (import → solve → shadow compare placed 0/20
  despite zero import rejects): `solver/windows.py::allows()` compared the provenance-stripped
  window group against the session's RAW `windows_group`, so any session stored with the
  importer-enforced verbatim `MOCK:`/`OFFICIAL:` prefix could never match any window —
  `window_violation` on every slot. Bare-group fixtures (`scheduler/dept_seed.py`,
  `solver/gen.py`) always worked, which is why all suites stayed green.
- Fix: `_strip_provenance` now applied to the session side too (both engines share `allows`),
  matching the documented contract (`docs/data_dictionary.md`: "matches on the stripped group").
  Regression test `test_prefixed_session_group_matches_prefixed_window`; bare-group behavior and
  goldens byte-stable.
- `docs/pilot_data_request.md` sample rows made group-consistent (label = matching key).
- Verification: `solver/` 155 passed; fast subset **1237 passed, 1 skipped** (JUnit XML:
  tests=1238, failures=0, errors=0, skipped=1); post-fix rehearsal on aligned groups: 20/20
  placed, 0 conflicts, independent lab/outside-window scan 0 violations.

## 2026-10-17 — deployment readiness: preflight + env/secret inventory + pilot/gate docs (S9)

- `scripts/deploy.sh --check`: new read-only deployability diagnostic — failures labelled by
  category `(config)`/`(repo)`/`(db)` (secret length ≥32, `manage.py check`, model-migration
  drift, DB reachability via `showmigrations --plan`); real deploys run the same preflight
  before the backup. Found + fixed a real gap: the publish webhook was configurable only in
  code — `SCHED_WEBHOOK_URL`/`SCHED_WEBHOOK_SECRET` are now read from the environment
  (`config/settings.py` `_env`); `.env.example` gains the missing optional groups (Postgres,
  API/webhook, TLS/proxy, logging/ADMINS, deploy-time) and `docs/secrets.md` matches the code.
- Term editor tables get `.table-scroll` wrappers (P83 360px pattern, mechanical).
- Docs: `docs/deploy_staging.md` §1a/§1b (deployability check + human-inputs table);
  `docs/pilot_data_request.md` (P95/P96 data ask; CSV headers pinned against the import
  commands); `docs/s11e_trigger_status.md` (ISSUE-9 trigger UNFIRED + activation path);
  `docs/ui_handoff.md` (next UI agent: frozen items, screens, acceptance checks).
- Tests: 5 new deploy-script tests (check-mode pass + 3 failure shapes, prod-settings env
  plumbing) + `tests_e2e/test_pilot_doc_pins.py`. Fast subset: **1236 passed, 1 skipped, 0 failed**.

## 2026-10-17 — term editor: in-app CRUD for terms, meetings, exceptions, events (S8)

- New page `/schedule/edit/` (+ `/schedule/<code>/edit/`): one term at a time — edit the term
  itself, add/delete weekly meetings, cancel/move single occurrences (exceptions), add/delete
  one-time events and closures. Writer roles see the forms; anonymous gets a read-only view.
- `scheduler/services.py` gets the validated writers (`create_term`, `update_term`,
  `create_meeting`, `delete_meeting`, `create_exception`, `delete_exception`, `create_event`,
  `delete_event`) — same DomainError→message contract as the window/session forms; codes are
  minted (`mtg-<term>-n`, `evt-<term>-n`) so fixture codes stay untouched.
- `scheduler/views_ui.py` + `scheduler/views_ui_urls.py`: editor page + 7 POST-only action
  endpoints (GET → 405, unknown pk → 404); `templates/term_editor.html` is the UI, and
  `/schedule/` links to it for writers. Meetings delete cascades their exceptions.
- Tests: 10 route (`tests_e2e/test_term_editor.py`) — writer vs anonymous gates, create/update
  validation, add+delete cascades, moved-exception rules, closure visible on the schedule page.
  Fast subset: **1230 passed, 1 skipped, 0 failed**.

## 2026-10-17 — occurrence feeds: CSV + ICS on /schedule/

- `export/occurrences.py` (pure, no Django): dated-occurrence CSV (one row per occurrence,
  report order) and ICS (one VEVENT per occurrence, midnight-crossing aware,
  `STATUS:CANCELLED` for cancelled, RFC 5545 escaping via the shared formats helper).
- Routes `/schedule/export.csv` + `/schedule/export.ics` (`ui:term_export_csv|ics`,
  `?term=<code>`, 404 when no terms exist) + CSV/ICS download links on the page header.
- Tests: 6 pure (`export/test_occurrences.py`) + 4 route (`tests_e2e/test_term_schedule_ui.py`).
  Fast subset: **1220 passed, 1 skipped, 0 failed**.

## 2026-10-17 — bench gate back to 100% (R2.3 follow-up)

- The 50% threshold false-positived on the first post-publish run: commit `9c73db2`
  (admin.py + docs only) failed the bench job with **all six cases uniformly +60–80% vs
  baseline** (`sample-change-request` 5ms → 8ms) while the identical bench code was green
  8 minutes earlier (run `39027377086`) and again on the next run (`39028182121`). Min-of-3
  removes within-run jitter, not whole-runner slowdowns; threshold back to 100% until a
  runner-noise-normalized measure exists. Pinned by `tests_e2e/test_ci_workflow.py`.
- `actions/upload-artifact` v4 → v7 (removes the Node 20 deprecation warning).

## 2026-10-17 — dated recurrence + Fall 2026 MOCK datasets

- New calendar layer: `scheduler/models_recurrence.py` (`Term`, `TermEvent`, `RecurringMeeting`,
  `MeetingException`) + migration `scheduler/migrations/0022_recurrence_and_room_features.py`
  (applied); `Room` gains `name`/`features` and the `"meeting"` room type.
- `scheduler/recurrence.py`: pure engine turning weekly meetings into dated occurrences with
  DST-stable wall clocks, midnight crossing, term clipping, closures, cancelled/moved exceptions,
  room/instructor/student clash detection and capacity warnings. No Django import.
- `manage.py seed_fall_2026` (`scheduler/management/commands/seed_fall_2026.py`) + fixture
  `scheduler/fall2026_fixture.py`: `main` = 144 occurrences / 1 cancelled / 1 moved / 0 conflicts;
  `conflict` = room + instructor + student clash + 1 capacity warning (66 > 60). Idempotent,
  `--reset`, refuses DEBUG-off databases without `--allow-production`, passwords from
  `SCHED_FIXTURE_PASSWORD` only.
- Read-only `/schedule/` term page (`ui:term_schedule` in `scheduler/views_ui.py`, template
  `templates/term_schedule.html`, nav in `templates/base.html`): conflict/warning cards, from→to
  movements, events and the full occurrence list; `?term=<code>` switches datasets.
- Tests: 51 new — `scheduler/test_recurrence.py` (30, pure engine),
  `scheduler/test_fall2026_fixture.py` (15, dataset math + command semantics incl. production
  guard), `tests_e2e/test_term_schedule_ui.py` (6, page states). Fast subset:
  **1212 passed, 1 skipped, 0 failed** (`pytest tests_e2e/ solver/ ai/ scheduler/ export/ -m "not slow"`).

## 2026-10-15 — bench gate tightened (R2.3)

- `tests_e2e/test_bench_harness.py` now records the **min of 3 solves** per case (and asserts the
  solutions are identical across repeats); failed `wall_s` samples stay out of the artifact.
- CI's `scripts/bench_alert.py` threshold drops **100% -> 50%** using the first three real CI runs as the
  evidence: min-of-3 tracked the committed baseline within ±5% on every run, while single samples
  jittered up to +80% on shared runners. Pinned by `tests_e2e/test_ci_workflow.py`.

## 2026-10-15 — MOCK pilot dataset

- `manage.py seed_department --dept all` loads CSE + ECE + MECH (18 rooms, 105 sessions, 30 teachers, 18
  sections). Every window is `MOCK:`-labelled until official timings replace it. Each department solves 35/35
  with 0 conflicts scoped, 105/105 together (about 2 s). `tests_e2e/test_mock_pilot_data.py` pins it.
  The default (`--dept CSE`) behaves as before.

## 2026-10-14 — phase C: browser, accessibility, dry runs

**Fixes (found in a real browser, invisible to the test client)**
- htmx never sent the CSRF token (`hx-headers` was invalid JSON in `base.html`), so every htmx POST/DELETE
  (publish, archive, approve/reject, add/delete rooms, sessions, sections, windows) returned 403.
  `tests_e2e/test_htmx_csrf.py` enforces CSRF and parses the header.
- `/publish/` overflowed phone width (600 px at 375); grid children can now shrink and the header wraps.
- WCAG AA contrast: muted text (light 2.5:1, dark 3.0:1), dark-theme brand text (2.3:1), grid sub-labels.
- Every page now has an `<h1>`; the two export selects have labels.
- `import_rooms` rejected every theory room without a window label (20 of 25 on a synthetic sheet); a theory
  room may now leave `windows` empty (open all week), a lab may not.

**Verified, no change needed**
- Fast-subset coverage 82.78% (gate 80%); all 28 UI/export/health routes return 200.
- Synthetic dry run: 25/25 rooms and 100/100 sessions import clean (zero writes); `export/shadow.compare`
  reports exactly the planted diffs (1 room swap, 1 slot shift, 1 missing, 1 extra) and 0 diffs on identical input.
- Backup then rollback drill on a scratch copy passes (`docs/dr_runbook.md` §3a).

## 2026-10-13 — audit program R0–R4

Tests: 1257 collected (after the F-23 deletion; 1255 passed, 2 env-gated skips, 0 failed on 2026-10-14 via
`pytest tests_e2e/ solver/ ai/ scheduler/ export/`); fast subset
(`-m "not slow"`) 83% line+branch coverage.

**Security**
- Student records need auth and object-level authorization; anonymous reads are gone (R0.2, F-01).
- Fail closed by default: `DJANGO_DEBUG` defaults off and the deploy smoke proves the gate is on (R0.4, F-04).
- AI POST views enforce CSRF; the always-true `X-API-Key` shims were removed; errors return a
  `request_id`, never exception text (R1.1, R1.5, F-05, F-14).
- Audit log is append-only and hash-chained; new `verify_audit` and `purge_audit` commands (R4.1, F-16).

**Features / ops**
- Legacy `SCHED_API_TOKEN` is read-scope only.
- `manage.py api_token issue|list|revoke` (R1.4) and `manage.py rotate_credential_key` (R4.2).
- `scripts/deploy.sh` requires `APP_RESTART_CMD`, verifies the running commit, and seeds MOCK data only with
  `--seed-mock`; `/healthz/` reports `commit` (R2.1).
- Backups are owner-only and refuse `DATABASE_URL`; the image no longer ships `logs/` (R2.2).
- CI installs the lock and its bench step can fail; gunicorn `--graceful-timeout` is 60 s; the SIGTERM-during-publish drill passed on 2026-10-14 (R2.3, R2.4).

**Fixes**
- Student timetable (API and UI) works for terms with a published version (R3.1, F-22).
- Enhanced CSV/PDF export prints real course, teacher, room type and block length (R3.1, F-08).
- Two latent `NameError`s removed; CI gates on undefined names (R0.5, F-06).
- `cryptography` declared; CI installs the lock (R0.3, F-03).

- AI assistant paths that never worked, found while testing them: tool execution (missing credential
  helper, wrong `ProviderConfig` kwarg), the chat view (`cred.reasoning`), usage logging (bad `User`
  import, silently swallowed), and the advanced-AI page (`replace` template filter does not exist).

**Removed**
- Dead AI assistant page and its unrouted API module (F-23); `/ai/ai/` is POST-only.
- AI async-job mode and the in-process tool-result cache (per-worker state, R1.3, F-07).
- Approving a proposal no longer reports "completed": it records the decision and applies nothing (R1.2).

**Docs / hygiene**
- `SECURITY.md`, `docs/adr/`, this file; API guide covers the student and AI endpoints (R4.3).
- Import-boundary lint for `solver/`, `ai/`, `export/` (R3.2); ruff config; stray root scripts moved to
  `scripts/legacy/` (R4.4).

**Known open** — see `docs/risk_log.md` item 9 (CI push trigger and bench tolerance, off-box backup).

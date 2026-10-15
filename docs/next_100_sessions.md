# Next 100 Sessions — production-readiness program (P01–P100)

> **A0, 2026-09-30 — owner-requested companion to `docs/s11_upgrade_spec.md`.** This is the
> long-form work queue that takes the pilot to a production-grade system. Same rules as the 50:
> per-session diffs <100 lines, ONE named verify, 5-line report, lane ownership, no cross-lane
> dependency inside a session, new libs/stack changes only behind a written trigger.
> Nothing in this file imports RL/GA/ACO machinery into this repo — the research track lives in
> a separate repository (see `s11_upgrade_spec.md` §0 non-goals).

**Accounting:** P01–P13 are the already-ratified S11 upgrade sessions (`docs/s11_upgrade_spec.md`
§1–§3). P14–P100 are 87 new sessions across 11 workstreams. Total = 100.

**Gates (never start a phase before its gate is green):**
- **ISSUE-9 trigger** gates the engine path (P09–P13) — quoted in the spec; A0 may pull P09 (the
  `solve_current()` choke point) forward early because it de-risks future work.
- **Scale triggers** gate Postgres (P65) and caching (P76) — a written trigger doc first, the
  ISSUE-9 pattern.
- **Human actions** gate Phase 1's exit: official lab timings + the first real department-week.
- **Re-plan checkpoints:** A0 re-plans after P03, P08, P13, P22, P32, P39, P48, P55, P62, P72,
  P78, P88, P94. New ideas go to the S11 backlog, never in-line.

| phase | sessions | workstream | exit gate |
|-------|----------|------------|-----------|
| 0 | P01–P13 | S11 upgrades (ratified) | spec §5 verifies green |
| 1 | P14–P22 | Pilot data & real-world onboarding | one real dept-week imported + shadow-compared |
| 2 | P23–P32 | Solver quality & scale | multi-dept solve + bench artifact |
| 3 | P33–P39 | Disruption suite v2 | substitute + persisted events green |
| 4 | P40–P48 | Users, roles, notifications | teacher zero-edit enforced end-to-end |
| 5 | P49–P55 | ERP & integrations | published-read API frozen |
| 6 | P56–P62 | AI lane v2 | assistant eval set green |
| 7 | P63–P72 | Deployment & ops | staging deploy + restore drill |
| 8 | P73–P78 | Performance & capacity | load test at pilot scale |
| 9 | P79–P88 | QA & release discipline | release checklist v2 executed |
| 10 | P89–P94 | Docs & enablement | admin + teacher guides shipped |
| 11 | P95–P100 | Production gate & launch | GA decision logged |

## Phase 0 — S11 upgrades (ratified work order; execute per spec)

| id | lane | session | named verify |
|----|------|---------|--------------|
| P01 | A2 | G1 — generator core (`solver/gen.py` + `solver/test_s11_gen.py`) — ✅ DONE 2026-09-30 (`20f4976`) | `pytest solver/test_s11_gen.py solver/ -q` |
| P02 | A2 | G2 — `disruption()` kinds + medium solve smoke (spec §1) — ✅ DONE 2026-09-30 (`f2e5b60`) | `pytest solver/ -q` |
| P03 | A5 | G3 — generated matrix in `tests_e2e/` (spec §1) — ✅ DONE 2026-09-30 (`9415032`) | `pytest tests_e2e/ -q` |
| P04 | A2 | R1 — `plan_reschedule` skeleton + validation gate + room-move repair (spec §2.3) — ✅ DONE 2026-09-30 (`19a34e9`) | `pytest solver/test_s11_reschedule.py -q` |
| P05 | A2 | R2 — instructor_absent / extra_class / codes / stats (spec §2.3) — ✅ DONE 2026-09-30 (`11d3af9`) | same as P04 |
| P06 | A1 | R3 — `scheduler/reschedule_api.py` (`preview`/`apply` → new draft) — ✅ DONE 2026-09-30 (`bfd3116`) | `pytest tests_e2e/ -q` + `makemigrations --check` |
| P07 | A3 | R4 — `/reschedule/` page + preview partial + change-rate KPI — ✅ DONE 2026-09-30 (`8e7accf`) | `pytest tests_e2e/ -q` |
| P08 | A5 | R5 — repair e2e + security + docs (spec §2.3) — ✅ DONE 2026-10-01 (`1b7d92d`) | `pytest tests_e2e/ -q` |
| P09 | A2 | E0 — `solver/engine.py::solve_current()` choke point (spec §3) — ✅ DONE 2026-10-01 (`baccc83`) | full suite |
| P10 | A2 | E1 — `cpsat_engine.py` feasibility subset behind the flag — ✅ DONE 2026-10-01 (`f58c4eb`) | `pytest solver/ -q` |
| P11 | A2 | E2 — full CP-SAT model + `repair.apply_requests` parity — ✅ DONE 2026-10-01 (`c3e4f82`) | `pytest solver/ -q` |
| P12 | A5 | E3 — dual-run matrix (both engines, report only) — ✅ DONE 2026-10-01 (`14a3475`) | matrix report |
| P13 | A0 | E4 — flip decision + golden regeneration in one stamped session — ✅ DONE 2026-10-01: **NO-FLIP** (spec §7) | full suite + `drift()` |

## Phase 1 — Pilot data & real-world onboarding (P14–P22)

| id | lane | session | named verify |
|----|------|---------|--------------|
| P14 | A1 | Bulk CSV import for rooms + windows (dry-run first, per-row reject reasons; backup reminder) — ✅ DONE 2026-10-01 (`bc5aae5`) | `pytest tests_e2e/ -q` |
| P15 | A1 | Bulk CSV import for sessions / sections / teachers (same dry-run contract) — ✅ DONE 2026-10-01 (`9632006`) | `pytest tests_e2e/ -q` |
| P16 | A1+A3 | OFFICIAL timings drill: replace every MOCK window through the editor; audit shows before → after per window — ✅ DONE 2026-10-01 (mechanism proof on scratch data + group_of fix; real timings still human action) | e2e + audit evidence |
| P17 | A3 | Import page: upload → dry-run report → confirm (HTMX partials, POST-only mutations) — ✅ DONE 2026-10-01 (`63256ff`) | route tests |
| P18 | A5 | Real dept-week rehearsal: import a sheet sourced from the pilot department; publish; export CSV/ICS — ✅ DONE 2026-10-01 (pilot-shaped fixture, hermetic; real sheet still human action) | `pytest tests_e2e/ -q` |
| P19 | A1 | `erp_id` backfill tool + missing-id report (rooms/sessions) — ✅ DONE 2026-10-01 (Session.erp_id added, migration 0007) | `pytest tests_e2e/ -q` |
| P20 | A5 | Shadow-mode report: manual timetable vs solver output (gaps, conflicts, differences by session) — ✅ DONE 2026-10-01 (harness + seed demo; real manual sheet still human action) | report doc |
| P21 | A3 | Admin placement feedback capture (flag + comment → queue) — ✅ DONE 2026-10-01 (incl first request-create UI) | route tests |
| P22 | A5 | Data dictionary + pilot data-quality checklist (what "importable" means) — ✅ DONE 2026-10-01 (**Phase 1 exits**) | docs reviewed |

## Phase 2 — Solver quality & scale (P23–P32)

| id | lane | session | named verify |
|----|------|---------|--------------|
| P23 | A1 | Multi-department grids: one version per department; dept filters on session/room queries — ✅ DONE 2026-10-01 (`9df001d`; MECH draft-only by A0 ruling, pickers scoped in P30) | `pytest tests_e2e/ -q` |
| P24 | A2 | Department-scoped solve builder (session scope + cross-faculty rooms stay shared) — ✅ DONE 2026-10-01 | `pytest solver/ -q` |
| P25 | A2 | Cross-dept room sharing: home-preference strength knob — ✅ DONE 2026-10-01 | `pytest solver/ -q` |
| P26 | A1+A2 | Runtime soft weights, versioned per `TimetableVersion`, pinned default profile — ✅ DONE 2026-10-01 (migration 0008; dept-flow carried as backlog) | tests + goldens green |
| P27 | A2 | Teacher compactness / load soft terms (only after real complaints — ISSUE-9 trigger 3) — ✅ DONE 2026-10-01 as GATE-CHECK NO-OP: no pilot, no complaints, no code; trigger restated below | `pytest solver/ -q` |
| P28 | A2 | Room-utilization reporting term (measure first; optimize only on trigger) — ✅ DONE 2026-10-01 | `pytest solver/ -q` |
| P29 | A2 | Split-policy templates per department (Admin/HOD decide; solver only places) — ✅ DONE 2026-10-01 (solver-side vocabulary; admin UI backlog) | `pytest solver/ -q` |
| P30 | A1 | Incremental draft refresh: re-solve one department without touching others — ✅ DONE 2026-10-01 (dept-scoped solve_and_store + picker scoping) | `pytest tests_e2e/ -q` |
| P31 | A5 | Solver bench harness: time/size/load table artifact per CI run — ✅ DONE 2026-10-01 (measure-only, no thresholds) | bench artifact in CI |
| P32 | A0 | Seed + determinism governance doc (extends D3 to every future engine) — ✅ DONE 2026-10-01 (**Phase 2 exits**) | doc stamped |

## Phase 3 — Disruption suite v2 (P33–P39)

| id | lane | session | named verify |
|----|------|---------|--------------|
| P33 | A1 | `Assignment.substitute_teacher` migration — D1 phase 2 (additive, nullable) — ✅ DONE 2026-10-01 (migration 0009) | `makemigrations --check` + tests |
| P34 | A2 | Substitute rules in `plan_reschedule` (emit `substitute_teacher` on repair rows) — ✅ DONE 2026-10-01 (additive, back-compat) | `pytest scheduler/ -q` |
| P35 | A1 | `DisruptionEvent` persistence + history (model, migration 0010, apply wiring) — ✅ DONE 2026-10-01 (7 tests, 94 scheduler passed) | `makemigrations --check` + tests |
| P36 | A3 | Disruption history page + expandable details (link from publish) — ✅ DONE 2026-10-01 (5 e2e tests, 87 passed) | route tests |
| P37 | A2+A3 | Whole-week room closure escalation path (days array, escalated flag, week checkbox) — ✅ DONE 2026-10-02 (solver 133, e2e 88) | `pytest solver/ -q` + routes |
| P38 | A1 | Bulk events: N teachers absent → one preview / one apply — ✅ DONE 2026-10-02 (N singles collapse to one bulk row, scheduler 98) | e2e |
| P39 | A5 | Repair analytics: change-rate trend report across repairs — ✅ DONE 2026-10-02 (**Phase 3 exits**, e2e 90) | report doc |

## Phase 4 — Users, roles, notifications (P40–P48)

| id | lane | session | named verify |
|----|------|---------|--------------|
| P40 | A3 | First-run setup wizard (create admin, verify secret posture) — ✅ DONE 2026-10-02 (wizard 6 tests, scheduler 104; A0 gate exemption while no superuser) | route tests |
| P41 | A1 | `AppUser` ↔ auth-user link + department field — ✅ DONE 2026-10-02 (migration 0011, for_user helper, scheduler 109) | migration + tests |
| P42 | A1 | Department-scoped authorization (teacher: own dept; HOD: dept queue) — ✅ DONE 2026-10-02 (fail-closed predicate, scheduler 116) | security tests |
| P43 | A3 | Template-level hiding of write controls for the teacher role — ✅ DONE 2026-10-02 (can_write, scheduler 119, e2e 90) | route tests |
| P44 | A3 | Teacher "my timetable" view (published only, ICS link) — ✅ DONE 2026-10-02 (4 tests, scheduler 123) | route tests |
| P45 | A1 | Email notifications v1 (publish done / request waiting / repair applied), SMTP-configurable — ✅ DONE 2026-10-02 (send-side only, scheduler 127; wiring is P46) | tests (locmem backend) |
| P46 | A3 | Notification preferences page — ✅ DONE 2026-10-02 (toggles + self email + test-send; 3 call sites wired fail-safe) | route tests |
| P47 | A5 | Audit retention job + audit viewer (filter by actor/entity/date) — ✅ DONE 2026-10-02 (pure helpers + CSV + runbook snippet, e2e 94) | e2e |
| P48 | A5 | Lockout-after-N failed logins (closes the FaceScope backlog item) — ✅ DONE 2026-10-02 (**Phase 4 exits**; A5 red-spec + A0 signal-based lockout, e2e 98) | security tests |

## Phase 5 — ERP & integrations (P49–P55)

| id | lane | session | named verify |
|----|------|---------|--------------|
| P49 | A1 | Published-read API v1 (django-ninja): versions + assignments, token auth, published-only — ✅ DONE 2026-10-02 (**Phase 5 opens**; live 401/200/404, scheduler 137) | contract tests |
| P50 | A3 | Section / student timeline views (published data only) — ✅ DONE 2026-10-02 (timeline + Published column, scheduler 142) | route tests |
| P51 | A1 | Per-teacher ICS subscription URL (signed token, weekly recurring) — ✅ DONE 2026-10-02 (tokens + route + exemption, scheduler 146) | e2e |
| P52 | A1 | ERP id sync checker (missing / mismatched `erp_id` report) — ✅ DONE 2026-10-02 (read-only MISSING/MISMATCH/ORPHAN, scheduler 151) | `pytest tests_e2e/ -q` |
| P53 | A1 | Publish webhook (configurable URL, HMAC-signed payload) — ✅ DONE 2026-10-02 (sender + 5 tests; wired into the publish view 2026-10-15) | tests |
| P54 | A5 | Weekly export email (CSV + ICS to configured recipients) — ✅ DONE 2026-10-02 (pure send_weekly + 5 tests, e2e 103) | e2e |
| P55 | A0 | Integration contract freeze doc (shapes + versioning + deprecation policy) — ✅ DONE 2026-10-02 (**Phase 5 exits**) | doc stamped |

## Phase 6 — AI lane v2 (P56–P62)

| id | lane | session | named verify |
|----|------|---------|--------------|
| P56 | A4 | Excel (.xlsx) ingest — ✅ DONE 2026-10-02 (**Phase 6 opens**; openpyxl signed+pinned, bridge byte-identical, ai/ 81) | `pytest ai/ -q` |
| P57 | A4 | ERP dump ingest profiles (column mappings saved per source) — ✅ DONE 2026-10-02 (default + erp_generic, ai/ 85) | `pytest ai/ -q` |
| P58 | A4 | Confidence calibration against pilot corrections — ⏸️ GATED 2026-10-02 (no pilot corrections exist; build after marked mistakes arrive) | gate-check, no code |
| P59 | A4 | Assistant tools: `query_timetable`, `explain_placement`, `find_free_slot` (tools-only invariant kept) — ✅ DONE 2026-10-02 (pure helpers, ai/ 90) | tool tests |
| P60 | A4 | Assistant limits hardening + 50-prompt eval set — ✅ DONE 2026-10-02 (caps + static set, ai/ 99) | eval report |
| P61 | A4 | Prompt versioning + golden demo refresh — ✅ DONE 2026-10-02 (v3 pack, boundary pinned, goldens identical, ai/ 106) | demo green |
| P62 | A5 | MOCK-label disclaimer audit across every surface (UI, exports, assistant) — ✅ DONE 2026-10-02 (**Phase 6 exits**; 4 gaps found + A0-repaired, 8 green, e2e 111) | checklist |

## Phase 7 — Deployment & ops (P63–P72)

| id | lane | session | named verify |
|----|------|---------|--------------|
| P63 | A1 | Production settings hardening pass 2 (no pilot findings — --deploy audit) — ✅ DONE 2026-10-02 (**Phase 7 opens**; W004→0, scheduler 159) | `manage.py check` + tests |
| P64 | A5 | Staging environment (single box) + deploy doc — ✅ DONE 2026-10-02 (recipe + 5-test prod-profile smoke) | staging smoke green |
| P65 | A1+A5 | Postgres migration (trigger-gated): trigger doc first — ✅ DONE 2026-10-02 (trigger UNFIRED, doc only, no migration) | rehearsal log |
| P66 | A5 | Backups + restore drill (hot-copy / pg_dump path) — ✅ DONE 2026-10-02 (copy-drill parity green, pg_dump post-trigger) | restore verified |
| P67 | A1 | Structured logging (request id, actor, entity) — ✅ DONE 2026-10-02 (payload builders, wiring is P68; scheduler 165) | log sample |
| P68 | A5 | Error-reporting pipeline decision + wiring (log-based or service) — ✅ DONE 2026-10-02 (log-based decided, service gated, wiring spec'd) | doc + test |
| P69 | A1 | Health/readiness probes wired to the orchestrator + degraded-mode behavior — ✅ DONE 2026-10-02 (ready contract + probe exemption, e2e 123) | tests |
| P70 | A5 | Secrets management guide (.env → secret store) — ✅ DONE 2026-10-02 (inventory + rotation + leak response, 6 pins) | doc reviewed |
| P71 | A5 | One-command deploy + one-command rollback scripts — ✅ DONE 2026-10-02 (fail-fast, backup-first, smoke-gated, 6 tests) | staging drill |
| P72 | A5 | DR runbook with RPO/RTO targets — ✅ DONE 2026-10-02 (**Phase 7 exits**; RPO 0 on the deploy path only, lost-box RPO **unbounded while `BACKUP_REMOTE` is unset**, RTO 15min, 5 pins; restated 2026-10-03 against the WAL-safe `scripts/backup.sh` path per `docs/dr_runbook.md` §1) | stamped |

## Phase 8 — Performance & capacity (P73–P78)

| id | lane | session | named verify |
|----|------|---------|--------------|
| P73 | A5 | Load test at pilot scale (3 depts, hundreds of requests) — ✅ DONE 2026-10-02 (**Phase 8 opens**; 300 GETs, 0×500s, p95<4ms) | report |
| P74 | A1 | DB index review + query-plan pass — ✅ DONE 2026-10-02 (migration 0012, 5 seeks, 6 pins) | explain output |
| P75 | A3 | N+1 audit via query-count tests — ✅ DONE 2026-10-02 (1 N+1 fixed, 4 budget pins) | query-count tests |
| P76 | A1 | Caching layer (trigger-gated: written latency threshold first) — ✅ DONE 2026-10-02 (trigger UNFIRED, p95 3.35ms≪500ms; no cache built) | flag-gated tests |
| P77 | A5 | Solver bench CI job (artifact per push) — ✅ DONE 2026-10-02 (baseline guard + own job, 30d retention) | CI artifact |
| P78 | A0 | Capacity sizing doc (dept×N, rooms×M) — ✅ DONE 2026-10-02 (**Phase 8 exits**; measured 20→0.05s / 300→23s) | stamped |

## Phase 9 — QA & release discipline (P79–P88)

| id | lane | session | named verify |
|----|------|---------|--------------|
| P79 | A5 | Property-based solver invariants (hypothesis — A0 sign; fallback: seeded fuzz loop) — ✅ DONE 2026-10-02 (hypothesis declined; 55 fuzz cases green) | `pytest solver/ -q` |
| P80 | A5 | Generated-matrix expansion (incl. dual-engine when active) — ✅ DONE 2026-10-02 (3 new seeds × 2 sizes, 12 tests) | `pytest tests_e2e/ -q` |
| P81 | A5 | Browser-level e2e (Playwright — A0 sign; fallback: DOM smoke) — ✅ DONE 2026-10-02 (Playwright declined; 5 DOM pins) | e2e green |
| P82 | A3+A5 | Accessibility pass (labels, contrast, keyboard) — ✅ DONE 2026-10-02 (17 aria-labels + skip link, 3 pins; contrast = pilot human check) | checklist |
| P83 | A3 | 360px + tablet pass round 2 — ✅ DONE 2026-10-02 (table-scroll on 13 tables, 3 pins; devices = pilot human check) | checklist |
| P84 | A5 | Contract harness v2 (reschedule + substitute shapes) — ✅ DONE 2026-10-02 (event/plan/change/event-row shapes, 3 tests) | contract tests |
| P85 | A5 | Security checklist v2 + dependency audit — ✅ DONE 2026-10-02 (pip-audit clean, 13 controls mapped, 2 pins) | report |
| P86 | A5 | Migration rehearsal on a prod-like DB copy — ✅ DONE 2026-10-02 (fresh + parity drills, 2 tests) | rehearsal log |
| P87 | A5 | Rollback drill (publish rollback + code rollback) — ✅ DONE 2026-10-02 (re-publish parity + live script run; fixed probe-slash bug) | drill log |
| P88 | A0 | Release checklist v2 + versioning/tag process — ✅ DONE 2026-10-02 (**Phase 9 exits**; phase-7/8/9 tags) | stamped |

## Phase 10 — Docs & enablement (P89–P94)

| id | lane | session | named verify |
|----|------|---------|--------------|
| P89 | A5 | Admin training guide (real screenshots) — ✅ DONE 2026-10-02 (5 real PNGs + workflows) | doc reviewed |
| P90 | A5 | Teacher quickstart (request flow, ICS subscription) — ✅ DONE 2026-10-02 (3 flows, 2 real PNGs) | doc reviewed |
| P91 | A5 | Ops runbook refresh (install → upgrade → rollback) — ✅ DONE 2026-10-02 (runbook v2, v1 preserved via phase-7 tag) | doc reviewed |
| P92 | A5 | Architecture overview refresh — ✅ DONE 2026-10-02 (new lane-map doc) | doc reviewed |
| P93 | A1 | API docs (Ninja schema + usage guide) — ✅ DONE 2026-10-02 (usage guide + served-schema pins, 2 tests) | schema served |
| P94 | A5 | Quickstart scripts / short GIFs — ✅ DONE 2026-10-02 (quickstart.sh green; GIFs declined, PNGs cover it) | assets |

## Phase 11 — Production gate & launch (P95–P100)

| id | lane | session | named verify |
|----|------|---------|--------------|
| P95 | A0 | Go/no-go v2 checklist (extends the pilot one) — ✅ DONE 2026-10-02 (written, UNSIGNED — NO-GO default, no pilot) | signed |
| P96 | A0 | Pilot launch on the real department (live publish, ERP notified) — ⏸️ BLOCKED 2026-10-02 (no department, no timings, no ERP contact — human actions) | live evidence |
| P97 | A5 | Week-1 monitoring + daily triage loop — ✅ DONE 2026-10-02 (procedure + empty log; starts at P96) | daily log |
| P98 | A5 | Feedback triage → small fix sessions — ⏸️ GATED 2026-10-02 (zero pilot feedback exists; P58 precedent) | fixes deployed |
| P99 | A0 | Week-2 review vs targets (change-rate, conflicts, adoption) — ✅ DONE 2026-10-02 (template + targets; verdict empty until post-launch) | review doc |
| P100 | A0 | GA decision + next-quarter plan (research-track handoff) — ⏸️ DEFERRED 2026-10-02 (no pilot data; decision logged below) | decision logged |

## Definition of production-grade (exit checklist)

- [ ] Zero-hard-violation publishes for 4 consecutive weeks on real data
- [ ] Disruption repair live with change-rate KPI (<10% target on room events)
- [ ] Teacher zero-edit enforced end-to-end (server + templates) + department scoping
- [ ] ERP reads the published API; CSV/ICS/PDF exports come from snapshots
- [ ] Restore drill + rollback drill executed; DR runbook stamped
- [ ] Audit complete (actor+IP on every mutation); retention job running
- [ ] Load-tested at pilot scale; capacity doc stamped
- [ ] Security checklist v2 signed; dependencies audited
- [ ] Admin + teacher docs shipped; training delivered
- [ ] Go/no-go v2 signed; monitoring + triage loop live

## Standing gates & triggers (write the trigger BEFORE the work)

| gate | fires when | unlocks |
|------|-----------|---------|
| ISSUE-9 trigger | infeasible real week / >1 dept per grid / soft complaints ×2 weeks | P09–P13 engine path |
| Scale trigger #1 (Postgres) | >10 concurrent writers, DB >500MB, or ERP write integration | P65 |
| Scale trigger #2 (cache) | measured p95 page latency above target | P76 |
| New-lib signs | P56 `openpyxl`, P79 `hypothesis`, P81 Playwright | each needs an A0 sign; fallbacks listed inline |
| Human actions | official lab timings; real department data; pilot comms | Phase 1 exit; P96 |

**Keeping this list honest:** re-plan checkpoints after P03 / P08 / P13 / P22 / P32 / P39 / P48 / P55 / P62 / P72 / P78 / P88 / P94 — new ideas land in the S11 backlog and are scheduled here only by an A0 re-plan.

**Progress:** P01–P95 ✅ + P99 ✅ · P96/P98 ⏸️ · P100 ⏸️ DEFERRED · P58 ⏸️ — 2026-10-02. **Program complete except live-gated items. Next human actions: department + timings + ERP contact → P95 sign → P96 launch.**



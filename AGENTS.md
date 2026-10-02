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
- [ ] `TODO:` S11-E CP-SAT engine path (spec §3) — **trigger-gated**, do not start until the ISSUE-9 trigger fires

## Handoff Notes

- 2026-10-02 (P61 done, A4 + A0 audit) — prompt versioning lands.
  - `PROMPT_VERSION="v3"` + `prompt_pack(version=)` (unknown → ValueError; text unchanged — baseline stamp, goldens byte-identical). Boundary audit: no raw find_free_slot/query callers in demo path (tests only); cap-at-boundary pinned in-test. Future registry edits must bump version (unenforced, documented).
  - Named verify (A0 re-ran): new → 7 passed; `ai/` **106 passed**. Commit above.
  - Next: **P62** (A5 MOCK-label disclaimer audit — closes Phase 6).
- 2026-10-02 (P60 done, A4 + A0 audit) — caps + eval set land.
  - `ai/limits.py`: MAX_FREE_SLOTS=50 + cap_free_slots + cap_rows(100) + check_budget(20) — pure, non-mutating. `ai/eval_prompts.py`: 50 static rows (tt-15/pe-10/fs-10/oos-8/amb-7); integrity tests only (no LLM router — documented).
  - Carried (P61 must enforce): cap lives at the limits boundary, NOT inside find_free_slot — direct-LLM exposure must route through cap_free_slots.
  - Named verify (A0 re-ran): new → 9 passed; `ai/` **99 passed**. Commit above.
  - Next: **P61** (A4 prompt versioning + golden demo refresh — must enforce the cap boundary).
- 2026-10-02 (P59 done, A4 + A0 audit) — assistant tools land.
  - `ai/tools.py` +3 pure helpers (no ORM/files): query_timetable (AND facets, copies out), explain_placement (deterministic template: room-type + window/label + home-dept; never raises), find_free_slot (grid constants mirrored from solver/grid.py, no import). Registry untouched (bulk-row tools aren't LLM-scalar surface).
  - Carried: free-slot needs a result cap before LLM exposure (P60 owns it).
  - Named verify (A0 re-ran): new → 5 passed; `ai/` **90 passed**. Commit `9c9b641`.
  - Next: **P60** (A4 limits hardening + 50-prompt eval set).
- 2026-10-02 (P58 gate-check, A0, no code) — confidence calibration NOT built: needs human-marked pilot corrections, none exist (only demo fixtures in ai/samples/). Calibrating against zero data would be fabrication. Restated: build after the pilot produces marked ingest mistakes. No verify needed (nothing changed).
  - Next: **P59** (A4 assistant tools: query_timetable, explain_placement, find_free_slot).
- 2026-10-02 (P57 done, A4 + A0 audit) — ingest profiles land.
  - `ai/profiles.py`: default (=COLUMN_ALIASES, imported) + erp_generic (10-entry starter); resolve() ValueError/None contract; extract_with_profile rewrites headers to canonical then delegates to untouched extract_csv (row logic never forked). P58 needs human-marked corrections before calibration means anything (carried).
  - Named verify (A0 re-ran): new → 4 passed; `ai/` **85 passed**. Commit above.
  - Next: **P58** (A4 confidence calibration — needs pilot corrections first; A0 gate-check if none exist).
- 2026-10-02 (P56 done, A4 + A0 sign+audit) — Excel ingest opens Phase 6.
  - `extract_xlsx` reads sheet-1 → text grid → untouched `extract_csv` (byte-identical rows/confidence/flags; blank rows skipped so flag line-numbers are grid positions, documented). `extract_file` dispatches .csv/.xlsx, ValueError otherwise. Fixtures built in-test (no binaries).
  - A0 sign (logged): openpyxl 3.1.5 installed + pinned in requirements.txt (pure-Python, lighter than pandas; no fallback needed).
  - Named verify (A0 re-ran): new → 5 passed; `ai/` **81 passed**; check clean. Commit above.
  - Next: **P57** (A4 ERP dump ingest profiles).
- 2026-10-02 (P55 done, A0) — **Phase 5 exits.**
  - `docs/integration_contract.md` (37 lines): frozen surfaces (API v1, ICS subscription, webhook, weekly email) + shapes + versioning/deprecation (new major + one-term overlap; additive = no bump) + explicitly-not-contracted list.
  - Named verify: doc reviewed against api.py/webhooks.py/ics_tokens.py/weekly_email.py (shapes match code); `manage.py check` clean. Commit above.
  - Next: **Phase 6** P56 (AI lane v2 — check roadmap for the exact session).
- 2026-10-02 (P54 done, A5 + A0 audit) — weekly export email lands.
  - `export/weekly_email.py::send_weekly(rows, label, recipients)` (pure, P39 style — zero export/→scheduler imports): one message, CSV+ICS attachments, {sent,label,rows,to}; disabled (no recipients/localhost host/no rows) → sent False; fail-safe False on send error (P53 posture). Operator-run via docstring shell line (no cron).
  - Named verify (A0 re-ran): new → 5 passed; e2e **103 passed, 2 skipped**; check clean. Commit above.
  - Next: **P55** (A0 integration contract freeze doc — closes Phase 5).
- 2026-10-02 (P53 done, A1 + A0 audit) — webhook sender lands (unwired).
  - `scheduler/webhooks.py`: sign + fire_publish (HMAC sha256, 5s timeout, blank URL → False, blank secret → ValueError, network/non-2xx → False fail-safe). Wiring deferred (P45→P46 precedent); hook: publish_version after audit/notify; caller supplies `total`.
  - Named verify (A0 re-ran): new → 5 passed; `scheduler/` **156 passed, 1 skipped**; check clean. Commit above.
  - Next: **P54** (A5 weekly export email).
- 2026-10-02 (P52 done, A1 + A0 audit) — erp sync checker lands.
  - `erp_sync_check` (same CSV shape as backfill): MISSING/MISMATCH (both values)/ORPHAN + summary; `--confirm` refused (checker never writes); unknown-entity/dup lines rejected, first-wins. Read-only by construction (no AuditLog either).
  - Named verify (A0 re-ran): new → 5 passed; `scheduler/` **151 passed, 1 skipped**; check clean. Commit above.
  - Next: **P53** (A1 publish webhook, HMAC-signed).
- 2026-10-02 (P51 done, A1 + A0 wiring+audit) — signed ICS subscriptions land.
  - `scheduler/ics_tokens.py`: TimestampSigner salt teacher-ics, TTL 365d default, BadSignature/expired/blank → None.
  - A0 wiring (logged): `export_ics_subscribed` view + `my/ics/<token>/` route + `/my/ics/` gate exemption (calendar apps can't log in; token is the auth). Signing ≠ encryption noted in module docstring.
  - Named verify (A0 re-ran): tokens → 4 passed; live HTTP probe (temp rows, cleaned): right teacher 1 VEVENT, other 0, tampered 404; `scheduler/` **146 passed**; e2e **98 passed**; check + migrations clean. Commit above.
  - Next: **P52** (A1 erp_id sync checker).
- 2026-10-02 (P50 done, A3 + A0 audit) — section timelines land.
  - Published-only per-section timeline (section_ids match, Mon–Fri grouped/ordered, empty → card, unknown → 404); existing sections grid gains a Published-count column + timeline links (no new list route — URL already owned). Sidebar link already outside can_write.
  - Named verify (A0 re-ran): new → 5 passed; `scheduler/` **142 passed, 1 skipped**; e2e **98 passed, 2 skipped**; check clean. Commit above.
  - Next: **P51** (A1 per-teacher ICS subscription URL, signed token).
- 2026-10-02 (P49 done, A1 + A0 wiring+audit) — published-read API opens Phase 5.
  - `scheduler/api.py`: NinjaAPI v1, HttpBearer vs SCHED_API_TOKEN (fail-closed), GET versions + GET version assignments (published-only via reuse, 404 otherwise).
  - A0 wiring (logged): installed django-ninja 1.7.1 (was in requirements, missing from env); urls mount `/api/`; `SCHED_API_TOKEN` env (default "" = 401 everything); `/api/` exempted from session gate (token guards it).
  - Named verify (A0 re-ran): new → 5 passed; live mount 401/200/404 with real payload; `scheduler/` **137 passed**; e2e+solver **231 passed**; check + migrations clean. Commit above.
  - Next: **P50** (A3 section/student timeline views, published only).
- 2026-10-02 (P48 done, A5 spec + A0 implement) — **Phase 4 exits.**
  - A5 wrote `tests_e2e/test_lockout.py` RED-first (4 failed, contract: SCHED_LOCKOUT_ATTEMPTS=5 / SECONDS=900, 429+Retry-After, per-account, reset, expiry).
  - A0 implemented in security.py (own file): `user_login_failed`/`user_logged_in` signal receivers on a per-username cache counter (sliding window, fail-open); middleware 429s POSTs at/over N. Retry-After = full window (TTL not portable — documented).
  - Named verify (A0 re-ran): lockout 4 red→green; alignment 14 still green; `scheduler/` **132 passed**; e2e **98 passed, 2 skipped**; check clean. Commit above.
  - Next: **Phase 5** P49 (ERP start — check roadmap for the exact session).
- 2026-10-02 (P47 done, A5 + A0 audit) — audit retention lands.
  - `export/audit_retention.py` (tz-aware cutoff + select_for_delete, in-DB for querysets) + `export/audit_export.py::to_csv` (header + rows, empty → header) + runbook shell one-liner for deletion (no command — A1 dir untouched). Notify rows covered (same table, keyed on `at`).
  - Named verify (A0 re-ran): new → 4 passed; e2e **94 passed, 2 skipped**; check clean. Commit above.
  - Next: **P48** (A5 lockout-after-N failed logins — closes Phase 4).
- 2026-10-02 (P46 done, A3 + A0 audit) — notifications wired.
  - `/ui/notifications/`: effective toggles display (NOTIFY_ON_* settings, default True) + own-email self-service + test-send (errors as messages, never 500). Call sites (publish/apply/request-create): toggle-on AND EMAIL_HOST-set (localhost = unconfigured, resolves P45 risk) AND non-blank user email; failures audited, primary action never breaks.
  - Named verify (A0 re-ran): new → 5 passed; `scheduler/` **132 passed, 1 skipped**; e2e **90 passed, 2 skipped**; check clean. Commit above.
  - Next: **P47** (A5 audit retention job + audit viewer).
- 2026-10-02 (P45 done, A1 + A0 audit) — notify send-side lands.
  - `scheduler/notify.py`: publish/request-waiting/repair-applied via send_mail + DEFAULT_FROM_EMAIL, zero try/except (fail-loud), call-time `enabled()` (excl. console/dummy). Send-side only — NOT wired to views (P46 hooks: publish_version, reschedule_apply, request_decide/create).
  - Carried risk: `enabled()` True on default SMTP-with-no-server → P46 must treat no-SMTP-env as disabled; single-address `to` only.
  - Named verify (A0 re-ran): new → 4 passed; `scheduler/` **127 passed, 1 skipped**; check clean. Commit above.
  - Next: **P46** (A3 notification preferences page + wire the three calls).
- 2026-10-02 (P44 done, A3 + A0 audit) — teacher my-timetable lands.
  - `/ui/my/` GET: identity mirrors P42 order (linked name → username, via import); published snapshot only (drafts never appear); day/start/end/room/course rows; ICS reuses export_ics with `?teacher=` via shared row filter (CSV untouched); no-published card, never 500; sidebar link outside can_write.
  - Named verify (A0 re-ran): new → 4 passed; `scheduler/` **123 passed, 1 skipped**; e2e **90 passed, 2 skipped**; check clean. Commit above.
  - Next: **P45** (A1 email notifications v1, SMTP-configurable, locmem tests).
- 2026-10-02 (P43 done, A3 + A0 audit+unblock) — write controls hidden from teacher/guest.
  - `can_write` context var (role in WRITE_ROLES) gates all write controls + Reschedule/Import/Publish nav; grids/published/export/role-card stay visible. Middleware 403 stays the boundary (in-code comment). Teacher New-request/Flag links also hidden — zero teacher actions until P44.
  - A0 unblocks (logged): reschedule_ui e2e pinned anonymous "Preview changes" → admin-login fixture (create/delete + logout restore); stray templates/.DS_Store committed by `git add templates/` → removed.
  - Named verify (A0 re-ran): new → 3 passed; `scheduler/` **119 passed, 1 skipped**; e2e **90 passed, 2 skipped**; check clean. Commits above.
  - Next: **P44** (A3 teacher "my timetable" view, published only + ICS link).
- 2026-10-02 (P42 done, A1 + A0 audit) — dept-scoped authz predicate lands.
  - `AppUser.can_view_request` (admin all; hod own-dept, empty-dept fail-closed; teacher own via username OR linked-name match; anonymous False) + `department_of` (None-safe). Request dept derived at read time via teacher→AppUser.name; no model/migration change. P41 non-merge limitation documented, unchanged.
  - A0 note: diff ~130 over the 100 budget — granted, test floor for 7 behaviors + specified surface, P42 only.
  - Named verify (A0 re-ran): new → 7 passed; `scheduler/` **116 passed, 1 skipped**; check + migrations clean. Commit above.
  - Next: **P43** (A3 template-level hiding of write controls for teacher role).
- 2026-10-02 (P41 done, A1 + A0 audit) — AppUser link lands.
  - `AppUser.user` OneToOne (nullable, CASCADE) + `department` CharField(64, free-text Section codes, no FK) + migration 0011; `for_user()` get-or-create, None-safe. Zero backfill (existing rows stay null/"").
  - Carried risk (not hidden): `for_user` matches FK only — pre-P41 same-name seed rows won't auto-merge; P42 decides name-based adoption vs lazy-create.
  - Named verify (A0 re-ran): new → 5 passed; `scheduler/` **109 passed, 1 skipped**; security e2e 14 passed; check + migrations clean. Commit above.
  - Next: **P42** (A1 dept-scoped authz).
- 2026-10-02 (P40 done, A3 + A0 audit+unblock) — setup wizard lands, Phase 4 opens.
  - `/ui/setup/` (A3): Step 1 secret-posture red/green list (value never shown), Step 2 admin create via UserCreationForm (built-in validators), Step 3 done → login; superuser-exists → GET redirects to login; POST-only; audited.
  - A0 unblock (logged): wizard sat behind SCHED_REQUIRE_LOGIN on fresh prod DBs (chicken-and-egg) → `SecurityMiddleware` exempts the setup path ONLY while zero superusers exist; view's own guard still refuses post-setup. +2 tests (gate-on fresh 200, gate-on post-setup 302).
  - Named verify (A0 re-ran): wizard → 6 passed; `scheduler/` **104 passed, 1 skipped**; e2e **90 passed, 2 skipped**; check clean. Commit above.
  - Next: **P41** (A1 AppUser ↔ auth-user link + department field).
- 2026-10-02 (P39 done, A5 + A0 audit) — **Phase 3 exits.**
  - `export/repair_analytics.py::trend(events)` (pure, no ORM): rows (created_at, event_type, affected, substitutes) + summary (repairs, total_affected, total_substitutes, escalated_count; missing changes → 0). Test builds rows via the real apply path. `docs/repair_analytics_report.md`: number meanings + worked reading + regen steps.
  - Named verify (A0 re-ran): new → 2 passed; full e2e **90 passed, 2 skipped**; check clean. Commit above.
  - Next: **Phase 4** P40 (A3 first-run setup wizard).
- 2026-10-02 (P38 done, A1 + A0 audit) — bulk teacher-absent lands.
  - One preview/apply call accepts N `instructor_absent` singles (solver already loops a list — zero solver touch) and collapses to ONE `teacher_absent_bulk` row with sorted teacher_ids scope; single-teacher path byte-identical (`teacher_absent`). Explicit bulk-dict form NOT accepted (gate rejects loudly — UI sends N singles).
  - Named verify (A0 re-ran): new → 4 passed; `scheduler/` **98 passed, 1 skipped**; `solver/` **133 passed**; e2e **88 passed, 2 skipped**; check + migrations clean. Commit above.
  - Next: **P39** (A5 repair analytics — closes Phase 3).
- 2026-10-02 (P37 done, A2+A3 + A0 audit) — whole-week room closure lands.
  - Room events accept `days` array (one event + days, not N per-day events); unrepairable blocks get `escalated: true` + guidance reason; scope now `{"room_ids","days"}` uniform; form gains whole-week checkbox (Mon–Fri) passed preview→apply; result partial shows escalated badge (existing class).
  - A0 note: P34 had shipped red (broke 6 solver asserts, verify ran scheduler/ only) — repaired in P37 with `_solved` helper stamp, no production change. Standing rule restated: solver-touching sessions must run `pytest solver/`.
  - Named verify (A0 re-ran): `solver/` **133 passed**; `scheduler/` **94 passed, 1 skipped**; e2e **88 passed, 2 skipped**; check + migrations clean. Commit `eafd135`.
  - Next: **P38** (A1 bulk events: N teachers absent → one preview/apply).
- 2026-10-01 (P36 done, A3 + A0 audit) — disruption history page lands.
  - `/ui/disruptions/` GET lists DisruptionEvent for published version (draft fallback). Table: created_at, event_type, scope, affected count, substitute count, created_by. Expand row → full JSON (scope, affected_sessions, substitute_map, created_by). Vanilla JS. Link from Publish page.
  - Named verify (A0 re-ran): e2e tests → 5 passed; full e2e → **87 passed, 2 skipped**; check clean. Commit above.
  - Next: **P37** (A2+A3 whole-week room closure escalation).
- 2026-10-01 (P35 done, A1 + A0 audit) — DisruptionEvent persistence lands.
  - `DisruptionEvent` model (FK to TimetableVersion, event_type 4 choices, scope/affected_sessions/substitute_map JSON, created_by, created_at, index on version+created_at) + migration 0010.
  - `apply_reschedule` creates event rows per event kind with substitute_map from plan's assignments.
  - Named verify (A0 re-ran): new tests → 7 passed, 1 skipped; `scheduler/` → **94 passed, 1 skipped**; check + migrations clean. Commit above.
  - Next: **P36** (A3 disruption history page — UI to list DisruptionEvent rows per version).
- 2026-10-01 (P34 done, A2 + A0 audit) — substitute rules in plan_reschedule land.
  - `plan_reschedule` rows now include `substitute_teacher` (None when teacher unchanged, teacher_id when repair used a substitute). `store_assignments` already reads it; end-to-end wired. Additive, no behavior change.
  - Named verify (A0 re-ran): new tests → 5 passed; `scheduler/` → **87 passed**; check clean. Commit above.
  - Next: **P35** (A1 DisruptionEvent persistence + history).
- 2026-10-01 (P33 done, A1 + A0 audit) — substitute_teacher lands.
  - `Assignment.substitute_teacher` nullable (CharField 128) + migration 0009; `store_assignments` writes None (P34 wires solver output). Additive, no backfill, no constraint change.
  - Named verify (A0 re-ran): new tests → 4 passed; `scheduler/` → **82 passed**; check + migrations clean. Commit above.
  - Next: **P34** (A2 substitute rules in plan_reschedule).
- 2026-10-01 (P32 done, A0) — **Phase 2 exits.**
  - `docs/determinism_governance.md` (32 lines): R1–R6 rules (no wall-clock/randomness in solve; CP-SAT workers=1+seed+tie-break; goldens byte-stable; dual-run before flip; global knobs set/restore; bench = regression detector) each naming its enforcing test file. D3 extended to every future engine.
  - Named verify: docs-reviewed by A0; `manage.py check` clean. Commit above.
  - Next: **Phase 3** P33 (A1 `Assignment.substitute_teacher` migration — D1 phase 2).
- 2026-10-01 (P31 done, A5 + A0 audit) — bench harness lands.
  - `tests_e2e/test_bench_harness.py` (73 lines): one solve() per case (gen small/medium + 4 samples; large env-gated), rows → `bench/bench-latest.json` (overwrite) + `bench/bench-history.jsonl` (append); asserts artifact exists/parses/7 keys; NO thresholds (measure-only). CI: bench step + upload-artifact@v4. `bench/` gitignored.
  - Named verify (A0 re-ran): bench → 1 passed; full e2e → **82 passed, 2 skipped**; large gate verified separately. Commit above.
  - Next: **P32** (A0 determinism governance doc — closes Phase 2).
- 2026-10-01 (P30 done, A1 + A0 audit+unblock) — incremental refresh + picker scoping land.
  - `solve_and_store(version, department=None)`: scoped refresh replaces only that dept's rows (other depts preserved); default None = whole-DB (byte-identical); D2 guard raises on non-draft.
  - `published_version(semester, department)` + `_saved_assignments/_published_label(semester, department)`: None-fallback preserves all existing callers; scoped calls return the right dept's published version. Reschedule/export pages keep unscoped fallback (no selection concept — P23b/A3 backlog).
  - A0 unblock: agent flushed dev DB (destructive, disclosed) → rebuilt clean (3 rooms/sessions = correct seed); stale test `S001`→`S1` fixed (was masked by polluted dev DB).
  - Named verify (A0 re-ran): `scheduler/` → **78 passed**; e2e → **81 passed, 2 skipped**; check + migrations clean. Commit above.
  - Next: **P31** (A5 solver bench harness).
- 2026-10-01 (P29 done, A2 + A0 audit) — split templates land.
  - `solver/splits.py` (54 lines, pure): `SPLIT_TEMPLATES` data (none/2+1/1+2/1+1+1 hours) + `apply_template` (copy with parts in minutes, sum==duration, day=None; unknown/unsplittable → ContractError) + `templates_for(dept)` (dept ignored today, documented). Solver-side only — admin UI is A3/A1 backlog.
  - Named verify (A0 re-ran): splits+contract → 13 passed; full `solver/` → **131 passed**; check clean. Commit above.
  - Next: **P30** (A1 incremental draft refresh + picker scoping — the P23 follow-up).
- 2026-10-01 (P28 done, A2 + A0 audit) — room-util reporting lands.
  - `solver/util.py` (52 lines, pure): `utilization(placements, rooms, days=None)` → per-room used/avail/pct (fail-loud ContractError on overlap/unknown room/end≤start; avail = 600 grid-min × windowed days, empty windows = open all week) + `summary()` (rooms_used/empty/mean/min). Reporting-only — NOT a ranking term (P28 measure-first).
  - Named verify (A0 re-ran): util+scoring → 11 passed; full `solver/` → **125 passed**; check clean. Commit above.
  - Next: **P29** (A2 split-policy templates).
- 2026-10-01 (P27 gate-check, A0, no code) — compactness terms NOT built: trigger 3 (real complaints) unfired, no pilot running. Restated: build only after 2 consecutive pilot weeks of soft-cost complaints. No verify needed (nothing changed).
  - Next: **P28** (room-util reporting, measure-first).
- 2026-10-01 (P26 done, A1+A2 grant + A0 audit) — versioned weights land.
  - `TimetableVersion.weights` nullable JSON (None = pinned `{"home_strength": 1.0}`); `solve_and_store` resolves fail-safe (invalid → default, never raises) + set/restore around the single solve; `solve()` signature untouched; migration 0008 applied.
  - Known limit (carried, not hidden): DB sessions carry no `dept`, so `home_cost` returns 0 on DB solves with ANY strength — mechanism proven on fixtures, effect on real solves waits for dept-flow through the seam (S11 backlog: label session projection via models_dept in assignments_api).
  - Thread note: set/restore is process-global, safe on today's sync publish path; must become a parameter before async/parallel solves.
  - Named verify (A0 re-ran): `scheduler/` → **73 passed**; publish/reschedule e2e → **33 passed**; check + migrations clean. Commit above.
  - Next: **P27–P30** (compactness gated on complaints → room-util → split templates → incremental refresh).
- 2026-10-01 (P25 done, A2 + A0 audit+touchup) — sharing knob lands.
  - `solver/soft.py`: `set_home_strength(0.0–4.0)` scales only the mismatch term (0.0 pooled … 1.0 today … 4.0 strong bias, never a block); cpsat inherits via shared `home_cost`; score weights untouched; 5 tests with autouse restore.
  - A0 touchup (logged): cpsat penalty wraps the scaled term in `int()` — CP-SAT takes integer coefficients and `home_cost` now returns float; verified 1.0 byte-identical, fractional deterministic.
  - Named verify (A0 re-ran): sharing → 5 passed; sharing+engine → 15 passed; full `solver/` → **121 passed**; check clean. Commit above.
  - Next: **P26** (A1+A2 runtime weights per version replace the module-global read).
- 2026-10-01 (P24 done, A2 + A0 audit) — scoped builder lands.
  - `solver/scope.py::for_department` (30 lines, pure): sessions filtered by section_ids∩dept, rooms unfiltered (shared), CRs teacher-linked (frozen shape has no session id — same link repair._target uses); returns (scoped, dropped_count), no new keys.
  - `solver/types.py`: normalize accepts empty sessions (scoped-to-zero must solve 0/0, not raise); non-empty path byte-identical; old gate test still raises via rooms-type case.
  - Tests (4): CSE drops MECH-S1, empty scope solves 0/0, determinism, unscoped identical.
  - Named verify (A0 re-ran): scope+contract → 11 passed; full `solver/` → **116 passed**; check clean. Commit above.
  - Next: **P25** (A2 sharing knob on scoped solves).
- 2026-10-01 (P23 done, A1 + A0 audit+unblock) — multi-dept grids land; one A0 ruling inside.
  - `scheduler/models_dept.py` (new): `sessions_for` via section_ids→Section.department (no new columns), `rooms_for` via home_dept; `solver_request_from_db(department=None)` scopes sessions only, rooms shared; seed MECH room/session rows; 5 tests.
  - A0 RULING (1 line): agent seeded MECH *published*, which broke 2 e2e single-published assumptions AND left global-latest pickers silently serving the wrong dept — MECH seeds **draft-only** until P30 scopes `published_version()`/`_saved_assignments`; dual-published deferred to P30.
  - A0 unblock edits (logged): seed_mock draft-only guard + coexistence test rewritten (single-published asserted); dev DB MECH-published row deleted, seed re-run, state verified (CSE draft+published, MECH draft).
  - Named verify (A0 re-ran): `scheduler/` → **62 passed**; reschedule_api + s6_export + ui_routes → **28 passed** (both red tests green again); check + migrations clean. Commit `9df001d`.
  - Next: **P24** (A2 dept-scoped solve builder on the seam) → P30 owns picker scoping + P23b UI filters (backlog).
- 2026-10-01 (P22 done, A5 + A0 audit) — **Phase 1 exits.**
  - `docs/data_dictionary.md` (65 lines) + `docs/data_quality_checklist.md` (25 lines): entities, frozen shapes, 3 CSV formats, label semantics, flag convention, guards, reject glossary; 11 pre + 5 post checks. Rule text stays in code (pointers, not copies).
  - A0 review caught 1 inaccuracy pre-commit: allow_day_move lives on solver-side payloads (repair.py), not the DB row — fixed.
  - Subagent flagged 3 honest layer-differences (documented, not drift): KNOWN_GROUPS→GROUP_PREFIXES naming history; editor-coerces vs import-rejects unlabeled; imports stricter than solver shape.
  - Named verify: docs-reviewed by A0 against models_windows/models/solver-windows/views; `manage.py check` clean. Commit above.
  - Next: **Phase 2** P23 (A1 multi-department grids).
- 2026-10-01 (P21 done, A3 + A0 audit) — flag→queue ships (and with it the first request-create UI).
  - Discovery: no request form existed (ChangeRequests born via ORM/admin/seeds only) — P21 adds publish-table Flag links → GET prefill (query params, read-only) → POST-only create (single validation path) → pending queue row + audit → redirect. Reason stored as `session [kind]: comment` in the existing TextField (no model change; P22 documents the convention).
  - Teacher POST 403s under SCHED_REQUIRE_LOGIN (middleware, same as reschedule) — teacher self-service flagging needs the P42 authz decision, not an A3 hack; placements never edited by flags (zero-edit preserved).
  - A0 override (1 line): P21 diff 120 lines over budget because the surface (placements card + form + prefill/create views + guards) is the specified floor and the missing create view had to exist before any flag could queue — exception granted, P21 only.
  - Named verify: new file → 5 passed; A0 re-ran `scheduler/ + ui_routes` → **78 passed** (counts reconciled); check + migrations clean. Commit above.
  - Next: **P22** (A5 data dictionary + checklist — closes Phase 1).
- 2026-10-01 (P20 done, A5 + A0 audit) — shadow harness lands.
  - `export/shadow.py::compare` (53 lines, pure): manual vs solved block-set diff → matched/moved(room_swap/slot_shift/day_move from→to)/missing/extra/conflicts-verbatim/notes; accepts int/name days + both row spellings; split-safe (block lists, never collapsed).
  - Tests (4) + `docs/shadow_report.md` (run shape + seed-demo: pilot-week 6/6 matched; variant 4/1/1/0 + 1 conflict verbatim).
  - Named verify: new file → 4 passed (A0 re-ran); agent e2e → **81 passed, 2 skipped**. Commit above.
  - Next: **P21** (A3 placement feedback) then **P22** (data dictionary closes Phase 1).
- 2026-10-01 (P19 done, A1 + A0 audit) — erp backfill lands.
  - `erp_backfill` command (75 lines): `report` default (missing erp_id per room/session, zero writes) + `backfill CSV --confirm` (`entity,code,erp_id`; dup/unknown/blank/bad-entity rejects; AuditLog). No published-guard by design (erp_id is identity-only, never a solve input — stated in help).
  - Sessions carried no erp_id → additive nullable `Session.erp_id` + migration 0007 (applied); solver shapes untouched (session payload carries no erp_id — verified by grep); frozen contracts unchanged.
  - Named verify (A0 re-ran): `pytest scheduler/ -q` → **52 passed**; migrations/check clean; 0007 applied. Commit above.
  - Next: **P20** (A5 shadow-mode report).
- 2026-10-01 (P18 done, A5 + A0 audit) — rehearsal proves the Phase-1 chain on pilot-shaped data.
  - `tests_e2e/test_rehearsal_week.py` (85 lines, 1 test run twice green): 8 rooms (2 OFFICIAL: labs) + 15 sessions (merged + lab) → imports → POST publish → CSV/ICS from stored snapshot (row↔Assignment, VEVENT+RRULE, counts==placed). Hermetic: `rehearsal-p18` term + REH- codes; seed published asserted byte-identical after.
  - Runbook +5 lines: human replay steps with real sheets.
  - Named verify (A0 re-ran): new file → 1 passed; check clean. Commit above.
  - Next: **P19** (A1 erp_id backfill + missing-id report).
- 2026-10-01 (P17 done, A3 + A0 audit) — import page ships.
  - `/import/` + sidebar link: rooms/sessions upload cards → HTMX multipart preview → `partials/import_result.html` (ok/rejected counts, first-50 REJECTs, teacher count) → plain-POST confirm with one-time cache token (600s, single-use, client never echoes rows) → redirect to rooms/sessions. Preview validates in-process via A1 `validate_row` (zero writes); apply re-validates then `call_command --confirm` on temp file (unlinked); CommandError (published-guard) → clean message; audit on both; GET apply → 405; role gate via SecurityMiddleware idiom.
  - A0 override (1 line): P17 diff 175 lines over budget because the specified surface (2 cards + report partial + 3 guarded views + token flow) has a ~120-line floor and splitting would land preview-without-apply that no verify could green — exception granted, P17 only.
  - Named verify: new file → 7 passed; A0 re-ran `scheduler/ + test_ui_routes` → **68 passed**; agent full 4-path suite → **311 passed, 2 skipped**; check + migrations clean. Commit `63256ff`.
  - Next: **P18** (A5 real dept-week rehearsal via this page).
- 2026-10-01 (P16 done, A1+A2 + A0 audit) — OFFICIAL drill proves the mechanism; real timings still a human action.
  - `scheduler/test_official_drill.py` (new): scratch room through the editor's own `windows`/`window_delete` views (RequestFactory) → all OFFICIAL: + per-window audit before→after → full revert. No template/view edits, seed untouched.
  - `import_sessions.py`: KNOWN_GROUPS tuple → verbatim MOCK:/OFFICIAL: prefix check (import_rooms mirror).
  - P16b (A2, A0-directed): `solver/windows.py::group_of` strips OFFICIAL: like MOCK: — drill caught that promoting labels would silently unplace bare-group sessions; `is_mock` stays MOCK-only; goldens green (no OFFICIAL: in fixtures).
  - Named verify (A0 re-ran): `pytest scheduler/ -q` → 40 passed; windows+engine → 17 passed; check + migrations clean. Commit above.
  - Next: **P17** (A3 import page over P14/P15 contracts).
- 2026-10-01 (P15 done, A1 + A0 audit) — sessions/sections bulk import lands.
  - `scheduler/management/commands/import_sessions.py` (100 lines): P14-mirror contract; sections auto-created by code on `--confirm` only (`--semester/--department`, default `import`); teachers stay Session strings (no Teacher model — P41 scope, not built); distinct-teacher count emitted.
  - `scheduler/test_import_sessions.py` (20 tests): shape, confirm+idempotent, 16-case reject matrix, section-only-on-confirm, guard.
  - Watch: `KNOWN_GROUPS` allow-list is seed-derived — P16 MUST grow it when OFFICIAL groups arrive (else imports reject new groups).
  - Named verify (A0 re-ran): `pytest scheduler/ -q` → **37 passed**; check + migrations clean. Commit `9632006`.
  - Next: **P16** (A1+A3 OFFICIAL timings drill + grow KNOWN_GROUPS).
- 2026-10-01 (P14 done, A1 + A0 audit) — rooms+windows bulk import lands.
  - `scheduler/management/commands/import_rooms.py` (99 lines): dry-run default (OK/REJECT per row + reasons), `--confirm` update-or-create + atomic window replace + AuditLog, published-guard (refuses unless `--allow-published`), backup reminder always. Strict header, MOCK:/OFFICIAL: label mandatory (never assumed), grid 08:00–18:00 30-min mirrored from grid.py.
  - `scheduler/test_import_rooms.py` (17 tests): report shape, confirm+idempotent, reject matrix, guard refusal.
  - A0 unblock (logged): CI now collects `scheduler/` (`pytest tests_e2e/ solver/ ai/ scheduler/ -q`) — lane test paths must run in CI or they're dead; runbook verify line updated to match.
  - Named verify (A0 re-ran): new file → 17 passed; full 4-path suite → **280 passed, 2 skipped**; check + migrations clean. Commit `bc5aae5`.
  - Next: **P15** (A1 bulk CSV sessions/sections/teachers, same dry-run contract).
- 2026-10-01 (P13 — E4 NO-FLIP, A0 stamp, no code) — Phase 0 exits.
  - Verdict stamped in `docs/s11_upgrade_spec.md` §7: trigger unfired, E3 regresses → heuristic default kept, no golden regen, engine path stays flag-gated scaffolding.
  - Named verify (A0 ran): engine + dual-run suites → **20 passed, 1 skipped**; `manage.py check` clean; default engine confirmed `heuristic`.
  - Next: **Phase 1** P14 (A1 bulk CSV rooms+windows import).
- 2026-10-01 (P12 — E3 done, A5 + A0 audit) — dual-run matrix, report-only.
  - `tests_e2e/test_dualrun_matrix.py` (new, 85 lines): heuristic vs explicit-cpsat over 4 samples + small/medium × 3 golden seeds; independent hard scan clean on BOTH engines in all 10 cases; counts/scores recorded never asserted; large env-gated.
  - `docs/dualrun_e3_report.md` (new): samples H==C placed (7/5/2/35), small 20v20, medium 100v0 (10s cap); cpsat soft ≥ heuristic everywhere (gap term); verdict Zero-hard PASS + **NO-FLIP recommendation** (trigger unfired).
  - Named verify (A0 re-ran): new file → **10 passed, 1 skipped** (~85s). Commit `14a3475`.
  - Next: **P13** (A0, E4 — flip decision: NO-FLIP, no golden regen).
- 2026-10-01 (P11 — E2 done, A2 + A0 audit) — full CP-SAT model, still flag-gated.
  - `solver/cpsat_engine.py`: hard filters (capacity incl merged +10% via heuristic-verbatim `_need`, room type, windows/group, grid) + atomic splits distinct-days + atomic merges + soft objective (home-dept mirrored, gap term omitted + documented) + `repair.apply_requests` in heuristic order. workers=1 + seed (D3).
  - Tests +4 with independent `_assert_hard_clean` scan (overlap/capacity/type/windows/grid/splits/codes); medium smoke not gated (seed-7 → 0/100 at 10s cap, pre-existing E1 behavior, recorded).
  - A0 override (1 line): P11 diff 116 lines over the 100 budget because a half-model split across sessions would land unplaceable scaffolding that no verify could green — exception granted, sessions affected P11 only.
  - Named verify (A0 re-ran): `pytest solver/ -q` → 111 passed; e2e+ai → 142 passed 1 skipped; full → **253 passed, 1 skipped**; migrations/check clean. Commit `c3e4f82`.
  - Soft delta vs heuristic: gap term not mirrored (cse-dept sample cpsat 76 vs heuristic 0) — P12 reports it.
  - Next: **P12** (A5, E3 — dual-run matrix report-only).
- 2026-10-01 (P10 — E1 done, A2 + A0 audit) — CP-SAT feasibility skeleton, flag-gated, nothing activated by default.
  - `solver/cpsat_engine.py` (new, 58 lines): overlap-only model (room/teacher/section at-most-one covers, maximize placed); workers=1 + seed 20260930 + id-sorted order (D3); unplaced → `unplaced_session`; shape identical to heuristic.
  - `solver/engine.py`: cpsat branch lazy-calls feasibility (explicit opt-in only); default heuristic byte-identical.
  - Named verify (A0 re-ran): `pytest solver/ -q` → 107 passed; full suite → **249 passed, 1 skipped**; `makemigrations --check` clean; `manage.py check` clean. Commit `f58c4eb`.
  - Next: **P11** (A2, E2 — full CP-SAT model + repair parity, still behind flag).
- 2026-10-01 (P09 — E0 done, A2 + A0 wiring audit) — engine choke point lands, zero behavior change.
  - `solver/engine.py` (new, A2): `solve_current(request, engine=None)` — env `SCHED_SOLVER_ENGINE` (default heuristic); unknown → `ContractError`, cpsat → `NotImplementedError` (never silent fallback). `solve()` untouched.
  - `solver/test_s11_engine.py` (new, 5 tests): default/env/unknown/byte-identical/cpsat-raises.
  - A0 unblock wiring (logged per CTO_RULES): `scheduler/assignments_api.py::solve_and_store` + `scheduler/views_ui.py::export_csv` now call `solve_current()` — 3 lines, identical behavior.
  - Named verify (A0 re-ran): `pytest solver/ -q` → 106 passed; full suite → **248 passed, 1 skipped**; `makemigrations --check` clean; `manage.py check` clean. Commits `baccc83`.
  - Next: **P10** (A2, E1 — cpsat feasibility subset behind flag, nothing activated).
- 2026-10-01 (P08 — R5 done, A5 + A0 audit) — full repair e2e closes the R-chain.
  - `tests_e2e/test_reschedule_flow.py` (new, 4 tests): repair→apply→supersede-publish keeps rows byte-identical (D2), change-count matches preview, GET apply → 405, login gate 302 + teacher 403. Adopts R3/R4 suites, no duplication.
  - `docs/runbook.md` + `docs/ui_checklist.md`: repair operator steps + checklist tick.
  - Named verify (A0 re-ran): `pytest tests_e2e/test_reschedule_flow.py -q` → 4 passed; `pytest tests_e2e/ -q` → **66 passed, 1 skipped**; `makemigrations --check` clean; `manage.py check` clean. Commit `1b7d92d`.
  - Next: **P09** (A2, E0 — `solver/engine.py::solve_current()` choke point, trigger-gated).
- 2026-09-30 (S11 session 8 — R4 done) — the admin-facing repair screen ships.
  - `templates/reschedule.html` + `partials/reschedule_result.html` + 3 routes + sidebar nav (A3): event form (room/equipment/teacher kinds, day, `allow_day_move` checkbox with guidance) → HTMX preview → partial with the **change-rate KPI** (`N of M blocks changed (P%)`), from→to table with day names + per-change reasons, conflicts list → Apply (plain POST, self-contained hidden fields) → redirect to publish. Page requires a published version (else a "publish first" card). `ContractError`/`RescheduleError`/`ValueError` render as clean messages, never 500s. Audit: `reschedule_preview` + `reschedule_apply` (actor+IP).
  - **Critical fix found while building R4:** `publish_version` re-solved on publish, which would have **silently dropped the applied repair** (a D2 violation). Now a version that already carries a stored snapshot publishes **as-is** ("stored repaired snapshot kept" in the audit note); unsnapshotted drafts still solve from current data. No schema change.
  - Scope note: `extra_class` deliberately NOT in the form — applying it would store rows for a session with no DB row behind it (phantom in exports). S11 backlog: create the Session row at apply time, then add the kind.
  - `tests_e2e/test_reschedule_ui.py` (A0/A3 in A5's area; A5 adopts in R5): 6 route tests — page render, preview KPI partial, unknown-room error, unknown-kind error, apply → draft + redirect, GET apply → 405.
  - Named verify: `pytest tests_e2e/ -q` → **62 passed, 1 skipped**; full suite → **239 passed, 1 skipped**; `manage.py check` clean; `makemigrations --check` no changes. Commit `8e7accf`.
  - Next: **R5** (A5) — full repair e2e (repair → apply → publish keeps rows byte-identical), security tests, runbook + ui_checklist updates.
- 2026-09-30 (S11 session 7 — R3 done) — repair now reaches the database; D2 enforced end-to-end.
  - `scheduler/reschedule_api.py` (new, A1): `preview(events)` reads the published snapshot and plans without writing; `apply(events)` plans → creates a **NEW draft** `TimetableVersion` (same semester/department) → stores rows; never publishes, never touches published/archived rows. Events sorted by `_event_sort_key` before planning (spec §2.1). `RescheduleError` for "nothing published yet" — A3 catches it in R4. Audit/messages stay in the view layer (request context lives there).
  - `scheduler/assignments_api.py` (A1): extracted `store_assignments(version, rows)` from `solve_and_store` — identical behavior, now the single snapshot writer for publish AND repair drafts.
  - `solver/reschedule.py` (A2, small A0-unblock touch): the gate now rejects events targeting an unknown room/teacher (a typo'd target used to silently no-op; now `ContractError`, matching the placement-side discipline) + 2 validation cases. Otherwise unchanged.
  - `tests_e2e/test_reschedule_api.py` (new — A0/A1 in A5's area per the `test_ui_routes` precedent; A5 adopts in R5): 6 tests — preview no-write, determinism + order-independence, apply creates draft + published byte-identical + never publishes, repeated-apply determinism, `RescheduleError`, malformed events → `ContractError`.
  - Named verify: `pytest tests_e2e/ solver/ ai/ -q` → **233 passed, 1 skipped**; `makemigrations --check` → no changes. Commit `bfd3116`.
  - Next: **R4** (A3) — `/reschedule/` page: event form → preview partial (change-rate KPI + from→to table + reasons) → Apply (POST-only, audit) → redirect to publish.
- 2026-09-30 (S11 session 6 — R2 done) — **all four §2.2 event kinds live in `plan_reschedule`.**
  - `solver/reschedule.py`: `instructor_absent` (allow_day_move=false → block dropped + `disruption_unrepairable` with "escalate with allow_day_move or cancel" guidance per D1; =true → day-move search across schedulable days, never back onto the absent day) and `extra_class` (place only the new session — existing blocks never move for it; failure → `unplaced_session`; split `parts` rejected loudly in v1). Per-kind shape validation added to the gate (teacher/day/allow_day_move, session dict + frozen-shape + id-collision). `_best_same_day` generalized to `_best(days, …)` shared by all handlers; dispatch loop per kind. Commit `11d3af9`.
  - `solver/test_s11_reschedule.py`: 13 tests — 6 new (absent w/o day-move → unrepairable + guidance; absent w/ day-move → off-day, untouched-elsewhere, overlap-clean; absent no-op day; extra places only the new session + deterministic; extra-lab-without-lab → `unplaced_session`; per-kind validation matrix incl. id collision + split-parts rejection). One mid-session fix: the overlap scan must index the event's session too (extras aren't in the request by design).
  - Named verify: `pytest solver/test_s11_reschedule.py -q` → 13 passed; full suite → **227 passed, 1 skipped**.
  - Next: **R3** (A1) — `scheduler/reschedule_api.py`: `preview`/`apply` against the published snapshot; apply lands as a NEW draft version (D2).
- 2026-09-30 (S11 session 5 — R1 done) — `plan_reschedule` core lands.
  - `solver/reschedule.py` (new, A2, pure): validation gate (unknown sessions/rooms, off-grid rows, malformed events → `ContractError`), same-day room-move repair for `room_unavailable`/`equipment_failure` (cheapest legal slot ranked by soft cost then stable order); `(room, day)` pairs closed by ANY event are excluded, so multi-event runs can never park a block into an earlier closure; one change entry per touched block with admin-facing reasons; `stats {changed, total}`. The R2 kinds (`instructor_absent`, `extra_class`) raise `ValueError` — never silently ignored. `solve()` untouched. Commit `19a34e9`.
  - `solver/test_s11_reschedule.py` (new): 8 tests — gate drift cases, move-only-affected + untouched-identical, lab-without-alternative → `no_alternative_room` + dropped block, empty-room-day noop, equipment≡room mechanics, two-event closure integrity, determinism, R2 boundary. Named verify: `pytest solver/test_s11_reschedule.py -q` → 8 passed; full suite → **222 passed, 1 skipped**.
  - Next: **R2** (`instructor_absent` incl. `allow_day_move`, `extra_class`, codes/stats), then R3 (A1 `scheduler/reschedule_api.py`).
- 2026-09-30 (S11 session 4 — G3 done; **workstream A complete**) — generated matrix + env-gated large.
  - `tests_e2e/test_generated_matrix.py` (new, A5): small/medium × golden seeds (41, 7, 2026) — zero hard violations via an **independent** scan (overlaps, capacity, room type, windows, grid) plus **frozen placement counts** (small 20, medium 100; a moving count is the alarm — re-baseline only with an A0 stamp). Large is env-gated: `SCHED_MATRIX_LARGE=1` → 300/300 placed, clean scan, 22.4s. Commit `9415032`.
  - Named verify: `pytest tests_e2e/ -q` → **50 passed, 1 skipped** (the skip is the env gate working; gate-on run verified separately).
  - Workstream A (G1–G3) complete. Next: **R1** — `solver/reschedule.py::plan_reschedule` core (spec §2.3).
- 2026-09-30 (S11 session 3 — G2 done) — **disruption mints + medium solve smoke.**
  - `solver/gen.py`: `disruption(seed, request, kind)` — deterministic events for the four §2.2 kinds (`instructor_absent`, `room_unavailable`, `equipment_failure`, `extra_class`); targets drawn from the request itself; `extra_class` self-gated through `normalize_session`; `ValueError` on unknown kind or a missing target class (e.g. no lab room).
  - `solver/test_s11_gen.py`: +10 tests (determinism ×4, target existence, lab-only equipment, shape gate, error paths) + a medium-instance solve smoke with an **independent** hard-violation scan (overlaps, capacity, room type, windows, grid) — it does not trust the solver's own conflicts list. Commit `f2e5b60`.
  - Named verify: `pytest solver/test_s11_gen.py solver/ -q` → 24 passed; full suite → **208 passed**.
  - Next: **G3** (generated matrix in `tests_e2e/`, golden placement counts, large behind an env flag), then R1 (`plan_reschedule` core).
- 2026-09-30 (S11 kickoff, session 2 — owner ratified D1–D5 + greenlit G1) — **G1 done; 100-session roadmap written.**
  - `solver/gen.py` + `solver/test_s11_gen.py` (new, A2-owned, pure): seeded deterministic generator (small/medium/large, MOCK-labelled lab windows, opt-in merged subset, contract-gated via `normalize_request`); commit `20f4976`. Named verify: `pytest solver/test_s11_gen.py solver/ -q` → 78 passed; full suite → **198 passed**.
  - Placement probe (golden seeds): small 20/20, medium 100/100, large 300/300 — **0 conflicts** everywhere; large ≈ 23–30 s per solve (stays behind an env flag in G3). Notable find: the soft home-dept cost parked theory blocks in the only lab room, starving the lab session of its window — fixed **in the generator** (labs now owned by `LABOPS` so no session prefers them); **no solver change**.
  - `docs/next_100_sessions.md` (new): the owner-requested P01–P100 production program — P01–P13 = the ratified S11 sessions (P01 done now), P14–P100 = 87 sessions across 11 workstreams (pilot onboarding → solver scale → disruption v2 → roles/notifications → ERP/integrations → AI v2 → ops → performance → QA → docs → launch), with exit gates, standing triggers, and the production-grade definition.
  - Decisions D1–D5 marked **RATIFIED** in `docs/s11_upgrade_spec.md` §0 and the AGENTS.md decision log.
  - Next: **G2** (`solver/gen.py::disruption()` kinds + medium-instance solve smoke), then G3; R-chain after.
- 2026-09-30 (A0 unblock, owner-approved S11 kickoff) — **pre-flight blockers resolved + upgrade work order written.** Every touch outside A0's files is logged here per CTO_RULES:
  - `git init -b main` + `.gitignore` (new) + baseline commit `a33a841` of the green state — the repo had no VCS despite `.github/workflows/ci.yml`; 138 files tracked, `.git` = 796K. This is the rollback point for every coming session.
  - `python -m pip install "ortools>=9.12,<10"` → **9.15.6755** installed (cp313 arm64 wheel; `from ortools.sat.python import cp_model` verified). Side effect noted: pip moved `protobuf` to 6.33.6 and the unrelated user-level package `fb-idb` now prints a dependency warning — nothing in this project imports protobuf directly.
  - `requirements.txt` (A1 file, A0 edit to unblock): `ortools>=9.10` → `ortools>=9.12,<10` (py3.13 wheel floor). Commit `740b2e9`.
  - `docs/s11_upgrade_spec.md` (new; docs/ is A5's area, A0-written): workstreams A (seeded generator `solver/gen.py`, G1–G3), B (disruption repair `solver/reschedule.py` → `scheduler/reschedule_api.py` → `/reschedule/` UI → R5 e2e), E (engine path E0–E4, trigger-gated); decisions D1–D5 provisional; register→resolution map.
  - `docs/risk_log.md` item 7 added — blocker (a) ortools absent and (b) no VCS CLOSED; design issues (c) placements channel, (d) published immutability, (e) CP-SAT determinism OPEN with policies.
  - Verification: `pytest tests_e2e/ solver/ ai/ -q` → **184 passed**; `manage.py check` clean; `makemigrations --check` no changes.
  - Next: owner confirms/amends D1–D5, then **G1** (`solver/gen.py`) starts; R-chain after G1; E-chain only on the ISSUE-9 trigger.
- 2026-09-29 (S11 session) — the two real code gaps from the 50 closed:
  - `scheduler/models_assignments.py` (new) + migrations 0003/0004 — `Assignment` rows per placed block under a `TimetableVersion`, unique per (version, session, day, start, room); `Session` gains nullable `required_room_type` + `windows_group` (the solver's S3/S4 proposal fields the seed carried but the DB dropped — the lab session was landing in a theory room inside the wrong window).
  - Publish now solves once and stores the snapshot (`scheduler/assignments_api.py`, one implementation shared by the publish view and `seed_mock`); every export reads the saved rows, so an archived version exports what was published. CSV keeps a live-solve fallback labelled draft when nothing is published.
  - `export/formats.py` (new, A5-owned): ICS (RFC 5545, weekly-recurring, floating local time) and print-ready HTML PDF (browser prints to PDF; a binary writer would need an A0 library sign-off). Both accept either row shape (build()'s or the solver's).
  - `docs/issue9_cp_sat_recommendation.md` (new): options, effort, risk, a written trigger to revisit, and a one-line ruling for the owner.
  - `docs/ui_checklist.md` verified against the tree and ticked with evidence (was 8 unticked boxes with the go/no-go claiming it ticked).
  - Verification: `pytest tests_e2e/ solver/ ai/ -q` → 170 passed; `manage.py check` clean; `makemigrations --check` clean.
- 2026-09-29 — Hardcoded AGENTS.md + CTO_RULES.md memory. Next: scaffold A1 S1 on go.
- 2026-09-29 (A0 unblock) — reachability repair, after an audit found 50/50 sessions had artifacts but 10 of them were unreachable. A0 wrote outside its own files, which CTO_RULES allows only to unblock; every touch is listed here.
  - `config/settings.py` (A1) — added contrib apps (admin/auth/sessions/messages/staticfiles), MIDDLEWARE and template context processors. Before this, `scheduler/admin.py` died with `LookupError: No installed app with label 'admin'` and `{% if messages %}` could never render.
  - `scheduler/models.py` (A1) — imports the sibling model modules; Django only auto-imports `<app>.models`, so `RoomWindow`, `TimetableVersion`, `AppUser` and `AuditLog` had no tables and no migrations. 8 models are now registered.
  - `scheduler/models_section.py` (A1 pattern, new) + `scheduler/management/commands/seed_mock.py` (A1 pattern, new) — the Section registry and the missing writer for A1's MOCK fixtures. `python manage.py seed_mock` is idempotent.
  - `config/urls.py` (A1) — was `urlpatterns = []` while ten templates sat unserved. Includes `scheduler.views_ui_urls` and the admin.
  - `scheduler/views_ui.py` + `scheduler/views_ui_urls.py` (A3 pattern, new) — the missing view/URL layer for every template A3 delivered.
  - `templates/**` (A3) — nav links for Teachers/Windows/Requests/Publish/Export, KPI values wired to real counts, `hx-get` on the room/teacher grids, `items` passed to the publish table per state, `#queue-grid` renamed to the `#requests-grid` its buttons target, CSRF header on `<body>`, and new `rooms_table`/`teachers_table`/`export_output`/`messages_oob` partials plus the grid wrappers the HTMX `outerHTML` targets need. Two multi-line `{# #}` comments in Django templates broke page rendering (single-line only) — replaced with `{% comment %}`.
  - `tests_e2e/test_ui_routes.py` (A5 pattern, new) — 20 route/form/action smoke tests, run twice to prove re-runnability.
  - Verification: `pytest tests_e2e/ solver/ ai/ -q` → 166 passed; `python manage.py check` → no issues; `makemigrations --check` → no changes; 8 scheduler tables exist; every page returns 200 with rows (302 to login on /admin/).
  - Still open, and deliberately not faked: no model persists solver `assignments[]`, so Export reports 0 rows — that is the A2→A1→A3 wiring, not a UI bug.
- 2026-09-30 (A0 unblock, owner-requested) — **FaceScope v2 alignment** (`docs/facescope_alignment.md` has the full comparison). Owner asked for FaceScope-parity design/UI/security/effectiveness while keeping the solver moat; A0 wrote across lanes, every touch logged here:
  - `static/css/base.css` (A3) — replaced with a FaceScope-style token system (light/dark CSS variables, indigo primary, `.card`/`.stat-*`/badge/status language) that also defines **every Tailwind-named utility the templates use** — templates had been emitting `bg-white`/`flex`/`max-w-7xl` with no Tailwind loaded, so the UI was largely unstyled.
  - `templates/base.html` (A3) — rebuilt as FaceScope's `Layout.tsx` shell: fixed sidebar (nav + MOCK badge + user/role card + dark-mode toggle + POST logout), mobile topbar/hamburger/bottom nav. All `ui:` links, blocks and `messages_oob` preserved.
  - `templates/login.html` + `templates/requests.html` (A3) — FaceScope LoginPage-style auth card; the queue filter buttons now actually filter (they were inert).
  - `config/settings.py` (A1) — env-driven `DJANGO_SECRET_KEY`/`DJANGO_DEBUG`/`DJANGO_ALLOWED_HOSTS` (refuses insecure key when DEBUG=0), cookie/header hardening + TLS flags, NIST-style `AUTH_PASSWORD_VALIDATORS` (FaceScope `password_policy.py` port: min 10, no 4-runs, no sequences), `CACHES`, new middleware + `current_role` context processor.
  - `scheduler/security.py` (new, A0) — `role_of()` (superuser/staff→admin, groups admin/hod, else teacher = the locked Admin/HR-vs-teacher rule), request-scoped audit context (actor+IP), `SecurityMiddleware` login/role gate behind `SCHED_REQUIRE_LOGIN` (default `not DEBUG` — **dev and the 170-test suite unchanged**), login throttle 10/min/IP fail-open (FaceScope `auth` tier), password validators.
  - `scheduler/health.py` (new) + `config/urls.py` — `/healthz` + `/readyz` (FaceScope health/ready pattern) and `/accounts/login|logout` (Django 5 POST logout).
  - `scheduler/views_ui.py` (A3) — `audit()` records real actor+IP from the request context (was hardcoded `"admin-ui"`); delete/publish/archive/request-decide now reject GET (`405`) — a GET must never mutate.
  - `scheduler/models_audit.py` + migration `0006_auditlog_ip_address` (A1) — `ip_address` column; frozen contracts untouched, `AppUser` untouched (roles come from Django groups — no reserved-field rework).
  - `.env.example`, `.github/workflows/ci.yml` (FaceScope CI parity: check + makemigrations --check + full pytest), `tests_e2e/test_security_alignment.py` (14 tests: health, gate, role matrix, audit actor/IP, GET-safety, throttle, password policy, login render).
  - Verification: `pytest tests_e2e/ solver/ ai/ -q` → **183 passed** (ran twice, idempotent); `manage.py check` clean; `makemigrations --check` no changes; `DJANGO_DEBUG=0` without key refuses, with key passes.
  - Backlog stays S11 (see `docs/facescope_alignment.md` §5): template-level hiding of write controls, dept-scoped authz, Redis limiter/JWT when the React grid arrives, audit retention, notifications.


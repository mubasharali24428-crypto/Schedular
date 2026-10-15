# Scheduler — gap analysis & roadmap (read-only audit, 2026-10-13)

> **Status (2026-10-13): R0–R4 done — see §7.** R5 is human-owned.
> The audit itself changed nothing in the repo. Its throwaway probe tests lived outside the repo; each one that guards a fix is now a real test (named in §7).

## 0. Scope, substitutions, limits

**Substitution (your choice "2").** The brief described a stdlib-only project with `PLAN-10x10.md` / `AUDIT.md`. That project does not exist on this machine. I audited `/Users/user/scheduler` (Django 5 + Ninja + OR-Tools + SQLite/Postgres). Definition of done = `AGENTS.md`, `CTO_RULES.md`, `docs/next_100_sessions.md` ("Definition of production-grade"), `docs/go_nogo_v2.md`, `docs/release_checklist_v2.md`, `docs/security_checklist_v2.md`. The stdlib-only constraint does not apply; the project's own non-goals do (see §5).

**State of the tree.** HEAD `20d1bea` is dated 2026-10-02 09:31. Working tree: **95 modified** tracked files (+4,846 / −1,346 lines) **+ 79 untracked** paths, newest edits 2026-10-07. No git remote, no stash.

**How I verified.** Full suite, benchmark, capacity run, ruff, coverage, plus four throwaway probe tests that live in my scratchpad (`probe_authz/`, `probe_bugs/`, `probe_export/`, `blockcrypto.py`) — not in the repo. Dev DB `db.sqlite3` sha256 identical before and after; tracked-file counts identical (95 M / 79 ??). Side effects are gitignored runtime artifacts only (`logs/scheduler.log`, `bench/bench-latest.json`, `bench/bench-history.jsonl`, caches).

**Not verified (be skeptical of anything touching these):**
CI itself (no remote, never ran) · Docker image build · live multi-worker behaviour · full-suite coverage (traced run stopped after ~15 min at ~70%; numbers below are the fast subset) · `pip-audit` currency (needs network; doc claim dated 2026-10-02) · cause of the HEAD-export test errors · real browsers/devices · Postgres path (CI job exists in yml, not run) · Time Machine / other backups of the working tree.

## 1. Verified done (re-run by me, not taken from docs)

| Claim | Evidence |
|---|---|
| Full suite green | `pytest tests_e2e/ solver/ ai/ scheduler/` → **1144 tests: 1142 passed, 2 skipped (env-gated "large" runs), 0 failed**, ≈6 min wall. Docs' "2 known `test_bulk_events` failures" (`release_checklist_v2.md:10`) are stale. |
| Django checks | `manage.py check` clean; `check --deploy` clean under prod-like env; `makemigrations --check` "No changes"; migration graph has one leaf (`0020_…`), no conflicts. |
| Solver quality/perf | `bench/baseline.json` 6 cases: placed/conflicts/score **identical**; wall 5–25 % faster; `scripts/bench_alert.py` exit 0. |
| Capacity doc | `SCHED_MATRIX_LARGE=1` → 300/300 placed in **22.78 s** (doc: ~23 s). |
| Login gate + roles | Prod gate ON: anonymous `/publish/`, `/ai/advanced/api/*` → 302 to login; teacher-role POST to AI tools → 403. (I suspected the CSRF-exempt AI endpoints; **refuted** — they sit behind the gate.) |
| API token design | `scheduler/api.py:85-135`: legacy token via `hmac.compare_digest`; `ApiToken` stored as sha256, revoked/expired filtered in SQL; `models_token.py` 95.7 %, `api.py` 95.3 % covered. |
| SSRF guard | `ai/netguard.validate_url` called at the outbound path (`ai/providers.py:93`), redirects refused (`providers.py:71-88`); 88 % covered. Limitation (DNS-rebinding TOCTOU) is honestly documented in the module. |
| Backup / rollback / DR | Drill tests in the suite pass (`test_backup_script`, `test_backup_drill`, `test_rollback_drill`, `test_dr_runbook`). SQLite only — see F-10. |
| Exports | All five `/export/*` routes return 200 on seeded data (but see F-08 for wrong content). |
| Secrets hygiene | `.env`, `db.sqlite3`, `*.log` gitignored; `check --deploy` clean. |

### Your starting hypotheses, mapped onto this repo

| Hypothesis | Status here |
|---|---|
| backup/restore CLI | **Done** (`scripts/backup.sh`, `rollback.sh`, drills green) — SQLite-only, 0644 perms |
| token rotation | **Half**: model + auth done; **no way to issue/list/revoke** without a shell (F-12) |
| crash-rehydrate | N/A (no job queue; publish is synchronous). Analog = AI async jobs: in-memory, lost on restart/other worker (F-07) |
| `scheduler/protocols.py` | N/A for a Django app |
| import-lint test | **solver: yes** (`solver/test_s1_contract.py:84`). `ai/` and `export/`: none, and `ai/` has 21 Django/scheduler imports (F-17) |
| append-only audit log + `verify-audit` | **Missing** — plain `AuditLog`, no immutability, no chain, no verify command (F-16) |
| `SECURITY.md` | **Missing** |
| SIGTERM/SIGINT drain | Delegated to gunicorn `--graceful-timeout 30` (Dockerfile CMD / README); margin vs a 22.8 s publish is thin and undrilled (R2.4) |
| `docs/api.md` | `docs/api_guide.md` exists; says nothing about `/api/v1/students/*` or AI endpoints |
| ADRs | None; decisions live in `AGENTS.md` "Decisions" and `docs/*_trigger.md` |

## 2. Gaps, ranked

### P0 — blockers

| ID | Finding | Evidence |
|---|---|---|
| **F-01** | **Anonymous read of student PII.** `/api/` is exempt from the login gate and `student_timetable_api` / `student_courses_api` do no auth when `student_id` is in the URL. IDs are sequential integers. Any logged-in teacher can also read any student (UI views are `@login_required` only, by code reading). **Zero tests** reference Student. | `security.py:338` (`/api/` exempt) · `config/urls.py:35` · `views_student_api.py:21,31,165,169`. Probe, **prod gate ON**, no login: `GET /api/v1/students/<id>/` → **200** `{erp_id, roll_number, name, email, department, semester, year, program, section_ids}`; `/courses/` → 200; logged-in plain user → 200; list endpoint → 403 (that one is guarded). Coverage `views_student*.py` 18–20 %. |
| **F-02** | **Work is not under version control protection and HEAD is not deployable.** 174 paths (95 modified + 79 untracked) exist only in the working tree; no remote; last commit 11 days ago. HEAD lacks `Dockerfile`, `config/wsgi.py`, `requirements-lock.txt`, `scripts/backup.sh`, `scripts/bench_alert.py`, `pyproject.toml`, `conftest.py`, `export/__init__.py`, migrations 0013–0020, `scheduler/crypto.py`, `ai/providers.py`… | `git cat-file -e HEAD:<path>` → missing for all of those. `git archive HEAD` export: `import config.wsgi` → `ModuleNotFoundError`; README's `gunicorn config.wsgi` cannot start from a clone; tests error with "no such table" (cause not diagnosed — pytest config is also absent). Rotated logs `logs/scheduler.log.1-.5` (26 MB) are **not** gitignored — a blind `git add .` would commit them. |
| **F-03** | **Undeclared runtime dependency.** `scheduler/crypto.py` needs `cryptography` or `nacl`; neither is in `requirements.txt` or `requirements-lock.txt` (the Docker image installs the lock only). Result: BYOK key storage fails closed in the shipped image; CI installs `requirements.txt` so it cannot pass either. | `crypto.py:19` ("neither is a declared dependency"). Simulation (libs blocked, scratch plugin): credential tests **49 failed / 105 passed of 154**; with libs present **154 passed**. `ci.yml` installs `requirements.txt` + `pytest-cov` only. Needs your sign (AGENTS rule 6: new libs need A0). |

### P1 — real improvements

| ID | Finding | Evidence |
|---|---|---|
| **F-04** | **Fail-open defaults.** `DJANGO_DEBUG` defaults **True**; login gate defaults to `not DEBUG`; insecure scaffold secret key accepted. A deploy that forgets one env var serves everything unauthenticated. `.env.example` ships `DJANGO_DEBUG=1`; Dockerfile runtime stage never sets it; `deploy.sh` smoke only probes `/healthz/` + `/readyz/`, so it can't notice. | `settings.py:80,383`. Boot with empty env → `DEBUG=True, SCHED_REQUIRE_LOGIN=False, SECRET_KEY insecure`. `deploy.sh:73-74`. |
| **F-05** | **AI approval pipeline is a stub with false controls.** `apply_ai_proposal` raises `NameError` (`ProposalStatus` not imported) and has **no callers**; approving a proposal runs `_execute_proposal_tool`, which only echoes the stored AI result (`"status": "completed"`; code comment: "For now, return a mock result") — **nothing is applied** — yet the proposal is marked COMPLETED, and any exception marks it REJECTED; reviewer defaults to **user id 1**; `_require_api_key` always returns True and `_csrf_or_api_key` is a no-op (both branches identical); `security_checklist_v2.md:26` row 14 cites "API key tests" that **do not exist**. | `reschedule_api.py:172,182` · `proposal_manager.py:105,144,153-168` · `assistant_api.py:28-62` (`47: return True # Default allow`). Runtime probe: `apply_ai_proposal(...)` → `NameError: name 'ProposalStatus' is not defined`. No test mentions `X-API-Key`. (Good: all 7 advanced tools are `writes_timetable: False`, so "LLM never writes the timetable" currently holds trivially.) |
| **F-06** | **Second latent `NameError`.** `OfficialLabWindow.to_contract()` uses `timezone` without importing it → raises whenever `valid_from`/`valid_until` is set. The model is used by nothing else (parallel to `RoomWindow`). | `models.py:226-227`. Probe: `NameError: name 'timezone' is not defined`. Found by `ruff F821` (4 hits = these 2 sites). |
| **F-07** | **Per-process state under 3 gunicorn workers.** Async tool jobs live in a module dict + daemon threads; tool-result cache is a per-process dict (TTL 300 s) that nothing invalidates on publish (`clear_cache` has no callers). A status poll can hit a worker that never saw the job; stale advice for up to 5 min; jobs die on `--max-requests` recycling/SIGTERM. No shipped UI uses async mode. | `advanced_scheduling.py:20-21,48,1358` · `assistant_api.py:133-140` · `Dockerfile CMD` (`WEB_CONCURRENCY=3`). By code reading — not demonstrated live. |
| **F-08** | **Enhanced exports emit wrong data.** On seeded data `/export/csv/enhanced/`: `course` and `teacher` blank on every row; `room_type` "theory" for the lab session in lab room `L201`; `duration_min` 60 for 90- and 120-min sessions. Module has **0 %** coverage and no test. | Probe output: `S2,,,Mon,14:30,16:30,L201,theory,60,` (session `CS102-lab`, teacher `t-cse-2`). `views_ui.py:876,929` call it. |
| **F-09** | **`deploy.sh` has no restart step.** It backs up, `git pull`, migrates, then smoke-probes `127.0.0.1:8001` — i.e. whatever process is already running (old code). Only `rollback.sh` says "restart". It also auto-runs `seed_mock` into an empty DB (MOCK data in a fresh prod DB). | `deploy.sh:31-34,51-53,73`; `runbook.md:23` vs `:48`. By script reading. |
| **F-10** | **Backups are SQLite-blind and unprotected.** With `DATABASE_URL` set (a path CI now tests) and no `db.sqlite3`, `backup.sh` prints "SKIPPED … fresh checkout" and exits **0**. `docs/postgres_trigger.md:3` says **FIRED** while `AGENTS.md` (P65 note: "Trigger UNFIRED") and `backups.md:108-112` ("post-trigger only … do NOT install postgres before the trigger") say otherwise. No `chmod`/`umask`: backups inherit 0644 (live DB is 0644). Off-box copy still unset (documented, human-owned). `.dockerignore` lacks `logs/`; `Dockerfile:31 COPY . ./` → logs ship in the image (file inspection; image not built). | `backup.sh:52-55` · `postgres_trigger.md:3` · `.dockerignore` · `ls -l db.sqlite3`. |
| **F-11** | **Gates that can't gate / thin tests on the new surface.** Fast-subset coverage **74.1 %** (lines+branches) vs the repo's own 80 % gate; by package: ai 73.4, export 43.5, scheduler 78.2, solver 84.7. CI bench step ends in an echo fallback so a regression never fails the build; CI installs `requirements.txt`, not the lock (CI ≠ image); lock ships pytest/pytest-asyncio/pytest-timeout into the runtime image (the last two unused). `slow` marker registered, used 0×. | Lowest: `export/enhanced.py` 0 %, `views_student.py` 17.7, `views_ai.py` 17.7, `views_student_api.py` 20.2, `views_advanced_ai*.py` 37–40, `assistant_api.py` 47.1, `proposal_manager.py` 51.9, `tool_executor.py` 52.3, `advanced_scheduling.py` 52.4. `ci.yml:109`. |
| **F-12** | **No operator surface for API tokens.** `ApiToken.generate/revoke` have no non-test callers, no admin registration, no management command. Rotation needs a Django shell; the legacy `SCHED_API_TOKEN` has full scopes and rotates only via env + restart. | `grep` for callers → none; `admin.py` registers 7 models, not `ApiToken`. |
| **F-13** | **Docs drift / second program untracked.** `risk_log.md` stops at 2026-09-30; nothing documents the student API, advanced-AI endpoints, proposals; `AGENTS.md` still says "824 passed"; the P-program (P01–P100) closed 2026-10-02 (`next_100_sessions.md:222`); everything since (crypto, netguard, providers, assistant, students, Postgres, Docker) has no plan in that program and is logged only as inline "fix #NN" edits inside old handoff notes (`AGENTS.md:224,228,243,247,251`) and one TODO line (`:91`) — not in the 5-line / named-verify / <100-line-diff format the project mandates. | `git diff --stat`: 95 files, +4846/−1346; 79 untracked paths. |
| **F-22** | **The student timetable has never worked.** Its API and UI both raise `FieldError` for any student whose semester/department has a published version: they call `select_related('session', 'room')` on `Assignment`, which only has `version` and plain string codes (`session_id`/`room_id` hold `Session.code`/`Room.code`), and they filter those code columns with `Session` primary keys. Found while measuring R0.2 coverage; not fixed in R0 (outside its scope) — scheduled in R3.1. | Probe as admin with a published version: `GET /api/v1/students/<id>/` and `/students/<id>/` → `FieldError: Invalid field name(s) given in select_related: 'room', 'session'. Choices are: version`. `models_assignments.py` (`Assignment`), `views_student.py`, `views_student_api.py`. |

### P2 — nice to have

| ID | Finding | Evidence |
|---|---|---|
| F-14 | Exception text echoed to clients at **19** sites; ≥39 broad `except Exception` in 8 files (top: `assistant_api.py` 8). | grep counts |
| F-15 | 498 ruff findings (322 auto-fixable) with ruff 0.16.10 defaults — repo has **no** ruff config. 17 bandit-style hits, mostly false positives (`md5` for a cache key `advanced_scheduling.py:27`). | `ruff check --statistics` |
| F-16 | `AuditLog`: no append-only guard, no hash chain, no `verify_audit`, no `request_id` column (known gap, `error_reporting.md`). | `models_audit.py` |
| F-17 | Layering: `ai/` is documented Django-free (`netguard.py`) but 4 modules import `django`/`scheduler` (21 imports); no lint test for `ai/` or `export/`; `Proposal` model lives in `ai/proposal_manager.py`. | grep |
| F-18 | Migration numbering: `0015_apitoken` depends on `0016_encrypt_llm_apikey`; two `0016_*` files (graph is valid; confusing to humans). | `migrations/` |
| F-19 | Repo hygiene: tests write into the real `logs/` (26 MB); stray root files `E1` (empty), `verify_*.py` ×4 (untracked, unreferenced); `Prompt1.md` 186 KB tracked; `ALLOWED_HOSTS` default includes `testserver`; `==` (not constant-time) token compare in dead branches `assistant_api.py:38,58`. | `ls`, `git ls-files` |
| F-20 | Missing `SECURITY.md`, `docs/adr/`, `CHANGELOG.md`, `CONTRIBUTING.md`. Large modules: `views_ui.py` 1497, `advanced_scheduling.py` 1417, `services.py` 1021 LOC. `scheduler/flags.py` (tested feature flags) has **no non-test callers**. | `wc -l`, grep |
| F-21 | `seed_mock` leaves a MECH session inside the CSE-labelled published export (unscoped solve in the seed path; unverified for real publishes). | plain CSV probe output |

### Human-owned (code can't close these; do not fabricate)

Official lab timings · a real department-week import + shadow compare · ERP contact · sign `go_nogo_v2.md` (P95) → P96 launch → P97–P100 · set `BACKUP_REMOTE`, install the cron line, set `BACKUP_REQUIRE_REMOTE=1`, run the DR §3 drill · browser / contrast / real-device checks. All ten boxes of the "production-grade" checklist (`next_100_sessions.md:199-208`) are still unticked for exactly these reasons.

## 3. Roadmap

Effort: **S** < 2 h · **M** half–1 day · **L** 2+ days. "Done" = the acceptance test or timed run passes. Each item is sized to the project's <100-line-diff rule where possible; anything bigger is flagged for an A0 stamp (yours). Lanes follow `AGENTS.md`.

```
R0.1 ─┬─ R0.2 ─┐
      ├─ R0.3 ─┼─► R1 ─► R3 ─► R4
      ├─ R0.4 ─┤       │
      └─ R0.5 ─┘       └─► R2 (R2.3 needs R0.1 remote + R0.3)      R5 = human gates
```

### Phase R0 — Secure the baseline (≈1–2 days)

| id | lane | item | effort | acceptance (named verify) |
|---|---|---|---|---|
| R0.1 | A0 | Add `logs/`, `*.log*`, `E1` to `.gitignore`; commit the working tree as reviewable logical commits (infra / security / features / docs); add a remote or verified `git bundle`. **Needs your go** (commit/push are outward actions). | S | `git status --short \| wc -l` → 0; `git bundle verify` OK or remote has `main`; a fresh `git archive HEAD` export passes `manage.py check`, `import config.wsgi`, and the fast suite (≥1041 passed, ≈2 min). F-02 |
| R0.2 | A1+A3 | Close student PII: auth + object-level authz on `/api/v1/students/*` and the UI views (admin all; HOD own dept; teacher none or own linked record); drop `@csrf_exempt` from GET-only views; replace the fake "share link" with a signed token (`ics_tokens` pattern) or remove it. *Stopgap in S: gate both behind the existing, unused `scheduler/flags.py` default-off.* | S–M | New tests: anonymous → 401/302 and plain user → 403 on `/api/v1/students/<id>/` + `/courses/` (today 200/200); HOD cross-dept → 403; `views_student*.py` ≥ 80 % covered. F-01 |
| R0.3 | A0 sign + A1/A5 | **Your sign needed:** declare `cryptography` (or PyNaCl, already installed) in `requirements.txt` + lock; CI installs the **lock**; split dev/test deps out of the runtime lock. | S | In a venv built from `requirements-lock.txt` only: the three credential test files → **154 passed** (sim today: 105/154). CI "image-parity" job green. F-03, F-11 |
| R0.4 | A1+A5 | Fail closed: `DJANGO_DEBUG` default False (dev opts in via `.env` / quickstart / pytest ini) **or** refuse to boot when DEBUG is on with a non-local `ALLOWED_HOSTS`; `deploy.sh` smoke asserts `/publish/` → 302 and aborts otherwise. | S | Unit test: empty env → `DEBUG False`, gate on (today True/False); `tests_e2e/test_deploy_scripts.py` stub-server case: gate off → script exits 1; `check --deploy` clean. F-04 |
| R0.5 | A1+A4 | Fix the two `NameError`s (import `timezone`; delete or fix `apply_ai_proposal`); decide delete-vs-keep for `OfficialLabWindow`; wire `ruff --select F821,F811,E9` into CI. | S | My two scratch probes become repo tests and pass; `ruff check --select F821,F811,E9 scheduler solver ai export config` exit 0 in CI. F-05, F-06 |

### Phase R1 — Make the AI / API surface honest (≈3 days)

| id | lane | item | effort | acceptance |
|---|---|---|---|---|
| R1.1 | A4+A1 | Replace the no-op key/CSRF shims with real auth (use scoped, hashed `ApiToken`s for programmatic clients); `csrf_exempt` only on bearer-authenticated views; correct checklist row 14. | S–M | Tests: no session + no CSRF → 403; valid scoped token → 200; wrong/revoked token → 401; compare is constant-time; row 14 cites real test ids (a doc-pin test resolves them). F-05 |
| R1.2 | A4+A1 | Real proposal execution through `reschedule_api.apply` → **NEW draft** only (D2); reviewer = `request.user` (no default id 1); approve restricted to `WRITE_ROLES`; expiry enforced; failure ⇒ `failed`, not `rejected`; every transition audited with real actor. | M | e2e (pattern of `test_reschedule_flow`): propose → approve → new draft exists, published rows byte-identical; teacher approve → 403; expired → blocked; `reschedule_api.py` and `proposal_manager.py` ≥ 80 %. F-05 |
| R1.3 | A4 | Delete async-job mode and the in-process result cache (ponytail: no shipped UI uses it) **or** persist both in DB/`FileBasedCache` and invalidate on publish. | S (delete) / M (persist) | Test: simulate a second worker by reloading module globals → status still found (persist) or endpoint gone + 404 test (delete); publish → next tool call is a cache miss. F-07 |
| R1.4 | A1 | `manage.py api_token issue\|list\|revoke` (+ read-only admin); document legacy `SCHED_API_TOKEN` deprecation and rotation steps. | S–M | CLI tests: plaintext printed once, DB holds only sha256; revoked token → 401 on the next request; `docs/secrets.md` pin updated. F-12 |
| R1.5 | A1/A3/A4 | Stop echoing exception text (19 sites); narrow broad excepts in the new modules; one JSON error envelope carrying `request_id`. | S–M | Parametrised test forces an exception at each site: body has `request_id`, no exception text; grep gate `str(e)` in `JsonResponse` = 0 outside allow-list. F-14 |

### Phase R2 — Deploy & ops integrity (≈2 days)

| id | lane | item | effort | acceptance |
|---|---|---|---|---|
| R2.1 | A5 | `deploy.sh`: required `APP_RESTART_CMD`, then verify `/healthz/` reports the deployed git SHA and the gate is on; stop auto-seeding MOCK into an empty prod DB unless `--seed-mock`. | S | `test_deploy_scripts.py`: ordered steps include restart; smoke fails on SHA mismatch / gate off; timed < 5 s. F-09 |
| R2.2 | A5 | `backup.sh`: exit 3 when `DATABASE_URL` is set (until a `pg_dump` path exists); `umask 077` + 0600 files / 0700 dir; `.dockerignore` += `logs/`, `*.log*`; tests log to a tmp dir. Reconcile `postgres_trigger.md` with `AGENTS.md`. | S | Tests: mode 0600/0700; `DATABASE_URL` set → exit 3; `.dockerignore` pin test; after the full suite `logs/scheduler.log` size unchanged. F-10 |
| R2.3 | A5 | CI parity & real gates: install the lock; remove the echo fallback on the bench step; add a ruff job; fast vs nightly-full split. | S–M | Test parses `ci.yml`: lock installed, no fallback on gate steps; deliberately slowed bench ⇒ `bench_alert.py` exit 2 ⇒ step red; first green run URL recorded (needs R0.1 remote). F-11 |
| R2.4 | A5 | SIGTERM drill: kill gunicorn during a 300-session publish. Margin today is 30 s − 22.8 s ≈ 7 s. | M | Timed drill: in-flight publish returns 200 and the process exits 0 within `--graceful-timeout`; raise it (≥60 s) if not. |

### Phase R3 — Test debt on the new surface (≈3 days)

| id | lane | item | effort | acceptance |
|---|---|---|---|---|
| R3.1 | A5+A4 | Tests for students, `views_ai`, `assistant_api`, `tool_executor`, `export/enhanced`; **fix F-08** by joining Session/Room data and **fix F-22** (resolve `Assignment` codes to `Session`/`Room` rows once, share the assembly between the student API and UI). | L | Per-file ≥ 80 % for the listed modules (incl. `views_student*.py`, the criterion moved here from R0.2); a student with a published version gets their enrolled courses from both the API and the UI (today `FieldError`); enhanced CSV test asserts `course`, `teacher`, `room_type`, `duration_min` equal source values for the seed; fast-subset total ≥ 80 % (R0 baseline 74.1 %). F-08, F-11, F-22 |
| R3.2 | A5 | AST import-boundary lint for `ai/`, `export/`, `solver/` with an explicit allow-list (decide whether `ai → scheduler.models` is allowed and where). | S | Test fails when a forbidden import is added (mutation check with a temp file); passes on the tree. F-17 |
| R3.3 | A5 | Mark the ~100 slow solver-matrix/cpsat tests `slow`; default run excludes them; nightly runs all. | S | `pytest -m "not slow"` < 90 s (fast subset ≈ 62 s untraced today); `pytest -m slow` count = 100. F-11 |

### Phase R4 — Hardening & documentation (≈3–4 days)

| id | lane | item | effort | acceptance |
|---|---|---|---|---|
| R4.1 | A1 | Tamper-evident audit: append-only guard (ORM + admin), hash chain, `verify_audit`, `request_id` column. | M–L | Edit a row via SQL → `verify_audit` exits 2 naming the row; ORM `.update()/.delete()` blocked except the retention command; audit row joins to its access-log line by `request_id`. F-16 |
| R4.2 | A1 | `rotate_credential_key --old --new` (the v1 envelope was designed for it). | M | Test: 3 rows rotated, old key → `AuthenticationFailed`, new key decrypts, idempotent re-run. |
| R4.3 | A5+A0 | Docs: `SECURITY.md`, `docs/adr/` (move D1–D5, SQLite lock, heuristic default, BYOK crypto, Postgres trigger), `CHANGELOG.md`, extend `api_guide.md` (students + AI), refresh `risk_log`, fix checklist/release-checklist/AGENTS counts. | S–M | Doc-pin tests (project pattern): every referenced test id/path resolves (`pytest --collect-only`); pointers resolve; stale "824 passed" / "2 known failures" gone. F-13, F-20 |
| R4.4 | A5 | Hygiene: delete or relocate `E1`, `verify_*.py`; add `[tool.ruff]` and clear the 498 findings (322 autofix) in touched files; pin the migration graph (single leaf); split `views_ui.py` **only** behind a written trigger. | S–M | `ruff check` exit 0 on touched files; graph-pin test; no stray root files. F-15, F-18, F-19 |

### Phase R5 — Pilot gates (human-owned; blocked until you supply inputs)

Official timings → replace MOCK · real dept-week import (zero REJECTs) + shadow compare · ERP contact · off-box `BACKUP_REMOTE` + cron + `BACKUP_REQUIRE_REMOTE=1` + DR drill · browser/contrast/device pass · sign `go_nogo_v2.md` → P96–P100. Acceptance = the gates already written in `docs/go_nogo_v2.md`.

## 4. Decisions I need from you

1. **R0.1** — OK to commit the working tree (in logical commits) and where should the backup/remote live?
2. **R0.3** — sign a new runtime dependency: `cryptography` (recommended), PyNaCl, or drop BYOK key storage?
3. **R0.4** — flip `DJANGO_DEBUG` to default False (recommended) or keep the default and add a boot guard?
4. **R1.3** — delete the AI async mode (recommended; nothing uses it) or persist it?
5. **Student feature** — keep and secure (R0.2), or switch it off behind a flag until R3.1 lands tests?

## 5. Non-goals respected

From the project's own docs: LLM tools only — **the LLM never writes the timetable** (R1.2 applies only via the reschedule path into a new draft, D2); solver owns truth; ERP reads published only; no RL/GA/ACO in this repo; CP-SAT, Postgres and caching stay trigger-gated (R2.2 fails loudly rather than building a Postgres path); new libs need your sign (R0.3 asks explicitly). Your original brief's non-goals (multi-host clustering, real subprocess execution, LLM in a claim path) do not map onto this project; I proposed none of them.

## 6. Rough sizing

R0 ≈ 1–2 days · R1 ≈ 3 · R2 ≈ 2 · R3 ≈ 3 · R4 ≈ 3–4 → **≈ 12–14 working days** of engineering, excluding R5 (human-gated). If you only have time for one thing: **R0**.

## 7. Execution status (2026-10-13)

R0–R4 are implemented, one commit per phase batch (`git log r0-secure-baseline`). R5 is untouched (human-owned).

| Item | State | Deviation from the plan |
|---|---|---|
| R0.1–R0.5 | done | bundle at `~/scheduler-r0.bundle`; no remote yet |
| R1.1 | done | CSRF enforced, shims deleted; **no token path** added (no programmatic client exists) |
| R1.2 | done, reduced | approve records the decision only; **does not create a draft** (a tool result has no defined mapping to repair events). Needs a product decision if wanted |
| R1.3 | done (deleted) | the async checkbox *was* in a shipped template; removed with it |
| R1.4 | done | CLI only, no admin page |
| R1.5 | done | 19 sites -> `ai.errors.server_error` |
| R2.1–R2.3 | done | healthz now reports `commit`; bench gate uses baseline at a blind 100% tolerance; **CI had never run** (first green run 2026-10-15, see `docs/risk_log.md` item 9) |
| R2.4 | partial | graceful-timeout 30 -> 60; the kill-during-publish drill is **not run** |
| R3.1 | done | also fixed F-23 class bugs (tool executor, chat, usage log, advanced page) |
| R3.2–R3.3 | done | slow marker on 5 modules (~300 s of 365 s) |
| R4.1–R4.4 | done | audit chain detects, cannot prevent; SQLite now uses IMMEDIATE transactions |

Follow-up (2026-10-14): F-23 closed by deleting `ai/assistant_api.py` and `templates/ai_assistant.html`
(`/ai/ai/` stays, POST-only); legacy `SCHED_API_TOKEN` is now read-scope only; dev `db.sqlite3` migrated to 0021; R2.4 SIGTERM drill run and passed (`docs/runbook.md`).

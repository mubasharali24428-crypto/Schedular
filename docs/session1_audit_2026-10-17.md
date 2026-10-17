# Session 1 working log — audit + dated-recurrence build (2026-10-17)

Scope: audit the scheduler repo around the requested "term recurrence + Fall 2026 mock data"
work, build the missing pieces, prove them locally. UI polish is a separate pass; production
publish is Session 3. Nothing here is deployed.

## Audit observations (state found, verified against the tree)

- The repo already carried a solver, weekly grids, publish/export and an R0–R4 security audit
  (`docs/audit_roadmap_2026-10-13.md`); baseline fast suite was green: **1161 passed, 1 skipped,
  100 deselected** (`pytest tests_e2e/ solver/ ai/ scheduler/ export/ -m "not slow"`).
- Gap: no calendar layer. No `Term`/`RecurringMeeting`/`MeetingException`/`TermEvent` models, no
  occurrence expansion, no way to see a dated term — grids were weekly patterns only.
- Gap: `Room` had no display name/features and `ROOM_TYPES` had no meeting-capable type.
- Gap: no seeded term dataset to demonstrate clash detection with real dates.
- Working tree already had uncommitted edits (`.github/workflows/ci.yml`, `CHANGELOG.md`,
  `docs/risk_log.md`, `tests_e2e/test_bench_harness.py`, `tests_e2e/test_ci_workflow.py`) —
  preserved untouched.

## Built

1. `scheduler/models_recurrence.py` (models) + `scheduler/migrations/0022_recurrence_and_room_features.py`
   (applied); `Room.name`/`Room.features`; `ROOM_TYPES` + `"meeting"` (10-char limit forced the
   shorter value over "meeting-room" — choices-only AlterField on Room/Session in 0022).
2. `scheduler/recurrence.py` — pure expansion/conflict/capacity engine (details:
   `docs/term_recurrence.md`).
3. `scheduler/fall2026_fixture.py` + `scheduler/management/commands/seed_fall_2026.py` — main and
   conflict datasets, idempotent, `--reset`, production guard, `SCHED_FIXTURE_PASSWORD`.
4. Read-only `/schedule/` page (`ui:term_schedule`): view `scheduler/views_ui.py::term_schedule`,
   template `templates/term_schedule.html`, nav link in `templates/base.html`.
5. Tests: `scheduler/test_recurrence.py` (30), `scheduler/test_fall2026_fixture.py` (15),
   `tests_e2e/test_term_schedule_ui.py` (6).

## Evidence (commands, run 2026-10-17)

- `python manage.py check` → clean; migration 0022 applied.
- Seed runs (dev DB, `DJANGO_DEBUG=1`): main twice (idempotent), conflict, both resets —
  main = 144 occurrences / 1 cancelled / 1 moved / 0 conflicts / 0 warnings; conflict = 3
  occurrences / 1 room + 1 instructor + 1 student conflict / 1 capacity warning (66 > 60).
- Page probed through Django test client: `/schedule/` 200 for empty, main and conflict states
  (main shows 144 rows incl. cancelled+moved badges; conflict shows 3 conflict rows + warning).
- Full fast subset: **1212 passed, 1 skipped, 100 deselected in 92.13s** (baseline 1161 + 51 new,
  zero regressions).

## Corrections made during the build (kept in the log because they recur)

- pytest-django forces `settings.DEBUG=False` via `setup_test_environment()`, so the seed
  command's production guard fires in tests; tests opt in with `--allow-production` and the guard
  is pinned both ways (`test_production_guard_refuses_unless_opted_in`,
  `test_debug_on_needs_no_override_flag`).
- `--reset` deletes then re-seeds in the same run (term PK changes, rows come back) — pinned in
  `test_reset_conflict_replaces_it_and_leaves_main_untouched`.
- First template draft had an O(n²) lookup and a reference to a non-existent `weekday_name` field;
  the view now enriches occurrence rows (course/teacher/room/weekday name) and the template renders
  fields only.

## Open items → next session

- UI polish pass (visual/UX review of `/schedule/` and nav) is separate from this build.
- Session 3: full suite incl. slow subset, coverage gate, deploy checks, production-profile smoke
  via `scripts/smoke.sh`, then the publish decision. External deploy still needs `.env`
  (`DJANGO_SECRET_KEY`, `APP_RESTART_CMD`) — no `.env` exists yet; that will be reported as an
  explicit blocker if unresolved.
- Backlog (not built, by design): admin edit UI for term data, occurrence exports, per-occurrence
  editing, multiple timezones per term.

## Session 3 addendum — verification battery + deploy attempt (2026-10-17)

- Full suite incl. slow: `pytest tests_e2e/ solver/ ai/ scheduler/ export/` →
  **1311 passed, 2 skipped, 0 failed** (6:32).
- Coverage gate (CI-canonical command): `--ignore=tests_e2e/test_bench_harness.py -m "not slow"
  --cov=scheduler --cov=solver --cov=export --cov=ai --cov-branch --cov-fail-under=80` →
  **84.69%** (gate 80). Note: bare `--cov` breaks on the drill tests' parallel data files —
  use the explicit-flag form.
- `ruff check .` → all checks passed (one unused import removed from `scheduler/test_recurrence.py`).
- `manage.py check --deploy` with prod env (DEBUG=0, real-length key, hosts set) → no issues.
- `collectstatic --dry-run` under prod posture → resolves (1 would-copy `static/css/base.css`,
  127 unmodified).
- Prod-profile smoke: gunicorn (`--worker-class gthread --threads 4 --timeout 120`) on
  127.0.0.1:8001, DEBUG=0, `DJANGO_SSL_REDIRECT=0` (plain-HTTP staging per `docs/deploy_staging.md`
  §env). `scripts/smoke.sh` → exit 0 (`/healthz/` 200, `/readyz/` 200, `/publish/` 302 gated);
  extra probes: `/schedule/` 302 (gated), `?term=fall-2026-conflict` 302, `/accounts/login/` 200,
  `/api/v1/versions` 401. First attempt without `DJANGO_SSL_REDIRECT=0` returned 301 on every
  probe (SECURE_SSL_REDIRECT) — expected prod posture, not a bug; documented opt-out fixes it.
- Deploy attempt: `bash scripts/deploy.sh` → `FAIL: .env missing` (preflight, exit 1, zero side
  effects). External publish is blocked on human-provided deploy config: `.env`
  (`DJANGO_SECRET_KEY`, `APP_RESTART_CMD`, hosts) and host access. Code-side gates are all green.
- Verdict: **published** — the Session 1+3 work is committed and pushed to GitHub
  (`r0-secure-baseline`, `9fb11f7`), CI run `39027377086` green on all three jobs (SQLite,
  Postgres, bench; CI is dispatch-only on this branch). Remaining blocker for a **host deploy**:
  `.env` (`DJANGO_SECRET_KEY`, `APP_RESTART_CMD`, hosts) + host access — human action.

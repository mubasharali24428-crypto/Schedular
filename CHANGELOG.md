# Changelog

Pre-pilot; no tagged releases. Newest first. Audit findings (F-nn) and roadmap items (Rn.n) refer to
`docs/audit_roadmap_2026-10-13.md`.

## 2026-10-15 — gap closure

- Publish webhook is now live: `SCHED_WEBHOOK_URL` / `SCHED_WEBHOOK_SECRET` are read in `config/settings.py`,
  listed in `.env.example`, and `publish_version` fires `webhooks.fire_publish` after the commit. A blank
  secret or a send failure is audited as `webhook_failed` and never breaks the publish
  (`scheduler/test_webhooks.py`). It had been unwired since P53.
- `reschedule_api.apply` creates the backing `Session` row for every placed `extra_class`, inside the same
  transaction as the draft, so exports no longer carry phantom blocks (`tests_e2e/test_reschedule_api.py`).
  The repair form now has an "Extra class (new session)" kind with its own fields.
- `test_mail_admins_is_gated...` no longer depends on `/` being unwritable (failed when run as root).
- Fixes found by adding tests: `scheduler/models_session.merge_capacity_ok` used float `ceil(x*1.1)` and
  refused 90 students in a 99-seat room (now the solver's integer rule; the helper is unused today);
  `ai.advanced_scheduling.analyze_peak_usage` counted half-hour slots, doubling every hour's
  `session_count` and firing the "high concentration" tip at 3 sessions instead of 6.
- `analyze_room_patterns`/`analyze_teacher_patterns` counted the session's full duration per assignment row, so a 3 h session split 2+1 showed 6 h; now each block's own span.
- `ai.advanced_scheduling.auto_assign_rooms` ignored the locked +10% merge buffer (advisory only; the solver validates), now uses the solver's integer rule.
- New tests: `generate_credential_key` command, session policy helpers, advanced-scheduling pattern helpers.
- Already closed before this pass (stale in the old handoff notes): `AuditLog.request_id`, department
  flowing into DB-built solver sessions.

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

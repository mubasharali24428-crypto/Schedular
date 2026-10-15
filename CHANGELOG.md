# Changelog

Pre-pilot; no tagged releases. Newest first. Audit findings (F-nn) and roadmap items (Rn.n) refer to
`docs/audit_roadmap_2026-10-13.md`.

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

**Known open** — see `docs/risk_log.md` item 9 (first CI run, off-box backup).

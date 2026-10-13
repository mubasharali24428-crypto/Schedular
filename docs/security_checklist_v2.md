# Security checklist v2 (P85) — 2026-10-02

Dependency audit: `pip-audit -r requirements.txt` → **no known vulnerabilities**
(django 5.x, django-ninja 1.x, openpyxl 3.1.x, ortools 9.12–9.x).

## Checklist (each item names its enforcing test)

| # | Control | Enforced by |
|---|---|---|
| 1 | Session login gate behind `SCHED_REQUIRE_LOGIN` (default on when DEBUG=0) | `test_security_alignment.py` gate tests |
| 2 | Role matrix: admin/HOD/teacher/anonymous (P42 predicate, middleware 403) | alignment role tests + `test_ui_routes.py` |
| 3 | Lockout after N failed logins (429 + Retry-After, per-account) | `test_lockout.py` (4) |
| 4 | Audit rows carry real actor + proxy-aware IP | alignment audit tests |
| 5 | GET never mutates (405 on mutating views) | alignment GET-safety tests |
| 6 | Login throttle 10/min/IP, fail-open | alignment throttle tests |
| 7 | Password policy (min 10, no runs/sequences) | alignment password tests |
| 8 | API token fail-closed (blank `SCHED_API_TOKEN` → 401 everything) | `test_api` 401 tests |
| 9 | Webhooks HMAC-signed, fail-safe False, blank secret → ValueError | `test_webhooks.py` |
| 10 | ICS tokens signed, 365d TTL, tamper → 404 | `test_ics_tokens.py` |
| 11 | Probes exempt from session gate; app routes stay gated | `test_staging_smoke.py` anonymous-probe test |
| 12 | HSTS 1yr default (opt-out 0), secure cookies, CSRF from ALLOWED_HOSTS | `test_security_settings.py` (P85) |
| 13 | Secrets never in repo (`.env` gitignored, scaffold key confined) | `test_secrets_doc.py` |

## Batch 3 additions (2026-10-07)

| 14 | AI POST views enforce CSRF + session/role gate (no `csrf_exempt`, no X-API-Key shim) | `ai/test_r1_honest_ai.py::test_advanced_ai_post_enforces_csrf` |
| 15 | Tool usage logged to audit table (ToolUsageLog) | `ToolUsageLog` model + executor logging |
| 16 | ~~Async tool execution~~ removed in R1.3 (per-process state) | `ai/test_r1_honest_ai.py::test_async_and_cache_removed` |

## R0 additions (2026-10-13)

| 17 | Student records are personal data: readable only by an admin, an HOD of the student's department, or the student themself (`AppUser.can_view_student`); anyone else gets 404 (hidden == missing), an anonymous API caller 401 | `scheduler/test_student_authz.py` |

## Open / human-owned

- Contrast ratios + real-device touch targets (P82/P83 human checks at pilot).
- Real-browser DOM pass (P81 human action at pilot).
- Off-box backup copy — **implemented, but not enforced; the risk is OPEN.**
  `scripts/backup.sh` pushes to `BACKUP_REMOTE` and checksum-verifies it, and
  prints a banner plus `off_box_copy : SKIPPED — BACKUP_REMOTE is unset` in the
  manifest when it is not set. That is all it does: nothing blocks a deploy.
  A deploy with `BACKUP_REMOTE` unset still completes with no off-box copy at
  all, exit code `0`, and the only signal is text in the log. Enforcement is
  opt-in via `BACKUP_REQUIRE_REMOTE=1` (then exit `3`), which nothing sets
  today. No remote is configured and no scheduled job runs `backup.sh` outside
  `deploy.sh`, so the lost-box RPO remains **unbounded**
  (`docs/backups.md`, `docs/dr_runbook.md` §1). Human action: set the var,
  install the cron line, set `BACKUP_REQUIRE_REMOTE=1`, run the §3 drill.

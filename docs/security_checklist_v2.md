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

## Open / human-owned

- Contrast ratios + real-device touch targets (P82/P83 human checks at pilot).
- Real-browser DOM pass (P81 human action at pilot).
- Off-box backup copy (human action, P66/P72).

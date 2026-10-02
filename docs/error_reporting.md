# Error reporting (P68 A5 decision — A0 stamp pending)

**DECISION: log-based now** (no code in this session; A1 wires in a later session).

1. Django error mail via `ADMINS` (P63 `DJANGO_ADMINS` env, empty = unset).
2. Structured JSON lines to stdout via P67 `scheduler/logfields.py`
   (`event()` payloads rendered by `as_json()`), tailed by the operator.

Why not a service: no pilot running, no error-tracking account, and a
Sentry-style SDK is a new library (needs an A0 sign). Nothing to report to yet.

**Service trigger (revisit only when):** first pilot term with >1 incident/week
unreadable from logs. Then A0 signs the SDK + account; this doc flips.

## Wiring spec for the owner (A1 implements — NOT wired here)

1. JSON formatter on the `console` handler in `config/settings.py` LOGGING
   that renders records via `logfields.as_json` (stdout stays tail-readable).
2. `log_scope()` hook in `scheduler/security.py` `SecurityMiddleware`
   (set/reset per request so every line carries `request_id`) — file named
   only, NOT edited here.
3. `ADMINS` mail on ERROR (`AdminEmailHandler` / `mail_admins`); empty
   `DJANGO_ADMINS` stays silent by design (no pilot operator yet).

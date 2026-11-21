# Error reporting (P68 A5 decision — wired by fixes #51/#52, 2026-10-03)

**DECISION: log-based** (unchanged). What changed is that it is now actually
wired, not specced:

1. Django error mail via `ADMINS` (P63 `DJANGO_ADMINS` env, empty = unset).
2. Structured JSON lines via `scheduler/logfields.py` (`event()` payloads
   rendered by `as_json()`), on stderr **and** a rotating file, tailed by the
   operator.

Why not a service: no pilot running, no error-tracking account, and a
Sentry-style SDK is a new library (needs an A0 sign). Nothing to report to yet.

**Service trigger (revisit only when):** first pilot term with >1 incident/week
unreadable from logs. Then A0 signs the SDK + account; this doc flips.

## What is wired (fixes #51/#52 — supersedes the old "spec for the owner")

The three items the P68 spec left for A1 are implemented. This section replaces
that spec; the decision above is unchanged.

1. **JSON formatter** — `_build_logging()` in `config/settings.py` builds the
   LOGGING dict programmatically. The `console` handler uses the `json`
   formatter, which renders records through `logfields.as_json`, so stdout
   stays tail-readable and is ingestible at the same time.
2. **Rotating file handler** — `logging.handlers.RotatingFileHandler`
   (`scheduler.log`, 5 MiB x 5 by default), added conditionally: if the log
   directory is unwritable the handler is dropped and the app still starts and
   still logs to console. `dictConfig` itself is wrapped
   (`_safe_logging_config`), so a broken logging config can never be a startup
   outage.
3. **`request_id` correlation** — `RequestIdFilter` is attached to every
   handler, so every record carries the id. `SecurityMiddleware` opens a
   `logfields.request_scope()` per request from the inbound `X-Request-ID` when
   that value is log-safe, else a generated hex id; echoes it back as the
   `X-Request-ID` response header; and emits one structured **access-log line**
   per request on the `scheduler.access` logger.
4. **`mail_admins` on ERROR** — `AdminEmailHandler`, `propagate=False`, behind
   Django's `RequireDebugFalse`. An empty `DJANGO_ADMINS` stays silent by
   design (no pilot operator yet) and `DJANGO_LOG_MAIL=0` turns it off
   explicitly.

Retuning needs no code change — see `.env.example`: `DJANGO_LOG_LEVEL`,
`DJANGO_LOG_DIR`, `DJANGO_LOG_FILE`, `DJANGO_LOG_MAX_BYTES`,
`DJANGO_LOG_BACKUP_COUNT`, `DJANGO_LOG_TO_FILE`, `DJANGO_LOG_MAIL`.

## Captured errors — ErrorEvent (Phase 5.3, 2026-10-24)

ERROR+ records from the `django.request` and `scheduler` loggers are also
captured as database rows by `scheduler.error_report.ErrorReportHandler`
(attached in `LOGGING`, alongside the mail + JSON handlers above):

- each row carries `logger_name`, `level`, `path`, `status`, `request_id`,
  `exc_type`, `message` — the `request_id` joins the access-log line **and**
  the audit chain (`AuditLog.request_id`, closed since the gap below was
  written), so one id reconstructs an incident end to end;
- identical `(logger, exc_type, message, path)` events inside 60 s collapse
  into the first row (cache-keyed dedupe, digested keys so the cache backend
  is swappable) — one pathological endpoint cannot flood the table;
- the handler **never raises**: an observability failure must not become a
  second outage;
- operators read them at the **Errors page** (`/errors/`, staff-only), newest
  first.

This stays within the log-based decision: it is the log pipeline writing its
own index, not a third-party service. The service trigger above is unchanged.

## ~~Known gap — audit rows cannot be joined to log lines by `request_id`~~ CLOSED

`AuditLog` now has a `request_id` column and `audit_entry()` fills it from
`logfields.request_id()` — the join this section described is live, and the
ErrorEvent rows above complete the triangle (log line ↔ audit row ↔ error row).

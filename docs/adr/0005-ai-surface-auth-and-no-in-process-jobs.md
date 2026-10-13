# ADR 0005 — AI endpoints use session auth only; no in-process job state

Status: accepted (2026-10-13). Context: audit findings F-05, F-07.

Decision: the AI/advanced-AI POST views authenticate with the browser session, enforce CSRF, and sit
behind the role gate. The earlier `X-API-Key` shims always returned True and were deleted; no
programmatic client exists, so no token path was added. The async-job mode and the per-process result
cache were deleted: under 3 gunicorn workers a status poll could hit a worker that never saw the job,
and the cache served stale advice. Re-introduce either only with shared (DB/cache-backed) state.

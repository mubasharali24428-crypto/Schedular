# API v1 usage guide (P93) — 2026-10-02

Browser docs: `/api/docs` (Swagger). Machine schema: `/api/openapi.json`
(pinned by `scheduler/test_api_docs.py` — both paths must 200).

## Auth

`Authorization: Bearer <token>` vs `SCHED_API_TOKEN`. Empty expected token
fails closed: every request 401s (no anonymous reads, ever).

```
curl -H "Authorization: Bearer $SCHED_API_TOKEN" \
  http://127.0.0.1:8001/api/v1/versions
# [{"semester":"2025-Fall","department":"CSE","label":"2025-Fall/CSE"}]
```

## Endpoints (published only — drafts never listed)

- `GET /api/v1/versions` → `[{semester, department, label}]`
- `GET /api/v1/versions/{semester}/{department}/assignments` →
  `[{session, day, start, end, room, substitute_teacher|null}]`;
  unknown term → 404, never 500.

## Student endpoints (session auth)

`/api/v1/students/` is exempt from the login gate but authenticates itself: anonymous -> 401.
Admin sees every student, an HOD their own department, a student only their own record
(linked `AppUser.erp_id`); everyone else gets 404, the same as a missing id.

- `GET /api/v1/students/` (admin only) -> `{students, count}`
- `GET /api/v1/students/{id}/` -> `{student, courses, timetable, version}` for the published
  version of the student's term (empty lists when nothing is published; drafts never appear)
- `GET /api/v1/students/{id}/courses/` -> enrolled courses grouped by course

## AI endpoints (browser session only)

`/ai/advanced/api/list/` (GET) and `/ai/advanced/api/tools/` (POST `{tool_name, args}`) need a
logged-in `admin`/`hod` session and a CSRF token. Failures return `{success:false, error,
request_id}`; the exception text is in the server log under that id. There is no token or
`X-API-Key` path, and no async mode. Proposals are advisory; approving one applies nothing.

## Phase 5/6 additions (2026-10-25)

Operator-issued hashed API tokens accept `read` and `write` scopes. The legacy
`SCHED_API_TOKEN` remains read-only. Each authenticated token request counts
toward `ApiToken.request_count`; the per-token sliding window defaults to
120 requests per 60 seconds, configurable through `SCHED_API_RATE_LIMIT` and
`SCHED_API_RATE_WINDOW`. Requests above the limit return 429. Cache outages
fail open. Token-bound users must retain an active write role for entity writes;
bound department operators retain their department visibility.

Paginated reads: `GET /api/v2/versions` and
`GET /api/v2/versions/{semester}/{department}/assignments`, returning
`{items: [...], count: N}` with the existing version/assignment row fields.

New write-scoped endpoints:

- `POST /api/v2/sessions`, `PATCH /api/v2/sessions/{code}`
- `POST /api/v2/rooms`, `PATCH /api/v2/rooms/{code}`
- `POST /api/v2/requests`, `POST /api/v2/requests/{pk}/decide?action=approved|rejected`

Validation errors return 400; missing or hidden entities return 404. Request
decisions require a token bound to an authorized operator. Session creation
is atomic, and published session/room metadata edits refuse until archived.
These are create/update/decision surfaces, not full entity CRUD: entity
read/delete endpoints and their retention policy have not been implemented.

## Versioning

Additive changes need no version bump; breaking changes ship a new major
with one-term overlap (`docs/integration_contract.md`).

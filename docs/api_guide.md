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

## Versioning

Additive changes need no version bump; breaking changes ship a new major
with one-term overlap (`docs/integration_contract.md`).

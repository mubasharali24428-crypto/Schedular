# Integration Contract Freeze (P55 — closes Phase 5)

> Every external surface below is FROZEN as specified. Change requires an A0 stamp + a version bump per the policy at the bottom. Internal callers (views, commands) are NOT covered — only the wire shapes.

## Surfaces

- **Published-read API v1** (`scheduler/api.py`, mounted `/api/`)
  - `GET /api/v1/versions` → `[{semester, department, label}]` (published only; drafts/archived never listed)
  - `GET /api/v1/versions/{semester}/{department}/assignments` → `[{session, day:int, start, end, room, substitute_teacher|null}]`; unknown/draft-only → 404
  - Auth: `Authorization: Bearer <SCHED_API_TOKEN>`; empty token setting = fail-closed (all 401)
- **Per-teacher ICS subscription** (`scheduler/ics_tokens.py` + `/my/ics/<token>/`)
  - Token = TimestampSigner salt `teacher-ics` over `teacher:<name>`; TTL `SCHED_ICS_TTL_SECONDS` (default 365d)
  - Feed: RFC 5545 VCALENDAR, one weekly-recurring VEVENT per published block, teacher-sliced; bad/expired token → 404
  - Signing ≠ encryption: teacher name is readable inside the token (forgery-proof, not secret)
- **Publish webhook** (`scheduler/webhooks.py::fire_publish`, wired 2026-10-15: fired by the UI publish view after the publish commits; env `SCHED_WEBHOOK_URL` + `SCHED_WEBHOOK_SECRET`; a send failure or blank secret is audited as `webhook_failed` and never fails the publish; the 5 s timeout blocks that one request)
  - POST JSON `{event:"timetable.published", label, placed, total, conflicts, at}`; headers `X-Sched-Signature: sha256=<hmac>` + `X-Sched-Event`
  - Blank URL → no-send (False); blank secret + URL set → ValueError (unsigned webhooks refused); network/non-2xx → False (fail-safe)
- **Weekly export email** (`export/weekly_email.py::send_weekly`, operator-run, no cron)
  - One message, attachments `timetable-<label>.csv` + `.ics`; disabled (no recipients/localhost SMTP/no rows) → `{sent: False}`; fail-safe False

## Shapes (frozen)

- Assignment row: `{session:str, day:int 0-4, start:"HH:MM", end:"HH:MM", room:str, substitute_teacher:str|null}`
- Version label: `"{semester}/{department}"` (e.g. `2026-ODD/CSE`)
- CSV header: `session,day,start,end,room,version` (headers-only on empty)

## Versioning + deprecation policy

- API paths carry the major (`/v1/`); breaking shape changes ship a new major and keep the old for ONE pilot term, then remove with a roadmap note.
- Additive fields (new optional keys, new endpoints) need no version bump; document in this file.
- Webhook event names are versioned by the `event` string (`timetable.published`); renames follow the same one-term overlap.
- ICS/CSV bytes are formats, not APIs: row-shape additions allowed, column/header removals follow the one-term rule.
- Settings knobs (`SCHED_API_TOKEN`, `SCHED_WEBHOOK_URL/SECRET`, `SCHED_ICS_TTL_SECONDS`) are deployment config, never part of the wire contract.

## Explicitly NOT contracted

- Draft/archived reads (published-only everywhere); internal helpers (`_saved_assignments`, `published_version`); email subjects; audit contents.
- Lab-window provenance: rows circulating here may carry MOCK-prefilled timings (data, never official) — runtimes, not this contract, carry official timings when they arrive.

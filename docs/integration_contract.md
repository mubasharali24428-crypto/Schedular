# Integration Contract Freeze (P55 — closes Phase 5)

> Every external surface below is FROZEN as specified. Change requires an A0 stamp + a version bump per the policy at the bottom. Internal callers (views, commands) are NOT covered — only the wire shapes.

## Surfaces

- **Published-read API v1** (`scheduler/api.py`, mounted `/api/`) — DEPRECATED (P1.10)
  - `GET /api/v1/versions` → `[{semester, department, label}]` (published only; drafts/archived never listed)
  - `GET /api/v1/versions/{semester}/{department}/assignments` → `[{session, day:int, start, end, room, substitute_teacher|null}]`; unknown/draft-only → 404
  - Auth: `Authorization: Bearer <SCHED_API_TOKEN>`; empty token setting = fail-closed (all 401)
  - Deprecation marking (P1.10): every v1 response carries `Deprecation: true`, plus `Sunset: <HTTP-date>` when `SCHED_API_V1_SUNSET` (ISO date) is configured. Response BODIES stay byte-identical; only headers were added. Each request logs one structured usage line (`api.v1.usage`: endpoint + principal) — the consumer inventory before the Sunset date is measured, not guessed. v2 (same row shapes inside `{"items": [...], "count": N}`, paginated) is the migration target.
- **Rules API v1** (`scheduler/api.py`, P1.9 — additive endpoints)
  - `GET /api/v1/rules/windows` → `[{id, room, days:[int], start, end, applies_to, is_official}]` (read scope; MOCK and official both listed)
  - `POST /api/v1/rules/windows` body `{room_code, days, start, end, applies_to?}` → one window, created through the same domain path as the UI form (validation, MOCK:/OFFICIAL: labelling, audit); domain error → 400. WRITE scope required — a read-only token (including the legacy static token) gets 403.
  - `POST /api/v1/rules/sessions/validate` body `{course?, duration_min?, section_ids?}` → `{ok, errors:[str]}` (read scope; stateless, writes nothing)
- **Per-teacher ICS subscription** (`scheduler/ics_tokens.py` + `/my/ics/<token>/`)
  - Token = TimestampSigner salt `teacher-ics` over `teacher:<name>`; TTL `SCHED_ICS_TTL_SECONDS` (default 365d)
  - Feed: RFC 5545 VCALENDAR, one weekly-recurring VEVENT per published block, teacher-sliced; bad/expired token → 404
  - Signing ≠ encryption: teacher name is readable inside the token (forgery-proof, not secret)
- **Publish webhook** (`scheduler/webhooks.py`; WIRED as of P1.6 — dispatched after the publish transaction commits)
  - POST JSON `{event:"timetable.published", label, placed, total, conflicts, at, event_id, delivery_id, revision}`; headers `X-Sched-Signature: sha256=<hmac>` + `X-Sched-Event`
  - `event_id` identifies the publish event (stable forever); `delivery_id` identifies ONE delivery attempt-chain and is reused across retries — receivers dedup on `delivery_id`, never re-process an `event_id` they have already applied; `revision` is the version's `updated_at` (ISO) so a receiver can detect ordering
  - Blank URL → no-send; blank secret + URL set → ValueError (unsigned webhooks refused); network/non-2xx → delivery recorded as failed (fail-safe: never breaks the committed publish)
  - Retries: `manage.py webhook_retry` (dry-run default, `--confirm` to send) re-fires every event without a successful delivery, reusing the SAME `delivery_id`
  - `at` remains for compatibility; `event_id`/`delivery_id`/`revision` are additive (P1.6)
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
- Settings knobs (`SCHED_API_TOKEN`, `SCHED_WEBHOOK_URL/SECRET`, `SCHED_ICS_TTL_SECONDS`, `SCHED_API_V1_SUNSET`) are deployment config, never part of the wire contract.

## Explicitly NOT contracted

- Draft/archived reads (published-only everywhere); internal helpers (`_saved_assignments`, `published_version`); email subjects; audit contents.
- Lab-window provenance: rows circulating here may carry MOCK-prefilled timings (data, never official) — runtimes, not this contract, carry official timings when they arrive.

## Phase 3 internal solver additions (owner-authorized, 2026-10-24)

The public solve signature and result remain unchanged. Optional input fields
default to no additional constraints: room `features`, session
`required_features` (hard in both engines), and teacher `prefer`/`avoid` windows
(`{day: 0..6, start: HH:MM, end: HH:MM}`). Substituted assignment rows retain
their `substitute_teacher` through repairs; replacement teachers must be qualified
and free for the entire block, and absent teachers cannot act as substitutes.

Partial re-solves pass `fixed_assignments` alongside the target sessions. Each
fixed reservation contains `{day, start, end, room_id, teacher_id?, section_ids[]}`;
its room, effective teacher and sections remain busy in both engines. These
reservations are not emitted as newly solved rows, and the stored original rows
are preserved. Missing reservations default to an empty list, retaining the
historical full-solve behavior and goldens.

Profiles are isolated per execution context. New waste, room-change, buffer and
availability soft terms apply to the default heuristic engine; the opt-in CP-SAT
objective still applies only its historical home preference. Hard room features
and fixed reservations apply to both engines. Draft weight changes and moves
advance the publication revision and serialize with publication under the same
parent row lock.

## Phase 5/6 additive surfaces (owner-requested verification, 2026-10-25)

The v2 version/assignment reads return the same row fields as v1 in a
paginated `{items, count}` envelope. The new write-scoped entity routes are
`POST/PATCH /api/v2/sessions[/{code}]`,
`POST/PATCH /api/v2/rooms[/{code}]`, `POST /api/v2/requests`, and
`POST /api/v2/requests/{pk}/decide?action=approved|rejected`. Creation/update
uses domain validation and audit; published metadata edits refuse until archived.
Entity read/delete routes are not part of this implementation.

The signed widget route `/widget/<token>.json` uses salt `widget-feed`, independent
of teacher/room ICS salts, with the configured ICS token TTL. It returns
`{kind, key, version, next, count}`; each next row carries an ISO date, weekday,
start/end, course, room/type, and minutes until the slot. The signed URL is a
bearer credential and works without a browser session.

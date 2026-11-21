# Admin training guide (P89) — 2026-10-02

Screenshots are real (headless Chrome 154, 1280×800, dev seed data) and live
in `docs/assets/admin_*.png`. Regenerate: start the server, screenshot the
five pages below, keep the filenames.

## 1 · Dashboard (`/`)

![dashboard](assets/admin_dashboard.png)

KPIs (sections/rooms/sessions/windows/pending requests) + latest sessions.
Start here every morning; the pending-requests KPI is your queue depth.

## 2 · Sessions (`/sessions/`)

![sessions](assets/admin_sessions.png)

Add sessions with course, duration (60–180), section IDs, combined strength.
Merge stays OFF unless Admin/HOD opts in per session. Room assignment is the
solver's job — the form says so and stores nothing room-like.

## 3 · Publish (`/publish/`)

![publish](assets/admin_publish.png)

Draft → **Publish** solves once and stores the snapshot; publishing a newer
draft archives (never deletes) the old one. Exports read the saved snapshot,
so an archived version exports what was published. Bad publish? Re-publish
the archived version (P87 drill).

## 4 · Reschedule (`/reschedule/`)

![reschedule](assets/admin_reschedule.png)

Pick what happened (room/equipment/teacher), preview the change-rate KPI +
from→to table, then Apply lands a NEW draft — published rows are never
mutated. `allow_day_move` is the only way a class changes days.

## 5 · Export (`/export/`)

![export](assets/admin_export.png)

CSV (spreadsheet), ICS (calendar feed), print-ready PDF. All read the
published snapshot. ERP reads published only.

---

## 6 · Analytics (`/analytics/`) — Phase 5.4/5.5 (2026-10-24)

Room/teacher utilization per version (minutes busy vs a 5×10 h week
budget), unassigned-session counts, week-over-week trend, and
change-request analytics (approval rate, median decision time, hotspot
rooms). `?format=csv` downloads the utilization table.

## 7 · Shadow compare (`/shadow/`) — Phase 5.6

Runs the **heuristic** and **CP-SAT** engines on the same current data and
diffs them (placed, conflicts, wall time). A green verdict means CP-SAT
placed at least as many sessions with no more conflicts. The per-version
engine choice lives on `TimetableVersion.engine`; the default stays
`heuristic` until the engine-delta bench says otherwise:

```
python manage.py bench_engines     # both engines on the sample fixtures → bench/engine-deltas-latest.json
```

## 8 · Errors (`/errors/`) — Phase 5.3

Every ERROR+ log record becomes an `ErrorEvent` row (path, status,
request_id, exc_type, message) with 60-second dedupe. The `request_id`
joins the access log and the audit chain — hand it to users, search it
everywhere. See `docs/error_reporting.md`.

## 9 · Exams, bookings, blackouts — Phase 6

- **Exams** (`/exams/`): sittings with room, invigilator and expected
  strength; refused on room clashes, capacity shortfalls, or overlapping
  students (via enrollments).
- **Bookings** (`/bookings/`): ad-hoc room use as `TermEvent(kind="booking")`
  on a date; refused when the room is blacked out or already taken by a
  published class, a dated booking, or an exam. Shows in the week grid.
- **Blackouts** (`/blackouts/`): closures scoped to global / room type /
  department / single room, date-ranged (lab maintenance week).

## 10 · Swaps (`/requests/`) — Phase 6.5

Teachers propose a **swap** (their session vs a colleague's). Two-party by
construction: nothing appears in any queue — not the colleague's, not an
admin's — until the counterpart consents at `/requests/<id>/consent/`.
Then it flows as a normal change request.

## 11 · Student identity + calendars — Phase 5.8/6.6/6.7

Students bind their login via the identity-link request (`/students/` page);
operators approve or deny — the loose "username equals student name" match is
gone. Bound students get `/students/me/` (own timetable), the combined
calendar, and a **print-friendly card**; every teacher/student row also has a
**widget feed** URL (signed JSON for lock-screen widgets).

## 12 · Rollover (`/rollover/`) — Phase 6.1

Copy a published term into the next term as a NEW DRAFT: assignments are
cloned, dated term events shift by the term-start difference, and the draft
goes through the normal edit → review → publish path. Nothing from the old
term is mutated.

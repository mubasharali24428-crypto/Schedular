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

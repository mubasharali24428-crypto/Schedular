# Term recurrence — dated occurrences from weekly meetings

Built 2026-10-17 (Session 1). Seed-driven: data arrives via `manage.py seed_fall_2026`;
read-only page at `/schedule/`. No create/edit UI yet (deferred to the UI polish pass).

## What it is

The scheduler always had weekly grids and a solver, but no calendar: "CS-101, Mondays+Wednesdays
09:00–10:15" existed only as a repeating pattern. This layer turns that into **dated occurrences**
(term calendar) with exceptions (cancelled / moved single dates) and closures (holiday weeks), so a
human can see "what happens on 2026-10-12" and the machine can check room/teacher/student clashes
across real dates.

## Data model — `scheduler/models_recurrence.py`

- `Term` — code, name, start_date, end_date, timezone (default `America/Los_Angeles`), notes;
  constraint `term_end_after_start`.
- `TermEvent` — code, title, kind `event|closure`, date range, all_day + start/end (HH:MM),
  room (SET_NULL), location, reason. Only `closure` rows affect the engine.
- `RecurringMeeting` — code, term FK, session FK, room FK (nullable, SET_NULL), `days` JSON list
  (0=Monday), start/end (wall clock), start_date, end_date (null = until term end), timezone.
- `MeetingException` — one row per touched occurrence: kind `cancelled|moved`; moved may carry
  new_date / new_day / new_start / new_end / new_room; unique per (meeting, date).

`Room` also gained `name` (display name, e.g. "Science Building 101") and `features` (JSON list),
and `ROOM_TYPES` gained `"meeting"` (label "Meeting room"); migration
`scheduler/migrations/0022_recurrence_and_room_features.py`.

## Engine — `scheduler/recurrence.py`

Pure stdlib + `zoneinfo` — no Django import, no DB. Occurrence dict shape:

```python
{meeting_id, session_id, room_id, date, weekday, start, end, status, original_date, reason,
 timezone, start_dt, end_dt}
```

Rules:

- Dates expand with `timedelta` on `datetime.date` — wall clock is constant across DST
  (09:00 stays 09:00; the UTC offset shifts on the daylight-saving boundary).
- `end <= start` on the wall clock means the block crosses midnight (end lands on the next day).
- A meeting is clipped to the term on both ends; `end_date=None` is legal only with a term horizon.
- A `closure` removes occurrences inside its inclusive date range.
- `cancelled` exceptions keep the row visible (status badge) but exclude it from every scan.
- `moved` emits the occurrence once at the new slot (new_date, or new_day resolved to the same
  calendar week); the original date is gone; `original_date` + reason render in the UI.
- Overlap conflicts: same room, same teacher (session's teacher), same enrolled student — interval
  overlap is strict; back-to-back blocks are legal. `cancelled` rows never conflict.
- Capacity warnings: enrollment > room capacity (once per session+room, not per week), missing room,
  missing teacher.

Every invalid input raises `ValueError` naming the meeting and the flaw — no silent repair.

`build_report(term, meetings, exceptions, closures, sessions, rooms, enrollments)` returns
`{term, occurrences, conflicts{room,instructor,student}, warnings, counts}`.

## Fall 2026 MOCK datasets — `manage.py seed_fall_2026`

- `--dataset main|conflict` (default `main`), `--reset` (delete this dataset's rows, then seed),
  `--allow-production`.
- Refuses to run when `DEBUG` is off (looks like a production DB) unless `--allow-production`.
- User passwords come from `SCHED_FIXTURE_PASSWORD`; unset leaves every fixture login unusable.
- Idempotent: re-running subsets/creates to the same state; `--reset` deletes exact fixture-owned
  codes first (rooms survive deletion when a meeting still references them).

**main** (`fall-2026`, 6 rooms, 10 sessions, 9 meetings, 6 sections, 2 students, 9 enrollments):
144 occurrences, 1 cancelled (CS-101 lecture, 2026-10-12), 1 moved (ENG-150 lab, 2026-10-21,
computing lab 1 → 2), Thanksgiving closure empties the week of 2026-11-23, **0 conflicts,
0 warnings** — clean by construction.

**conflict** (`fall-2026-conflict`, 3 sessions, 3 one-shot meetings on Mon 2026-09-21, 09:00–10:15):
room clash + instructor clash (Jordan Lee) + student clash (Taylor Kim, ERP-2026-1001) + one
capacity warning (66 enrolled > 60 seats) — exactly the four cards the page demonstrates.

Fixture data lives in `scheduler/fall2026_fixture.py` (pure dicts; `main_engine_inputs()` /
`conflict_engine_inputs()` feed the engine without a database).

## Page — `/schedule/`

`scheduler/views_ui.py::term_schedule` + `templates/term_schedule.html` (nav: "Term schedule").
Read-only. Shows term facts, four count cards (room/instructor/student conflicts, warnings), a
conflict table (kind/date/detail/side A/B), the warnings table, term events, and the full
occurrence list (date, day, time, course, teacher, room, status badge). Terms are switchable via
`?term=<code>`; empty DB shows a "seed the dataset" card.

## Tests

- `scheduler/test_recurrence.py` — 30 engine tests, pure: DST wall clock + UTC shifts, midnight
  crossing, clipping, open-ended rejection, 11-case invalid-input matrix, exceptions, closures,
  conflicts (incl. back-to-back legal), capacity dedup, determinism.
- `scheduler/test_fall2026_fixture.py` — 15 tests: dataset math pinned against the engine (144/1/1/
  0/0/0 and the conflict quartet), row shapes, idempotency, reset isolation, production guard both
  ways, password env, student-login wiring.
- `tests_e2e/test_term_schedule_ui.py` — 10 route tests: empty state, clean render, conflict render,
  term selector, unknown-term fallback, nav reachability, CSV/ICS downloads + their 404 state,
  page download links.

## Limits (stated, not hidden)

- In-app editor at `/schedule/edit/` (+ `/schedule/<code>/edit/`): terms, weekly meetings,
  exceptions and events are editable by writer roles; anonymous sees a read-only view.
  Bulk/demo data still comes from `seed_fall_2026`; the Django admin (staff-only,
  `scheduler/admin.py`) and the shell remain as secondary doors.
- Only `closure` TermEvents reach the engine; `event` rows are informational.
- Occurrence feeds: `/schedule/export.csv` + `/schedule/export.ics` (`?term=<code>`), built by
  pure `export/occurrences.py` — one row/VEVENT per occurrence, midnight-crossing aware,
  `STATUS:CANCELLED` for cancelled. (The version-snapshot export page is separate and unchanged.)
- No per-occurrence edit, no holiday calendar beyond explicit closures, one timezone per meeting.

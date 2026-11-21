# Pilot data request (P95–P96 input) — what the department must provide

> Status: **no pilot department exists yet** (P96 blocked, `docs/next_100_sessions.md`
> Phase 11). This file is the ask: give it to the department office and the ERP admin.
> Formats are frozen and validated by the importers — §3's dry-run is the acceptance
> test. Format rules live in `docs/data_dictionary.md` (single source of truth; this
> file only repeats the headers so a human can fill a spreadsheet).
>
> 2026-10-25 update: the owner supplied a provisional testing inventory — 7
> first-floor rooms and 5 labs usable 11:00–17:30 on weekdays. It is loaded by
> `python manage.py seed_faculty_rooms` (default department CSE) with placeholder
> names/capacities and **MOCK-labelled** windows. Real room names, capacities and
> written lab timings are still required before an OFFICIAL import can replace it.

## 1. What to collect (human actions)

| # | item | provider | notes |
|---|---|---|---|
| 1 | Department name + semester for the first grid | department office | one department only (scope non-trigger for ISSUE-9) |
| 2 | Rooms + official lab timings | department office | CSV template §2; lab timings confirmed in writing (replaces all MOCK: labels) |
| 3 | Sessions (courses) for the week | department office | CSV template §2 |
| 4 | ERP contact + integration intent | ERP admin | pull `/api/*`, publish webhook, both, or neither — decide with `docs/secrets.md` §1 |
| 5 | Pilot owner who signs the go/no-go | department head | signature gate: `docs/go_nogo_v2.md` |

## 2. CSV templates (headers byte-exact — the importers reject copies that drift)

Rooms (`import_rooms.py` header):

```csv
room_id,erp_id,capacity,type,home_dept,windows
R101,,60,theory,CSE,"OFFICIAL:freshers Mon 09:00-12:00|Wed 09:00-12:00|Fri 09:00-12:00"
LAB1,ERP-LAB1,30,lab,CSE,"OFFICIAL:lab-a Mon 14:00-17:00|Wed 14:00-17:00"
```

Sessions (`import_sessions.py` header):

```csv
session_id,course,duration_min,teacher,section_ids,combined_strength,is_merged,required_room_type,windows_group
S101,CS101,90,Anita Rao,SEC1;SEC2,60,false,theory,OFFICIAL:freshers
S102,CS105 Lab,180,Imran Khan,LABA,30,false,lab,OFFICIAL:lab-a
```

Rules that trip people up (authoritative: `docs/data_dictionary.md`):

- `windows`/`windows_group` labels are mandatory when the cell is non-empty, and must be
  verbatim `OFFICIAL:` for pilot data — `MOCK:` is never accepted as real timing.
- In the `windows` cell the label appears **once at the start** and covers every day window in
  that cell: `OFFICIAL:freshers Mon 09:00-12:00|Wed 09:00-12:00`. Repeating the label per
  segment (`...|OFFICIAL:freshers Wed ...`) is rejected. One room row = **one group**; a room
  with empty `windows` is open all week.
- The label is a **matching key**, not a display name: a session with `OFFICIAL:freshers` can
  only use rooms whose label is `freshers` (a room serves one group per CSV row — to host a
  second group's sessions, give the room windows for that group in the window editor after
  import, or import the room under that group). Use the same group names on rooms and
  sessions — mismatched sets mean nothing places.
- `type` / `required_room_type`: lowercase `theory` or `lab` only.
- Durations sit on the 30-minute grid, 60–180. `section_ids` join with `;`.
- Merged sessions reserve `combined_strength` + 10% at solve time (60 → 66 seats). The sessions
  dry-run prints `WARN` when no already-imported room of the required type is that large — split
  the merge or raise capacity. The row still imports, but it cannot place; import rooms first.
- A theory room may leave `windows` empty (open all week); a lab may not.
- `erp_id` is optional; leave blank until the ERP backfill assigns it.

## 3. Validation (acceptance = zero REJECTs, run before handing data over)

```sh
python manage.py import_rooms rooms.csv        # dry-run default: OK/REJECT per row, zero writes
python manage.py import_sessions sessions.csv  # same contract
```

Dry-runs are safe against any DB (they write nothing); the UI import page (`/import/`)
applies with re-validation and a backup reminder. Post-import checks:
`docs/data_quality_checklist.md`.

## 4. Also needed for the shadow compare (P95 gate 2)

The department's **current manual timetable for the same week** — any layout the office
already uses (CSV or spreadsheet). The compare shape + demo live in
`docs/shadow_report.md`; the harness (`export/shadow.py`) adapts to the office format
rather than forcing a template.

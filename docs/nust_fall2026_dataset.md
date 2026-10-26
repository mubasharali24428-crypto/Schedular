# Fall 2026 realistic dataset (`seed_nust_fall2026`) — what is real and what is invented

The pilot is blocked on human-supplied data, but the app should still be exercised at
the size a real department produces. This dataset is that exercise. **It is MOCK data**
and every timing carries a `MOCK:` label, so it can never be mistaken for an official
timetable (risk 1 in `docs/risk_log.md`).

## Provenance, part by part

| part | status | source |
|------|--------|--------|
| Sem 1-2 course codes, titles, credit hours | **real** | NUST NBC "BS CS Study Plan" (nbc.nust.edu.pk/department-page/cs-tentative-study-plan/): CS-110 3+1, MATH-101 3+0, MATH-161 3+0, HU-114 3+0, CS-108 2+1, HU-131 0+1; CS-220 3+1, CS-212 3+1, MATH-222 3+0, MATH-234 3+0, EE-223 2+1, HU-132 0+1 |
| Sem 3-6 course codes (CS-353, CS-272, MATH-361, CS-250, HU-101, SE-200, CS-599 …) | **real codes, partly incomplete mapping** | same page lists codes without titles in the fetched table |
| Sem 3-6 titles ("Operating Systems", "Computer Networks" …) | **standard, not quoted** | HEC/NCEAC 2023 BS-computing core subjects; codes follow the NUST EECS numbering convention |
| ECE/ME course set | **invented shape** | plausible EE/ME codes; not taken from a published scheme |
| Instructor names, emails | **invented** | generic naming pattern; no real academic is named as teaching anything |
| Rooms, capacities, `HALL-A/B` | **invented** | sized from the demand the generator produces |
| All timings and room windows | **invented, `MOCK:`-labelled** | the importer rejects an unlabelled window, so nothing here can read as official |
| Enrolment / section sizes (45) | **invented** | chosen so a merged freshman lecture fits a real hall with the solver's +10% reservation |

Treat the *shape* (credit hours -> weekly blocks, section counts, shared lectures, lab
windows) as the useful part. Treat any individual row as fiction.

## Scale

| | |
|---|---|
| departments | CSE, ECE (`DEPARTMENTS` in `scheduler/nust_fall2026.py`) |
| semester / term | `2026-FALL` / `fall-2026` (2026-09-21 -> 2026-12-18, same term as `seed_fall_2026`) |
| rooms | 43 (21 departmental theory + 2 shared halls, 20 labs) |
| teachers | 24 (12 per department) |
| sections | 27 |
| sessions | 306 (80 lab blocks, 10 merged freshman lectures) |

Scaling it up is a data change, not a code change: add semester groups to `SCHEME`, or add
a department key to `DEPARTMENTS`/`DEPT_ROOMS`. Capacity measured at this scale on the
shared dev DB (448 sessions total): 72 s, consistent with `docs/capacity_sizing.md`
(450 sessions = 72 s).

## Commands

```sh
python manage.py seed_nust_fall2026                    # write the rows (DEBUG-only guard)
python manage.py seed_nust_fall2026 --export-csv       # + fixtures/nust_fall2026/*.csv
python manage.py seed_nust_fall2026 --solve            # + a DRAFT version per department
python manage.py seed_nust_fall2026 --reset            # delete exactly this fixture's rows
```

It never publishes: `--solve` creates drafts only, so the live published snapshot stays
`2026-ODD/CSE` until an owner decides otherwise.

## Verification this dataset is honest

1. **The exported sheets pass the real importers** — that is the pilot contract, so it is
   tested, not assumed: `import_rooms` 43/43 OK, `import_teachers` 24/24 OK,
   `import_sessions` 306/306 OK with 0 capacity warnings.
   Pinned by `scheduler/test_nust_fall2026.py` (which runs every CSV row through
   `import_rooms.validate_row` / `import_sessions.validate_row`).
2. **A merged lecture must fit a room.** The solver reserves `combined_strength` + 10%, so
   merging 4 x 45 = 180 students needs a >= 198-seat hall. `_merged_ok` enforces it and
   `test_merged_lectures_fit_their_room_with_the_ten_percent_buffer` pins it — this is the
   exact defect class that made the 2026-10-17 synthetic pilot package place 17/20.
3. **Labs are one window group per room.** `import_rooms.parse_windows` accepts exactly one
   `MOCK:`/`OFFICIAL:` label per row, and re-importing the same `room_id` deletes the first
   row's windows — so a two-group lab cannot be expressed in the CSV format. Freshers and
   seniors therefore get separate labs (`…f` / `…s` suffixes).
4. **The solve is clean.** On the seeded dev DB: 446 of 448 sessions placed with 0 room,
   0 teacher and 0 section double-bookings; the 2 unplaced rows are two sections of one
   course, which is the intended visible scarcity, not a hidden violation.

## What this is not

Not pilot data. Not official timings. Not a substitute for `docs/pilot_data_request.md`
(P95/P96 remain human-gated), and not a reason to flip the engine (ISSUE-9 trigger
unfired — see `docs/s11e_trigger_status.md`).

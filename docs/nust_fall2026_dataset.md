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
| Rooms, capacities, `HALL-A/B` | **invented** | sized from the demand the generator produces *and then re-sized after the first publish*: a 45-student section needs a 45-seat theory room, a lab needs a room that holds the batch it actually runs |
| All timings and room windows | **invented, `MOCK:`-labelled** | the importer rejects an unlabelled window, so nothing here can read as official |
| Enrolment / section sizes (45) | **invented** | a NUST-scale section, not a 200-seat mega-lecture |
| **Lab batch size (30)** | **invented** | a lab does not take the whole section at once — it runs as a batch. See "Why labs are batches" below |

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
| lab rooms | 36- and 50-seat, one window group each (`MOCK:freshers` / `MOCK:seniors`) |
| lab blocks | 36 freshers + 44 seniors, every one `combined_strength = 30` |

Scaling it up is a data change, not a code change: add semester groups to `SCHEME`, or add
a department key to `DEPARTMENTS`/`DEPT_ROOMS`.

## Why labs are batches (the defect this section records)

The first version of this dataset gave every lab session the section's full strength (45)
and paired it with 30-seat labs. Nothing noticed: the importers accept any strength, the
contract tests only check field shapes, and `Solver.solve()` reports unplaced sessions as
a *result*, not an error. It was only **publishing** the dataset that showed 36 of 80 lab
blocks coming back `unplaced_session` with `room_type_mismatch`/capacity blockers.

So the generator now models what a department actually does — `LAB_BATCH_SIZE = 30`, a
section splits into batches for the lab — and the labs seat 36 or 50. The invariant is
pinned by `test_every_session_has_a_room_that_can_actually_hold_it`, which runs every
generated session through the real `solver.solver.capacity_needed()` and asserts some room
of the required type can hold it. That test fails on the pre-fix dataset.

Capacity arithmetic, since it is what the test encodes: the +10% reservation applies
**only to `is_merged` sessions** (`solver/solver.py:105`), so a plain 45-seat lecture needs
a 45-seat room, while 4 x 45 = 180 merged needs 198 — which is why `HALL-A/B` are 220.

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
2. **Every session has a room that can hold it.** `solver.solver.capacity_needed()` adds
   the +10% reservation only to merged sessions, so the check differs per row: a plain
   lecture needs strength <= capacity exactly, a 4 x 45 = 180 merge needs 198 (hence the
   220-seat halls), and a 30-student lab batch needs a 36- or 50-seat lab.
   Pinned by `test_every_session_has_a_room_that_can_actually_hold_it`. This is the exact
   defect class that made the 2026-10-17 synthetic pilot package place 17/20.
3. **Labs are one window group per room.** `import_rooms.parse_windows` accepts exactly one
   `MOCK:`/`OFFICIAL:` label per row, and re-importing the same `room_id` deletes the first
   row's windows — so a two-group lab cannot be expressed in the CSV format. Freshers and
   seniors therefore get separate labs (`…f` / `…s` suffixes).
4. **The whole flow was run, end to end, on a throwaway database.** Not just the suite:
   seed -> both importers dry-run -> publish -> `/api/v2` read-back -> every export ->
   every UI page, as a real login.

   | step | result |
   |------|--------|
   | `seed_nust_fall2026` | 43 rooms / 306 sessions / 27 sections / 24 teachers (CSE 218, ECE 88) |
   | `import_rooms` / `import_sessions`, dry-run then `--confirm` | 43 ok, 0 rejected / 306 written, 0 rejected |
   | publish (one solve of the whole DB, as the CSE version) | **305 of 306 placed**, 1 conflict, ~13 s, 305 stored rows |
   | `/api/v2` paged read-back | 305 / 305 rows over pages of 100 (`{count, items}`); `page_size` over the cap clamps instead of erroring |
   | CSV / ICS | 16,542 B, 305 data rows / 63,835 B, 305 VEVENTs, 305 weekly rules |
   | print PDF / enhanced CSV + PDF | 30,304 B / 16,665 B + 77,622 B |
   | overlap scan of the stored snapshot | 0 room, 0 teacher, 0 section double-bookings; 35 of 43 rooms used |
   | UI pages as an admin | 20 routes, all 200 in 5–127 ms (largest: dashboard 227 KB, `/grid/` 180 KB) |
   | teacher role posture | 403 on publish / reschedule apply / term writes / `/audit/` / the roster; `/my/` and filing a request still work |

   The one unplaced row is `CSE6CS533BC6S2` — a senior lab whose window group has no free
   2-hour slot left on the `MOCK:` windows. That is visible scarcity, not a hidden
   violation: it is reported in the solve's `conflicts[]` with a `first blocker` reason.

   Earlier claims in this file described a *solve* on the shared dev DB (448 sessions with
   other fixtures loaded, 72 s — see `docs/capacity_sizing.md`). The table above is the
   dataset on its own, published, which is the path the pilot will actually take.

## What this is not

Not pilot data. Not official timings. Not a substitute for `docs/pilot_data_request.md`
(P95/P96 remain human-gated), and not a reason to flip the engine (ISSUE-9 trigger
unfired — see `docs/s11e_trigger_status.md`).

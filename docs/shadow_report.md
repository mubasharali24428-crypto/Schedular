# Shadow-mode report (A5 P20)

Shadow mode answers one question: **what would change if we published the
solver output over the manual timetable?** No writes, no DB — a pure diff.

## How a human runs it

1. Export the manual timetable as CSV with the **export CSV shape**
   (`export/build.py::to_csv` header): `session,day,start,end,room,version`
   — day accepts `Mon..Sun` (or int 0–6), times `HH:MM`.
2. Export the solver timetable the same way (publish page → CSV).
3. Call `export/shadow.py::compare(manual_rows, solved_rows, conflicts)`
   with both row lists as `{session_id, day, start, end, room_id}` dicts and
   `conflicts` = the solver's conflict list (kept verbatim).
4. Read the report: `matched[]` identical, `moved[]` same session with
   `from→to` + reason (`room_swap` / `slot_shift` / `day_move`),
   `missing[]` in manual but unplaced by solver (the gaps),
   `extra[]` placed by solver but absent from manual,
   `manual_conflicts[]` solver codes verbatim, `notes[]` one-line summary.

## Seed demo (pilot-week sample, no manual sheet exists yet)

Seed-vs-seed is clean: 6/6 sessions matched, nothing moved. Synthetic manual
variant (human swaps `s-cse301-merged` to another room; solver drops
`s-mech-hw`): **4 matched, 1 moved (`room_swap`), 1 missing (`s-mech-hw`
solver gap), 0 extra, 1 solver conflict** (`day_move_not_allowed`,
`s-ece201`, kept verbatim in `manual_conflicts`).

Real department sheet still a human action (Phase 1 exit gate) — this harness
is the tool that will grade it when it arrives.

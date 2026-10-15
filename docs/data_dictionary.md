# Data dictionary — pilot data (P22 closes Phase 1)

> Scope: maps every pilot-data rule to the file that owns it; rule text lives in code, not here. (AGENTS.md; docs/next_100_sessions.md P22)
> Operator path: docs/runbook.md steps 10-14; manual-vs-solver diff: docs/shadow_report.md.

## Entities (DB tables)

- Room (scheduler/models.py): code unique required; erp_id nullable (null+blank); capacity int required; type required (theory/lab); home_dept required (soft preference only, AGENTS.md domain rules).
- Room windows live as RoomWindow rows (scheduler/models_windows.py): room FK required; days JSON required (0=Mon..6=Sun); start/end HH:MM required; applies_to required, default MOCK:freshers.
- Session (scheduler/models.py): code unique required; erp_id nullable (null+blank, migration 0007 per AGENTS.md P19); course required; duration_min required 60-180; is_merged required default false; section_ids JSON required default []; combined_strength required int; required_room_type nullable; windows_group nullable; teacher nullable (null => teacher-overlap rule cannot fire).
- Section (scheduler/models_section.py): code unique required; semester required; department required; solver never reads it — Session.section_ids strings stay the contract (AGENTS.md A0 unblock).
- ChangeRequest (scheduler/models.py): teacher required; proposed_day/start/duration/room all nullable; reason text blank-allowed; status required default pending (pending/approved/rejected).
- TimetableVersion (scheduler/models_version.py): semester required; department required; state required default draft (draft/published/archived); created_at auto; exactly one published per (semester,department) (unique_published_per_term; publish archives previous, AGENTS.md).
- Assignment (scheduler/models_assignments.py): version FK required; session_id/day/start/end/room_id required (day 0=Mon..6=Sun, times HH:MM); part_index nullable (split blocks only); unique (version,session_id,day,start,room_id).

## Frozen solver shapes (solver/types.py; AGENTS.md frozen contracts)

- Session {id, course, duration_min 60-180, is_merged default false, section_ids[], combined_strength} + additive-optional teacher_id/required_room_type/windows_group/dept/parts (absent => no constraint).
- Room {id, erp_id nullable, capacity, type theory|lab, home_dept, windows[{days,start,end,applies_to}]}; empty windows = open all week (solver/windows.py allows()).
- ChangeRequest {id, teacher, proposed_day/start/duration/room nullable, reason, status} (solver-side payloads add allow_day_move default false for same-day-only waivers — solver/repair.py, not a DB column).
- Solver.solve(request) -> {assignments[], conflicts[], score}; engine entry solver/engine.py solve_current() defaults heuristic (docs/s11_upgrade_spec.md §7 NO-FLIP).
- Ingest.extract(file) -> {rows[], confidence, flags[]} (AGENTS.md; ai/ lane, never writes timetable directly).
- Merge capacity: combined_strength + 10% buffer must fit room (solver/types.py CAPACITY_BUFFER_PERCENT; AGENTS.md domain rules).

## CSV formats (headers byte-exact; files read as UTF-8 with utf-8-sig BOM handling)

- Rooms header (scheduler/management/commands/import_rooms.py HEADER): room_id,erp_id,capacity,type,home_dept,windows
- Rooms example: R101,,60,theory,CSE,OFFICIAL:cse Mon 09:00-12:00|Wed 09:00-12:00
- Sessions header (scheduler/management/commands/import_sessions.py HEADER): session_id,course,duration_min,teacher,section_ids,combined_strength,is_merged,required_room_type,windows_group
- Sessions example: S101,CS101,90,Anita Rao,SEC1;SEC2,60,false,theory,MOCK:freshers
- ERP-backfill header (scheduler/management/commands/erp_backfill.py HEADER): entity,code,erp_id
- ERP-backfill example: room,R101,ERP-R101
- Casing (import_rooms.py validate_row; import_sessions.py validate_row): type and required_room_type lowercase theory/lab only (uppercase rejected); is_merged true/false (checked case-insensitively, stored bool); windows_group empty or verbatim MOCK:/OFFICIAL: prefix (uppercase-sensitive); section_ids codes joined with ;.
- Sections auto-created by code on --confirm only, defaults --semester import --department import (scheduler/management/commands/import_sessions.py handle()); teachers stay Session strings, no Teacher model (AGENTS.md P15).
- Export CSV shape for shadow diffs (export/build.py to_csv; docs/shadow_report.md): session,day,start,end,room,version (day Mon..Sun or 0-6, times HH:MM).

## Windows label semantics (solver/windows.py; import_rooms.py parse_windows; scheduler/views_ui.py labelled())

- MOCK: = prefill fixtures only (freshers 11:00-14:00, seniors 14:30-17:30 per AGENTS.md); never treat as official; solver flags conflicts derived from them.
- OFFICIAL: = human-collected timings via editor or import (docs/runbook.md step 4); runtime-editable data, never hardcoded times.
- Import requires a verbatim MOCK:/OFFICIAL: label as first token (never assumed) for every room that has windows; a theory room may leave the cell empty (open all week), a lab may not; editor coerces unlabeled input to MOCK: (scheduler/views_ui.py labelled()).
- group_of() strips MOCK:/OFFICIAL: (case-insensitive) and lowercases: group identity ignores provenance; allows() matches on the stripped group (solver/windows.py).
- is_mock() is MOCK-only: OFFICIAL: windows never count as mock (solver/windows.py; AGENTS.md P16b).

## Flag-reason convention (scheduler/views_ui.py FLAG_REASONS + request_create)

- Reasons closed set: wrong_room, too_early, clash_suspect, other (FLAG_REASONS).
- Stored reason string: `{session} [{kind}]: {comment}` (session omitted when empty; `: comment` appended only when comment non-empty).
- Validation (_request_errors): teacher required; day 0-6; start HH:MM; duration optional positive number; reason must be one of the 4.
- POST-only create => ChangeRequest status pending (queued); placements never edited by flags (teacher zero-edit, AGENTS.md).

## Import guards (import_rooms.py + import_sessions.py handle(); docs/runbook.md steps 10-14)

- Dry-run default: report OK/REJECT per row, zero writes; --confirm writes validated rows only (apply path re-validates too).
- Published-guard: refuses when any published version exists unless --allow-published (both imports).
- erp_backfill has NO published-guard by design: erp_id is identity-only, never a solve input (scheduler/management/commands/erp_backfill.py help).
- Backup reminder printed on every run: dump DB first (e.g. sqlite3 db.sqlite3 .dump > *_backup.sql).
- Hermetic rehearsal: throwaway TERM + prefixed codes (e.g. rehearsal-p18 + REH-); publish supersedes per-term only so live published is never archived (docs/runbook.md step 13; scheduler/models_version.py).

## Reject-reason glossary (families only; exact strings live in code)

- Rooms => scheduler/management/commands/import_rooms.py validate_row/parse_windows: bad header; room_id format; capacity; type; home_dept; windows label/syntax/day/grid/order.
- Sessions => scheduler/management/commands/import_sessions.py validate_row: bad header; session_id/course/teacher; duration grid; section_ids; strength; is_merged; required_room_type; windows_group prefix.
- ERP => scheduler/management/commands/erp_backfill.py handle(): bad header; bad entity (room/session only); duplicate row (first wins); blank erp_id (never clears); unknown code.
- UI import mirrors the same validators with clean messages (scheduler/views_ui.py _validate_import/import_apply); published-guard refusal surfaces as message, never 500.

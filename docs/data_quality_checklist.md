# Data-quality checklist — what "importable" means (P22 closes Phase 1)

> Run top-to-bottom before every import; post-checks after publish/export. Rule owners: docs/data_dictionary.md.

## Pre-import (admin runs these)

- [ ] Headers byte-exact (rooms/sessions/erp CSVs match HEADER; no extra columns/whitespace). (import_rooms.py / import_sessions.py / erp_backfill.py)
- [ ] File is UTF-8 (BOM tolerated via utf-8-sig); one row per record, no merged cells. (all three commands open with utf-8-sig)
- [ ] Room type / required_room_type lowercase theory/lab only (empty allowed only for required_room_type). (import_rooms.py / import_sessions.py validate_row)
- [ ] Every non-empty windows cell starts with a verbatim MOCK: or OFFICIAL: label (never assumed); only theory rooms may leave it empty. (import_rooms.py parse_windows)
- [ ] All window times on the 08:00-18:00 30-min grid, end > start, known day names. (import_rooms.py; solver/grid.py)
- [ ] Session durations 60-180 on the 30-min grid; is_merged true/false; section_ids >= 1 code (; separated). (import_sessions.py validate_row)
- [ ] New section codes will be auto-created on --confirm with the intended --semester/--department (defaults import/import). (import_sessions.py handle())
- [ ] erp coverage checked via erp_backfill report (default mode, zero writes); backfill CSV is entity,code,erp_id with no blanks/dups. (erp_backfill.py)
- [ ] Dry-run shows zero REJECTs (re-run until clean; first failure wins per row). (import_rooms.py / import_sessions.py)
- [ ] DB backup dumped before --confirm (rooms/sessions_backup.sql). (both imports print the reminder)
- [ ] Rehearsals use a throwaway TERM + prefixed codes (never the live term). (docs/runbook.md step 13)

## Post-import (after --confirm, publish, export)

- [ ] Row counts match (ok counts == DB deltas; rejected rows skipped, never half-written). (both imports; AuditLog audit)
- [ ] OFFICIAL: labels visible where real timings were collected (no silent MOCK: leftovers). (docs/runbook.md step 4; scheduler/views_ui.py)
- [ ] Solve conflicts reviewed before publish (solver output over manual per shadow report). (docs/shadow_report.md)
- [ ] CSV rows match the stored Assignment snapshot (counts == placed; ICS one weekly VEVENT per row). (scheduler/models_assignments.py; docs/runbook.md step 12)
- [ ] Seed published version still published and byte-identical after hermetic rehearsals. (docs/runbook.md step 14)

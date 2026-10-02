# Pilot runbook (A0-stamped 2026-09-29 from A5 S8 draft)

1. Install: `pip install -r requirements.txt`; verify: `python manage.py check`.
2. Migrate + seed MOCK fixtures: `python manage.py migrate && python manage.py seed_mock`; confirm MOCK labels visible in window editor.
3. Solve one department/week (`/export/` CSV download runs the live solver); review conflicts before publish.
4. Collect official lab timings; replace MOCK windows via rule editor (labels must read OFFICIAL:).
5. Train Admin/HR on draft->published->archived; teachers use the request flow (proposed time/room + auto clash note).
6. Verify: `pytest tests_e2e/ solver/ ai/ scheduler/ -q` green; go/no-go boxes in `docs/go_nogo_checklist.md` ticked.
7. Escalation: stuck twice -> stub + S11 backlog; poisoned context -> fresh session with contracts only.
8. Disruption repair: open `/reschedule/` (needs a published version) -> pick kind/room/day -> Preview shows "N of M blocks changed" with from->to reasons -> Apply stores a NEW draft (published rows never change) -> review and publish it; publishing archives the previous version and keeps the repaired rows byte-identical.
9. Verify repair: `pytest tests_e2e/test_reschedule_flow.py -q` green (covered by `pytest tests_e2e/ -q`).
10. Dept-week rehearsal (pilot-shaped): put real room rows in rooms.csv (`room_id,erp_id,capacity,type,home_dept,windows` with OFFICIAL: labels) and session rows in sessions.csv (header per `import_sessions --help`); dry-run both commands first.
11. Confirm: `import_rooms rooms.csv --confirm --allow-published`, then `import_sessions sessions.csv --confirm --allow-published --semester <TERM> --department <DEPT>`; create the TERM/DEPT draft and publish it from `/publish/`.
12. Export from the published snapshot via `/export/` (CSV + ICS): every CSV row must match a stored assignment, ICS must carry one weekly-recurring VEVENT per row, counts == placed.
13. Hermeticity: rehearse under a throwaway TERM + prefixed codes — publish supersedes per-term only (unique_published_per_term), so the live published version is never archived.
14. Automated proof: `pytest tests_e2e/test_rehearsal_week.py -q` (run twice for re-runnability); cleanup deletes only rehearsal rows and re-asserts the seed published version still published.
15. Solver bench (measure-only): `pytest tests_e2e/test_bench_harness.py -q` solves each gen size + frozen sample once and overwrites `bench/bench-latest.json` (one row per case: sessions/rooms/placed/conflicts/score/wall_s), appending one line per run to `bench/bench-history.jsonl`; CI uploads the latest as the `bench-latest` artifact. Read it as deltas between runs — no thresholds are asserted; large needs `SCHED_MATRIX_LARGE=1` (~25s).
16. Audit retention (operator, Django shell — no command ships; deletion is manual, boundary inclusive `at <= cutoff`):
    `python manage.py shell -c "from export.audit_retention import retention_cutoff, select_for_delete; from scheduler.models_audit import AuditLog; select_for_delete(AuditLog.objects.all(), retention_cutoff(365)).delete()"`
    Audit viewer: Django admin lists AuditLog (filter by actor/entity/date there); portable view is `export.audit_export.to_csv(rows)` → actor,action,entity,entity_id,ip,created_at (accepts ORM or dict rows).
17. Backups: SQLite hot-copy + restore drill — see `docs/backups.md` (backups live OUTSIDE the repo; pg_dump only post-trigger per `docs/postgres_trigger.md`).

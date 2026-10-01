# Pilot runbook (A0-stamped 2026-09-29 from A5 S8 draft)

1. Install: `pip install -r requirements.txt`; verify: `python manage.py check`.
2. Migrate + seed MOCK fixtures: `python manage.py migrate && python manage.py seed_mock`; confirm MOCK labels visible in window editor.
3. Solve one department/week (`/export/` CSV download runs the live solver); review conflicts before publish.
4. Collect official lab timings; replace MOCK windows via rule editor (labels must read OFFICIAL:).
5. Train Admin/HR on draft->published->archived; teachers use the request flow (proposed time/room + auto clash note).
6. Verify: `pytest solver ai tests_e2e -q` green; go/no-go boxes in `docs/go_nogo_checklist.md` ticked.
7. Escalation: stuck twice -> stub + S11 backlog; poisoned context -> fresh session with contracts only.

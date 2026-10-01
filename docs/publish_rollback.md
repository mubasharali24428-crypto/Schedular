# A5 S7 — publish / rollback (draft -> published -> archived)

1. Freeze draft: run `pytest tests_e2e/ -q` green + tick ui_checklist.
2. Publish: flip TimetableVersion state draft->published (Admin/HR only).
3. ERP reads published only (later integration; no live dependency now).
4. Rollback: re-activate prior published version; archive the bad one.
5. Never edit published in place; always new draft -> publish cycle.

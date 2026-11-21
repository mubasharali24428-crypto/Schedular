# Verification — 25 October 2026

- Django system check: passed.
- Migration drift: no changes detected.
- Ruff across scheduler, solver, ai, export, config, and tests_e2e: passed.
- Focused suite: 132 passed (assistant, scheduling power tools, department authorization, DOM smoke, legacy AI error envelope, AI integration).
- Assistant suite after adding the bounded-context regression: 11 passed.
- Broad isolated regression suite (`-m 'not slow'`): 1,698 passed, 10 skipped, 100 deselected; one repository-hygiene check failed because the isolated copy intentionally has no `.git`. This copy-only metadata failure was resolved by verifying in the active Git repository.
- Real Chromium checks: 360, 768, 1024, and 1440 pixel widths; no page overflow; navigation search and empty state; starter prompt; theme persistence; mobile focus trap, Escape, expanded state, and focus restoration. No JavaScript page errors.
- Advanced-tool browser checks: list, numeric, and boolean arguments preserved; invalid JSON rejected; result containing an HTML event handler stays text and does not execute. HTTP response mocked to avoid changing timetable data.
- AI provider responses were mocked; no paid provider integration claim.
- The first restricted broad run was stopped after operational-drill failures. The subsequent isolated run used the correct Python PATH and process permissions and produced the results above. No production service/database was used.

The 100 slow tests and PostgreSQL-only concurrency/restore scenarios are outside this UI verification. No deployment was performed.

## Applied-project result

`PATH=<isolated-env>/bin:$PATH python -m pytest -q -m "not slow" --disable-warnings --tb=short` in `/Users/user/scheduler`:

```text
1700 passed, 10 skipped, 100 deselected in 144.81s (0:02:24)
```

Final active-project Django check, migration-drift check, Ruff, and whitespace checks passed. Existing uncommitted work was preserved; replaced originals are in `/Users/user/scheduler-backups/pre-ui-2026-10-25`.

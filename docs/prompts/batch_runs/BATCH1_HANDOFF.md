# Batch 1 handoff — executor: Claude Opus 5.5 · verifier: Cursor Composer

Branch: `r0-secure-baseline` (local commits only, nothing pushed). Base: `5b726cb`.

## Assumptions
- JSON `/metrics/` stays anonymous for scrapers; the HTML page is a new route `/metrics/html/`.
- The public student page reuses the existing signed `student:` widget token (same signer, TTL,
  revocation) — no new token scheme, no new model, no migration.
- The term editor already created/updated terms and added/deleted meetings, exceptions and events
  (S8). The B1-3 gap was editing an existing meeting; an exception edit stays delete + re-add.
- `export/build.py` bytes are frozen (P55/P62), so the Excel-safe file is a new route that
  rewrites the frozen CSV cell by cell.

## Commits
| Hash | Message |
|---|---|
| 56c1342 | Add a writer-only HTML view of the metrics probes (B1-1) |
| fb54790 | Add a sessionless student timetable behind the signed widget token (B1-2) |
| c78351f | Edit a recurring meeting in place from the term editor (B1-3) |
| 49b3b01 | Offer an Excel-safe companion of the CSV export (B1-4) |
| (docs commit, see `git log -1`) | Record Batch 1 in the changelog, handoff and AGENTS.md (B1-5) |

A0 override (diff budget): fb54790 is 175 lines and c78351f 123 lines — over 100 because each carries its
own tests (~70 / ~45 lines) and template; split would separate a route from its pins.

## Files touched
export/formats.py · scheduler/models_feed.py · scheduler/security.py · scheduler/services.py ·
scheduler/views_student.py · scheduler/views_ui.py · scheduler/views_ui_urls.py ·
scheduler/widget_tokens.py · templates/export.html · templates/metrics.html (new) ·
templates/student_public.html (new) · templates/student_share.html · templates/term_editor.html ·
tests_e2e/test_export_excel_safe.py (new) · tests_e2e/test_metrics_page.py (new) ·
tests_e2e/test_student_public.py (new) · tests_e2e/test_term_editor.py · CHANGELOG.md · AGENTS.md ·
this file.

## Deliverables
- **B1-1** `/metrics/html/` → `views_ui.metrics_page`: anonymous 302 to login, teacher 403, writer 200;
  calls `health.metrics` + `health.db_size_estimate` directly.
- **B1-2** `/share/<token>/` → `views_student.student_public`: token resolved by
  `widget_tokens.resolve` (split out of `feed_for`); bad/forged/expired/revoked/teacher token → 404;
  no integer id in the URL; page = day/time/course/room only (no name, roll, ERP id, teacher);
  `Cache-Control: private, no-store`, `X-Robots-Tag: noindex`, breadcrumbs suppressed. `/share/`
  added to `SecurityMiddleware.EXEMPT_PREFIXES`; `models_feed.extract_token` recognises the URL so
  `/settings/feeds/` can revoke it. Writers see the link on `/students/<id>/share/`.
- **B1-3** `POST /schedule/edit/meeting/<pk>/save/` → `views_ui.meeting_update` →
  `services.update_meeting` (create/update share `_meeting_fields`). `@require_write_role`;
  inline `<details>` edit form inside the existing `.table-scroll`, CSRF token, `can_write`-gated.
- **B1-4** `/export/csv/excel-safe/` → `views_ui.export_csv_excel_safe` wraps `export_csv`
  (same rows, scope, audit) and applies `export.formats.excel_safe_csv` (uses `enhanced._csv_safe`:
  `= + - @ \t \r` prefixed with `'`). Button added beside "Export CSV".
- **B1-5** CHANGELOG entry, 5-line AGENTS.md handoff; `tests_e2e/test_docs_pins.py` green.

## Named verify (run from repo root, `SCHED_PYTHON=/Users/user/1/bin/python3`)
```
$ $SCHED_PYTHON manage.py check ; makemigrations --check --dry-run ; git diff --check ; ruff check .
System check identified no issues (0 silenced).
exit 0
No changes detected
exit 0
diff-check exit 0
All checks passed!
ruff exit 0

$ scripts/test_fast.sh
2159 passed, 10 skipped, 100 deselected in 215.65s (0:03:35)
exit 0

$ pytest tests_e2e/test_docs_pins.py scheduler/test_feed_revocation.py -q
11 passed in 1.64s

$ pytest tests_e2e/test_metrics_page.py tests_e2e/test_student_public.py tests_e2e/test_term_editor.py tests_e2e/test_export_excel_safe.py -q
30 passed in 5.24s
```
Note: an earlier fast-gate run (2158 passed, 1 failed) failed only `test_docs_pins` because the
CHANGELOG cited this file before it existed; the run above is after this file was written.

## Risks
- `/share/` is a new unauthenticated surface. The TimestampSigner token is signed, not encrypted:
  the roll number is readable inside the URL (pre-existing for `/widget/`). The rendered page
  does not repeat it.
- The public link lives for `SCHED_ICS_TTL_SECONDS` (default one year) unless revoked;
  only a superuser can revoke a widget/student link (existing rule).
- Excel-safe file prefixes leading `-`, so a negative number would become text; no current CSV column holds one.

## Contract drift: none
Frozen Session/Room/ChangeRequest, `Solver.solve()`, engine default (heuristic), `export/build.py`
bytes, migrations: all untouched. No new dependency.

## For the verifier (Cursor)
```bash
git log --oneline 5b726cb..HEAD
pytest tests_e2e/test_docs_pins.py scheduler/test_feed_revocation.py -q
pytest tests_e2e/test_metrics_page.py tests_e2e/test_student_public.py tests_e2e/test_term_editor.py tests_e2e/test_export_excel_safe.py -q
```

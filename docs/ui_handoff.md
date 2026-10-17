# UI handoff (dedicated UI-polish agent) — updated after S8/S9

> Read first: `docs/ui_checklist.md` (ticked evidence), `docs/ui_overhaul_plan.md`
> (A–F program), `docs/accessibility` notes in `docs/ui_checklist.md`. This file only
> lists what the polish pass should touch, what is frozen, and how to verify.
> S9 changed exactly one thing here: `.table-scroll` wrappers on the three
> `/schedule/edit/` tables (P83 pattern) — no styling or semantics were altered.

## Frozen — do not change these while polishing

- Write-control gating: templates hide forms behind `{% if can_write %}` and the
  middleware is the boundary; tests pin both (`tests_e2e/test_term_editor.py`,
  `tests_e2e/test_ui_routes.py`, `tests_e2e/test_security_alignment.py`).
- Route names in `scheduler/views_ui_urls.py` (`ui:` namespace) — nav active-state
  checks use `request.resolver_match.view_name`; renaming routes breaks them.
- Data-table pattern: `<div class="table-scroll"><table class="table">` (P83) —
  keep new tables inside a wrapper (`.table-scroll > .table { min-width: 560px; }`).
- MOCK labels (`badge-mock`, "MOCK — EDITABLE") — required honesty affordances, not decoration.
- Icons: stroke SVG partials (`partials/icon.html`); no emoji anywhere (U1).
- `hx-post` forms carry CSRF via the `hx-headers` on `<body>`; DOM smoke pins this.

## Screens inventory (all covered by route tests today)

- Nav sidebar (base.html): Dashboard, Sections, Rooms, Sessions, Teachers, Windows,
  Requests, My timetable, Week grid, Term schedule, + writer-only Reschedule / Import /
  Publish / Export, + AI keys, Notifications.
- Bottom nav (mobile): Dashboard, Sessions, Grid, Requests, + writer-only Publish, Export.
- Non-nav pages: `/schedule/` (term schedule; + CSV/ICS links), `/schedule/edit/`
  (+ `/schedule/<code>/edit/`) term editor, `/publish/`, `/disruptions/`,
  `/section/<id>/` timeline, `/students/` list + share/timetable, `/login/`, `/setup/` wizard.

## Known open items (for taste/UX passes — none are bugs)

- Dark-mode screenshot review was never done as a full pass (U5 parked on owner taste).
- Contrast check is a human browser check at pilot (`docs/ui_checklist.md`).
- Touch-target sizing on real devices — human check (P83 noted).
- Term editor: day-of-week checkboxes are inline labels (accessible, but a compact
  day-picker could be nicer); the moved-exception form shows all fields at once
  (progressive disclosure candidate).
- Term schedule Occurrences table: dense on 360px; consider a stacked-card variant.
- No loading affordance on plain-POST actions (HTMX spinner covers hx-* only).

## Data states to review each screen against

- Empty DB: `python manage.py migrate` only (dashboards show zeros / empty cards).
- MOCK main fixture: `python manage.py seed_fall_2026` (144 occurrences, 1 exception,
  1 event, 0 conflicts).
- Conflict state: `python manage.py seed_fall_2026 --dataset conflict` (room +
  instructor + student clash + capacity warning) — useful for badge/overflow stress.
- Classic demo: `python manage.py seed_mock` (rooms/sessions/published version).

## Acceptance checks after any polish diff

```sh
pytest tests_e2e/test_ui_routes.py tests_e2e/test_dom_smoke.py \
       tests_e2e/test_term_editor.py tests_e2e/test_term_schedule_ui.py -q
python manage.py check
```

Plus one manual screenshot pass at 1280×800 and 360px on the touched screens
(previous passes regenerated PNGs headlessly; `docs/deploy_staging.md` §2 bring-up
runs the server on 127.0.0.1:8001).

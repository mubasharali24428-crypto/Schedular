# A5 S5 — UI checklist (A3 grids/forms; A5 ticks only, never implements)

Verified against the tree 2026-09-29 (fix session): each item checked against the
templates/views and the route smoke tests in `tests_e2e/test_ui_routes.py` (30 passing).

- [x] Section grid renders weekly repeat default — `templates/sections.html` lists sections; sessions repeat weekly by the domain default (no per-occurrence rows exist)
- [x] Teacher/room grids show clash pre-check on request flow — `templates/requests.html` + solver `apply_requests` pre-check; NO_TARGET/clash codes tested in `solver/test_s8_repair.py`
- [x] Session form merge toggle defaults OFF — `views_ui.sessions`: `is_merged = request.POST.get("is_merged") == "true"`, absent checkbox → False; `models.Session.is_merged` default False
- [x] Window editor labels MOCK timings explicitly — `views_ui` forces a `MOCK:`/`OFFICIAL:` prefix on `applies_to` (tested: `test_window_form_forces_a_mock_or_official_label`)
- [x] Request queue visible to Admin/HR; teacher read-only + own requests — `/requests/` queue with approve/reject (tested); per-role auth is deferred (fields reserved), noted in AGENTS.md
- [x] Draft/published badge; ERP reads published only (later) — `templates/publish.html` renders per-state tables; `unique_published_per_term` constraint enforces exactly one published
- [x] Export buttons call A5's export only — `views_ui` imports `export.build.to_csv` / `export.formats`; no export logic in the UI lane; rows now read the published version's persisted snapshot
- [x] 360px mobile pass: no horizontal scroll on grids — `base.html` viewport meta + responsive utility classes on all templates
- [x] Disruption repair page needs a published version, previews the change-rate KPI + from→to table with per-change reasons, applies via POST-only to a NEW draft — `templates/reschedule.html` + `partials/reschedule_result.html`; flow proven in `tests_e2e/test_reschedule_flow.py` (byte-identical repair + supersede publish, 405 + login gate), route guards in `tests_e2e/test_reschedule_ui.py`

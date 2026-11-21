# UI/backend audit — 2026-10-26 (run against a realistic dataset)

Scope: the whole app shell, walked page by page against a **448-session / 91-room /
79-section / 24-teacher** dataset instead of the 20-row fixtures previous reviews used.
Scale is the point: several defects below are invisible until the data is real-sized.

Method: a scripted login + GET of every route (`/tmp/probe_pages.py`, throwaway
superuser created and deleted, nothing published), one read-only template/view audit
pass, and each finding verified in the code before it was fixed or filed.
Page sizes and query counts are measured, not inferred.

## Fixed in this session (each pinned by a test)

| # | defect | evidence | fix | test |
|---|--------|----------|-----|------|
| 1 | Rooms / Sections / Windows **add forms could never write** — inputs had `aria-label` but no `name`, so `request.POST.get("code")` was always empty | `templates/rooms.html:19-34`, `sections.html:18-28`, `windows.html:18-38` vs the field names in `views_ui.py` | every field given `name=` + `id`/`for` | `tests_e2e/test_add_forms_write.py` (submits the *rendered* names; a dict-based POST cannot catch this) |
| 2 | A write response returned the **grid wrapper inside the wrapper** (`#rooms-grid` nesting a second `#rooms-grid`) and swapped the add form away | `views_ui.py` returned `partials/*_grid.html` to a control targeting `#*_grid` with `outerHTML` | new `partials/{rooms,sections,windows,sessions}_rows.html` (table + OOB flashes, no wrapper); all those controls now `innerHTML` | same file, asserts the wrapper id is absent from a write response |
| 3 | **"Export Enhanced PDF" was dead** — `export.html` opened `{% block extra_js %}`, which `base.html` does not define, so the function was never emitted and the button threw `ReferenceError` | `templates/base.html:210` defines `extra_scripts` only | block renamed | existing export route tests + the page probe |
| 4 | `/skills/` rendered **6.5 MB** for one page: a full `<form>` + CSRF token per course x teacher cell (~10k cells) | probe: `200 6554703B /skills/` | summary grid + HTMX per-teacher editor (`/skills/<teacher>/`); one form per teacher | `tests_e2e/test_skills_page_size.py` — now **70 KB**, and pins the grant/revoke semantics |
| 5 | Windows table showed `{{ w.room_id }}` (a numeric FK pk) and `{{ w.days }}` (raw `[0, 2, 4]`) | `partials/windows_table.html:16-17` | `w.room.code` + a `day_labels` filter | probe renders `CSE…`/`Mon, Wed, Fri` |
| 6 | Sessions table had a **permanently dead "Room" column** — `Session` has no room field, so all 448 rows showed "—" | `partials/sessions_table.html:19` vs `models.py:37-57` | column removed; header/empty state adjusted | `/sessions/` probe |
| 7 | Latent 500: `sections_table.html` reverse()'d `ui:section_delete` for rows whose `id` is `None` (unmapped section codes) | `views_ui.py:182` appends `"id": None` rows | `{% if can_write and s.id %}` | filed; fires on the next import that references an unknown code |
| 8 | Rooms grid fired **one COUNT query per room, twice per load** (page + `hx-get` load fragment) | `partials/rooms_table.html:31` with a bare `Room.objects.all()` | `_room_rows()` annotates `n_windows`; template uses it | probe + `test_fast.sh` |
| 9 | `open_slots()` looped `Room.objects.all()` and hit `window_rows` per room on the dashboard | `views_ui.py:586-589` | `prefetch_related("window_rows")` | dashboard tests |
| 10 | `.sr-only` did not exist in CSS, tables had no captions, `th` had no `scope` outside the settings pages | grep: zero `caption`, zero `.sr-only` | captions/`scope` on the four big partials + the class added | probe |
| 11 | Empty-state copy said "…mock data above" on tables that are empty (nothing is above) | three partials | reworded to say what to do | — |

## Filed, not fixed (with the reason)

- **`/sessions/` was uncapped at 448 rows, `/publish/` placements and `/students/` too.**
  **FIXED after this doc was first written:** `views_ui.paginate()` + a shared
  `partials/pager.html` (50/page). `/sessions/` went 181 KB -> 45 KB and pages by HTMX
  swap into `#sessions-grid`; `/publish/` and `/students/` page by plain links; the
  dashboard fragment deliberately stays whole because it has no pager target.
  Pinned by `tests_e2e/test_list_pagination.py`.
- **Exported artifacts carry no MOCK provenance — deliberately not changed.** The audit
  ask was to put the label inside CSV/ICS/PDF. That is an existing A0 decision, not an
  oversight: `tests_e2e/test_mock_disclaimers.py::
  test_export_bytes_stay_machine_clean_by_design` (P62) freezes `export/*.py` to carry no
  provenance literals, because a CSV comment line breaks parsers and the P55 shapes are
  pinned. I started that way, hit the pin, and reverted. Provenance now goes to the two
  surfaces a **human** reads — the printed card (`/print/card/`) and the digest email
  body — while attachments and downloads keep their exact machine bytes.
  Pinned both ways by `tests_e2e/test_export_provenance.py`. **If you want the label in
  the files themselves, that is an A0 contract change (a `PROVENANCE` column or a
  companion `.txt` per export), not a drive-by edit** — say the word and I will spec it.
- **`/metrics/` and `/metrics/db_size/` answer with raw JSON** and no HTML surface.
  They are monitoring endpoints, so the JSON is arguably right — the question for the
  owner is whether an operator page is wanted before pilot.
- **`/settings/profile/` answered a bare empty `405` on GET** — **FIXED as a page, not a
  redirect.** `test_settings_hub.py::test_get_cannot_mutate_profile` pins the 405 status, so
  the method contract stays; `templates/method_not_allowed.html` now renders the shell with a
  route home. (A redirect was tried first and reverted when that pin failed — the pin was
  right, the empty body was the defect.)
- **`windows.html` always stamped "MOCK — EDITABLE"** — **FIXED:** rows now show an
  OFFICIAL/MOCK badge from `is_official`/`source`, and the header counts them
  (`1 official · 1 mock`). Pinned by `tests_e2e/test_live_picker_options.py`.
- **`/audit/` runs `verify_chain()` over every audit row on each page view.** Measured
  2026-10-30, not assumed: 40 ms for 6,672 rows, with the rest of the page's queries at 8 ms —
  so the filed "poor cost" does not hold at this scale, and the 200k ceiling
  (`AUDIT_CHAIN_VERIFY_MAX_ROWS`) already covers the pathological case. **No cache added on
  purpose:** a verdict cached on (row count, newest pk) would miss an in-place edit of an old
  row, which is exactly the tampering this check exists to surface. Revisit only when a
  measured page time crosses the 500 ms latency gate in `docs/audit_roadmap_2026-10-13.md`.
- Minor — **all FIXED in follow-up 3:** dropped client-side filter state after
  approve/reject, `llm_keys.html` without `.table-scroll`, theory-vs-lab blocks carried by
  colour only (now a `lab` badge + aria-label), `student_timetable.html` "Total Hours"
  printing a course count (now real scheduled minutes), `availability.html` printing
  `0 · Monday`. The skills ✓/— glyphs stopped existing — that grid became the per-teacher
  editor. Still open as a UX decision: search pickers for the session `<select>`s on
  `exams`/`term_editor`.
- **`export.html` / `advanced_ai_scheduling.html` hardcoded semesters and departments** —
  **FIXED:** `views_ui.list_filter_options()` feeds both from `TimetableVersion` + `Term` +
  `Section` + `Room.home_dept`. The 448-option `<select>`s on `exams`/`term_editor` remain —
  those genuinely need all sessions and want a search picker, which is a UX decision.

## Deliberately untouched

Solver, engine choice (heuristic remains the default; ISSUE-9 trigger unfired), models
and migrations (none added), the frozen contracts, and the human-gated pilot items.

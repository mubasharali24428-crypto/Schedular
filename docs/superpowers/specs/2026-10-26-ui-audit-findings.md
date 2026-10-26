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

- **`/sessions/` renders all 448 rows, uncapped.** Pagination exists in this app
  (`/assistant/?archived=1`, audit) so the pattern is known; this is a view change
  plus a partial change and deserves its own session, not a drive-by.
- **`/metrics/` and `/metrics/db_size/` answer with raw JSON** and no HTML surface.
  They are monitoring endpoints, so the JSON is arguably right — the question for the
  owner is whether an operator page is wanted before pilot.
- **`/settings/profile/` answers `405` on GET.** The card lives on `/settings/`; the
  endpoint is POST-only. A 405 page (or a redirect back to `/settings/`) is nicer than
  a bare empty 405, but that is an error-handling decision, not a bug.
- **`/publish/` "Published placements" is uncapped** (19 rows today because the
  published snapshot has 19 assignments — `scheduler_assignment` holds 1,022). This
  becomes finding-4-sized the moment the realistic dataset is published. Fix with the
  same slice-or-paginate choice as `/sessions/`.
- **`/students/` is uncapped** (2 rows today) and is the same defect the enrollment
  importer will expose. Paginate before that import lands.
- **Exports carry no MOCK provenance.** `export/formats.py`, `export/enhanced.py`,
  `export/build.py` contain no `MOCK` string, and `print_card.html` does not extend
  `base.html`, so a printed or downloaded timetable looks official. AGENTS.md requires
  provenance to be visible — but the wording of a student-facing artifact is a product
  decision for the owner, so it is filed with a recommendation, not silently changed.
- **`export.html` and `advanced_ai_scheduling.html` hardcode semesters** ("Fall 2024 /
  Spring 2025 / Fall 2025") while the real term is `fall-2026`; the view treats them as
  free labels, so a stale choice silently changes nothing. Should read live `Term`s.
- **`windows.html` always stamps "MOCK — EDITABLE"** regardless of the per-row
  `is_official`/`source` columns the DB already tracks — honest today (0 official rows),
  wrong on the first OFFICIAL import.
- **`/audit/` runs `verify_chain()` over every audit row (6,612) on each page view.**
  Correct output, poor cost; belongs with the retention job work.
- Minor: dropped client-side filter state after approve/reject (`requests.html`),
  `llm_keys.html` table without `.table-scroll`, ✓/— glyphs without `aria-label`,
  theory-vs-lab blocks distinguished by colour only, `student_timetable.html`
  "Total Hours" printing a course count, 448-option `<select>`s on `exams`/`term_editor`.

## Deliberately untouched

Solver, engine choice (heuristic remains the default; ISSUE-9 trigger unfired), models
and migrations (none added), the frozen contracts, and the human-gated pilot items.

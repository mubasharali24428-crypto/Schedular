# Design review — Faculty Scheduler (2026-10-26)

**Target:** the whole app shell. Every named `ui:` route probed as an admin against the
real dataset (306 sessions / 91 rooms / 106 windows / 6652 audit rows), then each template
behind the findings read directly. Measurements are from that probe, not estimates.

**Mode:** auto walk (no Brief/Flow chain context in the repository), 10 categories.

## Summary

| Severity | Count |
|---|---|
| Blocker | 3 |
| Major | 3 |
| Minor | 4 |
| Categories with no finding | 5 (flow continuity, edge states, responsive, accessibility, brief consistency) |

All blockers and majors below were fixed in the same session; each has a regression test in
`tests_e2e/test_ui_ux_upgrade.py` or the file named in its row.

## Findings

### Blockers

1. **Session pickers embedded the whole catalogue** *(components)*
   `templates/term_editor.html`, `templates/exams.html` — `/schedule/edit/` weighed 110 KB and
   `/exams/` 68 KB because each form rendered all 448 sessions as `<option>`s. Fixed: a
   searchable `<input list>` with a `<datalist>` filled on first focus from the new
   department-scoped `/sessions/options/`. Pages are now 63 KB and 30 KB; the option payload
   is fetched once, 30 KB.

2. **Destructive actions had no confirmation** *(feedback)*
   The four row-delete buttons (session, section, room, window) fired immediately. Fixed with
   `hx-confirm` naming the row and the consequence.

3. **Sidebar offered a page the role gate refuses** *(ia)*
   "Audit log" rendered for every write role while `/audit/` is admin-only (M-5). Fixed: the
   link now renders only for `current_role == 'admin'`.

### Major

4. **Disruption history was institution-wide and unpaged** *(ia)*
   `/_disruptions/` showed whichever faculty published last, 104 KB. Fixed: the version is
   resolved through the caller's department (same rule as the repair page) and the table pages
   at 50.

5. **`/sessions/partial/` returned the entire catalogue** *(visual hierarchy)*
   147 KB at 448 sessions, left over from when the dashboard embedded it. The dashboard shows
   five rows and links to `/sessions/`; the fragment is now an ordinary paged list.

6. **Raw exception text reached the screen** *(copy)*
   A failed re-solve printed the exception's text into the draft grid. Fixed: curated
   `ContractError` messages stay; anything else reads "the solve failed — the error was
   recorded for the administrator" and the detail goes to the audit log.

### Minor

7. **Section delete confirmation said "Delete section ?"** *(copy)* — the row dict key is
   `name`, not `code`. Found by checking the rendered page rather than the template.
8. **Two nav items active at once** on `/settings/people/` *(ia)*.
9. **Room pickers listed bare codes** in the term editor; now `code — name` when the room has a
   distinct display name *(copy)*.
10. **`/shadow/` paid the OR-Tools import on a plain GET** *(feedback)*; the engines are
    imported only in the POST branch now.

## What passed

- **Flow continuity:** every probed route has an entry point in the sidebar, the mobile bottom
  nav or a page-level link; POST-only actions answer 405 on GET rather than half-doing anything.
- **Edge states:** every table has an empty state with a next step; `attention` cards cover
  "nothing published", "draft newer than published", "lab timings still MOCK", "no department".
- **Responsive:** 6 media queries, a mobile topbar + bottom nav, `.table-scroll` on all wide
  tables, a 360 px pass already shipped (A3 S10).
- **Accessibility basics:** skip link, `aria-current` on nav, captions and `th scope` on the big
  tables, `.sr-only`, `aria-label` on icon buttons, keyboard focus trap in the mobile drawer.
  (A full WCAG audit is the `access` skill's job, not this one.)
- **Feedback:** a global HTMX pending spinner exists (`#hx-spinner`), buttons dim while their
  own request is in flight, and every write re-renders the fragment it changed.

## Accepted, not changed

- **24 nav links.** The count exceeds the usual ≤7 rule, but they are grouped into five sections
  and filtered by a live "Find a page" box; collapsing them further would hide daily pages.
- **`/metrics/` is JSON-only.** Monitoring endpoints; an operator HTML page is a product
  decision, not a design defect.
- **Rooms (91) and windows (106) are unpaged** — 96 KB / 72 KB today, both static inventories.
  They page like the rest when they grow (the pager partial is shared).

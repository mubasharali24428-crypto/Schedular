# UI 100x overhaul plan (pre-pilot) — 2026-10-02 — **ALL PHASES DONE**

Phases A–F shipped, each screenshot-verified + committed. Remaining UI work
is pilot taste validation (P81 human browser pass covers it).

Honest framing: no UI pass is literally 100x. But this product has one
glaring gap — **a timetable app with no timetable grid**. Everything below
is ordered by leverage; Phase A alone is the 10x.

Stack stays: Django templates + HTMX + custom CSS. No React rewrite, no new
libraries (charts/heatmaps are hand-rolled SVG — zero deps, zero signs).

## Phase A — The week grid (the 10x; do first)

Currently every schedule surface is a table. Build the visual week grid:
Mon–Fri × 08:00–18:00 30-min slots (constants mirrored from `solver/grid.py`,
never imported), published snapshot blocks positioned by day/start/duration,
color by room-type (theory/lab) + hatch for merged, substitute badge where
`substitute_teacher` set, click block → detail drawer (HTMX), today-column
highlight, sticky time gutter, print stylesheet (the PDF export already
assumes printing — the grid should be what prints).
Chunks: A1 grid component + CSS (screenshot) → A2 published-data wiring
(DOM pins) → A3 today/detail/print (screenshot + pins).

## Phase B — Repair visual diff

Reschedule preview today is a from→to table. Add before/after mini-grids
(reuse Phase A at small size) with moved blocks highlighted, escalated
blocks badged (class exists), change-rate KPI kept as the headline number.
Preview stays server-rendered partial — no JS state.

## Phase C — Dashboard command center

Replace static counts with: week-at-a-glance mini-grid (published), queue
depth card linking to requests, conflicts card (unplaced + escalated),
**room-utilization heatmap** — `solver/util.py` has sat unwired since P28;
wire it read-only into this view. KPIs keep their ids (P75 pins intact).

## Phase D — Teacher personal grid

`/my/` and section timelines re-render through the Phase A component
scoped to owner/section. Same component, different query — no fork.

## Phase E — Design-system hardening

Type scale + spacing rhythm audit (one pass over base.css), dark-mode
screenshot audit of every page (fix contrast, not tokens), 44px touch
targets on icon-only buttons, toast polish on `messages_oob`, empty states
with next-action links, breadcrumbs on nested pages (timeline, request
detail). `prefers-reduced-motion` already covered (U2).

## Phase F — Mobile grid

Grid scrolls horizontally with sticky time gutter; bottom nav gains the
grid page; pinch is browser-native. Touch targets verified on device at
pilot (human check, like P82/P83).

## Non-goals (will not do)

React/Next rewrite; chart libraries (SVG suffices); token rebrand (indigo
system stays — consistency beats taste); animated page transitions
(motion budget spent on feedback, U2); dark-mode default flip.

## Execution discipline (unchanged)

One chunk per commit (<100 lines where possible), each with screenshot +
named verify (DOM pins for structure, screenshots for look). Taste calls
(palette accents, density) come to the owner with screenshots, not prose.
Pilot eyes validate at the end (P81 human browser pass covers it).

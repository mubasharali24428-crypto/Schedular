# Repair analytics report (A5 P39 — closes Phase 3)

`export/repair_analytics.py::trend(events)` answers one question: **how much
churn does each disruption repair cause?** Pure function, no ORM — it takes
plain DisruptionEvent dicts (`created_at`, `event_type`,
`affected_sessions`, `substitute_map`, optional `changes`) and returns
per-repair `rows` plus a `summary`.

## What the numbers mean

- `rows[].affected` — sessions touched by that repair
  (`len(affected_sessions)`); `rows[].substitutes` — sessions covered by a
  substitute (`len(substitute_map)`).
- `summary.repairs` — event rows counted; `total_affected` /
  `total_substitutes` — column sums; `escalated_count` — change entries with
  `escalated: true` (unrepairable blocks needing a human call).
- `changes` is NOT persisted on DisruptionEvent (P35) — the caller attaches
  the repair plan's change list when escalated counting matters; missing →
  0 escalated.

## Worked reading

Two repairs: a room closure touches 3 sessions (1 substitute, 0 escalated);
a bulk absence touches 2 (2 substitutes, 1 escalated). The report reads
`repairs: 2, total_affected: 5, total_substitutes: 3, escalated_count: 1`
— most repairs self-heal, one block still needs a human decision.

## Regenerate

Apply via `scheduler/reschedule_api.py::apply` (preview for the `changes`
list), map each row to a plain dict, call `trend()` — see the e2e test.

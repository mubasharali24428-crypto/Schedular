# Week-2 review vs targets (P99) — 2026-10-02

Status: **TEMPLATE — no data until 2 weeks after P96.** Fill, don't fabricate.

## Targets (set now, judged later)

| metric | target | week-2 actual |
|---|---|---|
| Repair change-rate (blocks changed per disruption) | < 15% | — |
| Published conflicts | 0 unplaced without escalation note | — |
| Teacher adoption (requests via app vs corridor) | > 50% via app | — |
| Publish p95 wall (college size) | < 60s | — |
| Days with probe/error incidents | 0 | — |

## Method

- Change-rate + conflicts: `export/repair_analytics.py::trend` on the
  DisruptionEvent rows (P39 report format).
- Adoption: ChangeRequest count vs headcount (admin supplies denominator).
- Publish wall: bench artifact from the week of the publish.

## Verdict section (fill at review)

- Met / missed per metric, one line each.
- Misses become fix sessions (P98 loop) or trigger re-plans — never silent.

# Cache trigger (P76) — written threshold, following the ISSUE-9 pattern

> Status 2026-10-02: **UNFIRED**. No cache code exists. `CACHES` stays stock
> `locmem` (used only by the login throttle); no view caches, no cached
> querysets. Building a cache now would add invalidation bugs for zero gain.

## Threshold (fires when ANY-ONE is true)

1. **Slow page**: heaviest page (`/publish/`) measures **p95 > 500ms**
   via `tests_e2e/test_cache_trigger.py` (20 in-process Client samples).
   Measured 2026-10-02: p95 = **3.35ms** (~150x under).
2. **Slow export**: `/export/csv/` p95 > 500ms on a 100-assignment snapshot.
   Measured 2026-10-02: p95 = **1.32ms**.

## What gets built when it fires (plan, not code)

- `django.views.decorators.cache.cache_page` on `export_csv`/`export_pdf`/
  `export_ics` (published snapshots are immutable — safe to cache long),
  keyed by label; invalidate on publish (the only writer).
- Never cache: drafts, `/reschedule/` preview, per-teacher `/my/` rows.
- Rollback: remove the decorators (one diff), no migration involved.

## Explicit NON-triggers

- "Might get slow with more data" without a failing pin run.
- In-process Client numbers drifting up but still under 500ms.
- WSGI/network overhead on a real box — re-measure there first.

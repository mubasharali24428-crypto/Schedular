# Architecture overview (P92 refresh) — 2026-10-02

Single-box Django 5 + HTMX app, SQLite, OR-Tools heuristic default.
Interactive map: `docs/scheduler_progress_map.html`.

## Lane map (ownership = trespass boundary, see `AGENTS.md`)

- **A1 Backend** — `scheduler/models*.py`, migrations, `reschedule_api.py`,
  `api.py` (Ninja v1), `security.py`, `notify.py`, `webhooks.py`, `health.py`.
- **A2 Solver** — `solver/` pure dicts only: `solve` (heuristic default),
  `engine.solve_current` (flag-gated cpsat), `reschedule.plan_reschedule`,
  `gen` / `scope` / `util` / `splits` / `soft` / `windows` / `grid`.
- **A3 UI** — `templates/` + `static/` + `scheduler/views_ui*.py`
  (calls `export.build()`, never implements export).
- **A4 AI** — `ai/` ingest (`extract_csv/xlsx`, profiles) + assistant tools
  (query/explain/free-slot) + limits + 50-prompt eval set.
- **A5 QA/Publish** — `tests_e2e/`, `docs/`, `export/` implementation,
  `scripts/`, `bench/` harness.
- **A0** — `CTO_RULES.md`, risk log, runbook + unblocks (always logged).

## Data flow

```
seed/import → Room/Session/Section/RoomWindow rows
  → draft version → publish: solve_current() → Assignment snapshot rows
  → published version → exports (CSV/ICS/PDF), API v1, ICS subscriptions
  → disruption: preview plan → apply (NEW draft) → publish (supersede+archive)
```

ERP reads published only. Drafts never leak to consumers (`docs/integration_contract.md`).

## Cross-cutting

- Auth: session gate (`SCHED_REQUIRE_LOGIN`) + role predicate + lockout;
  probes exempt, token/ICS paths carry their own auth.
- Audit: every mutation writes actor + proxy-aware IP.
- Determinism: `docs/determinism_governance.md` (R1–R6).
- Frozen contracts: `AGENTS.md` (Session/Room/ChangeRequest/Solver/Ingest).
- Key decisions: `docs/s11_upgrade_spec.md` §0 (D1–D5), `docs/postgres_trigger.md`,
  `docs/cache_trigger.md`, `docs/capacity_sizing.md`.

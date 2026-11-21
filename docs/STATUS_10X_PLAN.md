# Status → 10x plan (2026-11-21)

Where the project stands (HEAD `ba36c50` at writing): ~95% built per the Batch 3 dual
signoff, fast gate **2231 passed / 10 skipped**, roadmap sessions P01–P95 + P99 done,
but **0% proven live**: 8 of 10 production-grade exit checks are BLOCKED HUMAN
(`docs/PRODUCTION_GRADE_STATUS.md`), go/no-go v2 is UNSIGNED
(`docs/go_nogo_v2.md`), and the delivery line (push → merge → tag → deploy) was ~25%
when this plan was written. The gap is shipping and human inputs, not missing
features — writing more code is not the 10x move.

Stages are ordered; do not start a later stage before the earlier one is green.

## Stage 0 — ship what exists (days 1–2; biggest single multiplier)

Push `r0-secure-baseline`, dispatch CI with `full_suite=true`, confirm green on
SQLite + Postgres + bench, then execute `docs/prompts/batch_runs/MERGE_PLAN.md`
(merge to `main`, tag `pilot-v0.1-rc1` on the verified SHA per
`docs/RELEASE_RC.md`).

Verify: CI green on the pushed head; tag resolves on origin; `main` contains the
tagged SHA.

## Stage 1 — clear the human gates with the P96 pack (week 1)

Hand the department `docs/p96_pilot_pack.md` — the one-page ask that points at the
byte-exact CSV templates in `docs/pilot_data_request.md`, the off-box backup target
`docs/ops/BACKUP_REMOTE.template`, and the signature gate `docs/go_nogo_v2.md`.
Nothing in this stage is codeable: real room/session CSVs, written lab timings, a
named ERP contact, an off-box backup target and a signed go/no-go are human inputs.

Verify: `scripts/pilot_dry_run.sh` → 0 REJECTs on the real files;
`scripts/deploy.sh --check` clean; P95 signed.

## Stage 2 — one real department-week, then close the loop (weeks 2–3)

Run `manage.py rehearse_week --department <dept>`, deploy, publish a real week,
sign P95, then actually run P98/P99/P100. This is what un-freezes P58 (confidence
calibration) and P98 (feedback fixes) — items that stay at 0% forever without a
real pilot week.

Verify: live publish evidence; week-1 triage log populated
(`docs/week1_monitoring.md`); the 4-week zero-violation clock started.

## Stage 3 — solver 10x, on trigger only (weeks 3–6)

The heuristic stays the default engine; CP-SAT is ISSUE-9 gated. Fire the trigger
WITH REAL DATA (infeasible week, >1 dept per grid, 2 weeks of soft complaints),
then use the `/bench/` promotion streak + `SolveRun` telemetry to promote CP-SAT,
with golden regeneration in one stamped A0 session. Queued build item: Phase 8.1
heuristic→CP-SAT solution hints (`ROADMAP.md` in the scheduler-backups workspace).

Verify: dual-run matrix green; goldens byte-identical at default; promotion
streak all-green. No silent flip.

## Stage 4 — scale 10x (weeks 4–8)

The triggers are already written: Postgres at >10 writers / DB >500 MB / ERP
writes (P65); cache only on a measured p95 (P76). Re-stamp
`docs/capacity_sizing.md` at 900+ sessions with a target well under the current
~333 s. Keep per-department publish + `semester_lock`.

Verify: load test at 10× the current ~300 GETs, full CI green, capacity doc
re-stamped.

## Stage 5 — product surface 10x (weeks 6–10)

The built surface is already on: swap marketplace, signed student share,
`/metrics/html/`, lint, explain, scorecard. Extend from one faculty to
whole-university + ERP student views — on real adoption data, not guesses.

Verify: `api_usage` / metrics counters show real uptake.

## Stage 6 — velocity 10x (continuous)

Keep diffs <100 lines, one named verify per change, dual sign-off, 5-line
reports. Full suite nightly (local automation), protect the <5 min fast gate;
parallelize CI shards only if CI minutes demand it.

Verify: fast gate <5 min; nightly full suite green; zero contract drift.

## Guardrails

Frozen contracts, the engine default, and export bytes change only with the
written trigger and an A0 stamp. W31 `allocation.py` stays a decision doc
(`docs/adr/ADR-W31-allocation.md`) until asked to wire it. Push, merge, tag and
deploy remain owner decisions — recorded in the handoff notes when granted.

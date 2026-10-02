# Week-1 monitoring + daily triage loop (P97) — 2026-10-02

Status: **PROCEDURE READY, LOG EMPTY** — starts the day P96 unblocks.

## Daily checks (operator, ~10 min)

1. Probes: `/healthz/` + `/readyz/` 200 (from outside the box).
2. Logs: JSON error events since yesterday (`docs/error_reporting.md`
   shape) — any traceback gets an entry below, none gets "clean".
3. Queue: pending ChangeRequest count vs yesterday (growing = admin bottleneck).
4. Publish health: latest published version timestamp + conflict count.
5. Backups: today's hot-copy exists + off-box copy confirmed.

## Triage loop

Bug → reproduce on staging → fix session (small diff, named verify) →
`scripts/deploy.sh` → note the deploy below. Data issue → import dry-run
first, never `--confirm` blind. Pilot complaint → P58 rule: human-marked
corrections feed calibration, never vibes.

## Daily log (starts at launch)

| date | probes | errors | queue Δ | publish | backup | notes |
|---|---|---|---|---|---|---|
| — | — | — | — | — | — | awaiting P96 |

# Go / no-go v2 (P95) — extends `docs/go_nogo_checklist.md` for pilot launch

Status: **DRAFT — UNSIGNED**. Signing requires a real department + human owner.
Each gate lists its evidence; no evidence, no signature.

## Gates

1. **Real dept-week imported** — rooms.csv + sessions.csv pass dry-run with
   zero REJECTs; OFFICIAL: timings confirmed by the department office.
   Evidence: import logs. (Today: none — human action.)
2. **Shadow compare clean** — manual timetable vs solved: matched/moved only,
   conflicts verbatim reviewed (`export/shadow.py`, P20). Evidence: shadow report.
3. **Release gates green** — P88 checklist executed on staging.
4. **Comms ready** — admin trained (P89 guide walked through), teachers have
   the quickstart (P90), ERP contact notified of first publish.
5. **Rollback proven** — P87 drill green within the last 7 days.

## Decision log

| date | decision | signed | evidence |
|---|---|---|---|
| — | NO-GO (no pilot department yet) | — | this file |

A NO-GO by default is the safe posture: the system waits for a pilot, the
pilot never waits for the system.

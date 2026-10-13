# ADR 0002 — Repairs and AI proposals never mutate published data (D1, D2)

Status: accepted (2026-09-30). Context: `docs/s11_upgrade_spec.md`.

Decision: a disruption repair is applied by `scheduler/reschedule_api.apply` as a NEW draft
`TimetableVersion`; published/archived rows are never edited. The repair MVP does not assign
substitute teachers (D1). AI proposals are advisory: approving one records the decision
(`ai/proposal_manager.py`) and applies nothing; the LLM never writes the timetable.
Consequences: publishing the repaired draft stays the guarded, audited step.

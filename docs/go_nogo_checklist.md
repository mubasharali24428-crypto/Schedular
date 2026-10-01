# Go / no-go checklist (A0-stamped 2026-09-29 — verified this session)

- [x] `pytest solver ai tests_e2e -q` green (170 passed)
- [x] `python manage.py check` clean, migrations applied (0002: nullable ChangeRequest proposals, unique_published_per_term)
- [x] Contract harness shapes match frozen Session/Room/ChangeRequest (incl. non-empty-string ids)
- [x] Hard + soft matrices green incl. teacher no-double-book invariant; MOCK labels enforced
- [x] Export downloads real CSV from a live solve (PDF/ICS honestly not-implemented); UI checklist ticked
- [x] No file trespass; cross-lane imports only post-S10 integration (demo->solver, views->solver/export)
- [x] Publish supersedes via archive (no IntegrityError); runbook + risk log stamped
- [x] Owner ruling on ISSUE-9 (CP-SAT swap vs keep heuristic) — **RATIFIED 2026-09-29: keep heuristic for pilot, CP-SAT behind written trigger** (per `docs/issue9_cp_sat_recommendation.md`)

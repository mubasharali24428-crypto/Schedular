# Risk log (A0-stamped 2026-09-29 from A5 S9 draft + fix session)

1. MOCK lab timings mistaken as official -> mitigate: MOCK: prefix enforced in window editor (`labelled()`), solver flags MOCK-derived conflicts. OPEN until official timings replace the prefill.
2. Solver is constructive heuristic, not CP-SAT (locked stack) -> mitigate: frozen goldens pin behavior; swap is a deliberate S11 workstream with golden regeneration, never a silent engine change. **RATIFIED 2026-09-29: keep heuristic for pilot** — trigger documented in `issue9_cp_sat_recommendation.md`. CLOSED.
3. Published edited in place -> mitigate: draft->published->archived cycle, publish supersedes via archive; exactly one published per term enforced by `unique_published_per_term`. CLOSED 2026-09-29 (conditional constraint migrated).
4. Draft collisions blocking iteration -> mitigate: same constraint as (3) allows unlimited drafts. CLOSED 2026-09-29.
5. Scope creep inside the 50 -> mitigate: S11 backlog absorbs new ideas; 23-item audit fixed 2026-09-29 without scope change. WATCHING.
6. RESOLVED 2026-09-29: Django env gap (installed, check clean, migrated); export stub (real CSV download wired to live solve); ambiguous change-request targeting (now explicit NO_TARGET); proposal id collisions (room in id); session id validation (non-empty string).

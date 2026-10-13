# ADR 0001 — Constructive heuristic is the default solver

Status: accepted (2026-09-29). Context: `docs/issue9_cp_sat_recommendation.md`, `docs/determinism_governance.md`.

Decision: the pilot ships the deterministic constructive heuristic. CP-SAT exists behind a trigger and
is never a silent swap: it needs a dual-run against the heuristic and regenerated goldens.
Consequences: byte-stable goldens (`solver/` tests); CP-SAT, when used, runs 1 worker + fixed seed +
tie-break (D3). Re-open when the trigger in the recommendation doc fires.

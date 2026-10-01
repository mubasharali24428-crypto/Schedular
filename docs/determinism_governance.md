# Determinism Governance (P32, A0-stamped 2026-10-01)

Extends D3 (`docs/s11_upgrade_spec.md` §0) to every solver engine. Scope: heuristic, cpsat, and any future engine registered in `solver/engine.py`.

## Rules

- **R1 — No wall-clock or randomness in solve paths.** `solver/gen.py` is test-only and exempt. All engines must produce identical output for identical input.
- **R2 — CP-SAT determinism (D3 verbatim).** `num_search_workers=1`, fixed `random_seed`, explicit tie-break. No exceptions.
- **R3 — Goldens are byte-stable.** Regenerate only in a stamped flip session (E4 pattern: A0 stamp + dual-run matrix + golden regen in one session).
- **R4 — Dual-run matrix before any engine flip.** Both engines must pass independent hard scan on all samples + generated seeds (E3 pattern). Report-only, no gate.
- **R5 — Module-global knobs must not leak.** `set_home_strength` and any future global must be set/restore around a single solve. Never persist across calls.
- **R6 — Bench harness is the regression detector.** `tests_e2e/test_bench_harness.py` records deltas between runs. Deltas are the alarm, not thresholds.

## Enforcement

| Rule | Test file | Test name |
|------|-----------|-----------|
| R1 | `solver/test_s11_engine.py` | `test_cpsat_deterministic_flag_only`, `test_cpsat_full_model_deterministic` |
| R1 | `solver/test_s10_goldens.py` | `test_frozen_results_still_reproduce_and_report_no_drift` |
| R2 | `solver/test_s11_engine.py` | `test_cpsat_deterministic_flag_only`, `test_cpsat_full_model_deterministic` |
| R3 | `solver/test_s10_goldens.py` | `test_frozen_results_still_reproduce_and_report_no_drift` |
| R4 | `tests_e2e/test_dualrun_matrix.py` | `test_samples_dualrun_clean`, `test_generated_dualrun_clean` |
| R5 | `solver/test_s11_sharing.py` | autouse `_restore_home_strength` fixture (all 5 tests) |
| R6 | `tests_e2e/test_bench_harness.py` | `test_bench_artifact` |

## Change log — registering a future engine

1. Add engine to this doc's scope line.
2. Add branch in `solver/engine.py::solve_current()`.
3. Add determinism tests in `solver/test_s11_engine.py` (or new `solver/test_<engine>.py`).
4. Add engine to `tests_e2e/test_dualrun_matrix.py` matrix.
5. Stamp this doc with A0 sign-off.

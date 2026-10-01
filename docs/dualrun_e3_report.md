# E3 dual-run matrix report (P12, A5 — report only)

Trigger unfired: no infeasible real week, no multi-dept scope, no 2-week soft
complaints. No gate, no flip, no golden changes. `solve_current()` default vs
explicit `engine="cpsat"`. Independent hard scan (overlap/capacity/type/windows/
grid, normalized days) is clean on every placed block of both engines.

## Numbers (`pytest tests_e2e/test_dualrun_matrix.py -q` → 10 passed, 1 skipped, ~84s)

| case | H placed/conf/score/wall | C placed/conf/score/wall |
|------|--------------------------|--------------------------|
| sample pilot-week | 7 / 1 / 10 / ~0.0s | 7 / 1 / 10 / ~0.6s |
| sample mock-lab-windows | 5 / 1 / 0 / ~0.0s | 5 / 1 / 6 / ~0.0s |
| sample change-request | 2 / 2 / 0 / ~0.0s | 2 / 2 / 0 / ~0.0s |
| sample cse-dept | 35 / 0 / 0 / ~0.1s | 35 / 0 / 76 / ~10.2s |
| gen small:41 / :7 / :2026 | 20 / 0 / 5 each / ~0.1s | 20 / 0 / 59 / 75 / 63 / ~9–11s |
| gen medium:41 / :7 / :2026 | 100 / 0 / 25 each / ~2.1s | 0 / 100 / 100000 each / ~13s |
| gen large:41 | gated (`SCHED_MATRIX_LARGE=1`), not run | gated, not run |

Conflicts are the solver's own codes (kept for parity, e.g. `day_move_not_allowed`,
`unplaced_session`); the hard scan above is independent of them.

## Verdicts

- Zero-hard stability: PASS — 10/10 dual-run cases scan clean on both engines
  (medium cpsat scans clean on 0 placed blocks; nothing asserted about equality).
- Soft-score delta: cpsat ≥ heuristic everywhere (ties on pilot-week, change-request).
  Known P11 cause: the gap term is omitted from the cpsat objective, so cpsat does
  not minimize idle-slot gaps (cse-dept 0→76, small 5→59/75/63, mock-lab 0→6).
  Medium cpsat hits the 10s cap and places 0/100 → score 100×1000 = 100000.
- Placement parity: small + all samples match; medium does not (0 vs 100) — recorded,
  never asserted, per spec.

## Recommendation for P13 (E4): NO-FLIP

Keep `heuristic` default; do not regenerate goldens. Cpsat regresses soft quality
and fails medium placement under the cap with the trigger unfired. Revisit only
when the ISSUE-9 trigger fires, then re-run this matrix first.

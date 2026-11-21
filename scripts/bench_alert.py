#!/usr/bin/env python
"""A5 P53/P77 — performance regression alert from bench history.

Compares the latest bench results against the previous run and the
committed baseline. The CI runner is a different (and drifting) speed from the
machine that recorded the baseline, so each case is judged against the *median
case's* slowdown, not against the baseline directly: one case that got slower
than its peers is a regression, a uniformly slower runner is not.

Usage: python scripts/bench_alert.py [--baseline] [--threshold=50]

Exit codes:
  0 — no regression
  1 — history file missing or malformed
  2 — regression: a case is more than --threshold % slower than the median case,
      or the median case itself is past UNIFORM_BACKSTOP x its baseline
"""

import json
import statistics
import sys
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parents[1] / "bench"
LATEST = BENCH_DIR / "bench-latest.json"
HISTORY = BENCH_DIR / "bench-history.jsonl"
BASELINE = BENCH_DIR / "baseline.json"
# Chosen from 10 real CI runs (2026-10-15..23, incl. the 2026-10-17 false alarm): the runner sat
# 1.25-1.76x above the committed baseline, and the worst case ran +11.3% slower than its peers.
DEFAULT_THRESHOLD = 50  # percent a case may be slower than the median case (~4x the worst observed)
UNIFORM_BACKSTOP = 3.0  # median slowdown that fails regardless; ~1.7x above the slowest real runner
MIN_EXCESS_S = 0.02  # wall_s has 1 ms resolution: a 4 ms case reading 8 ms is "+100%" but is noise


def load_json(path: Path):
    if not path.is_file():
        return None
    return json.loads(path.read_text())


def load_history():
    if not HISTORY.is_file():
        return None
    lines = HISTORY.read_text().splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def find_regressions(comparisons, threshold):
    """-> (outliers, median_ratio). An outlier is more than `threshold` % slower than the
    median case's slowdown AND at least MIN_EXCESS_S slower in absolute terms.

    A shared runner that is slow today slows every case together (2026-10-17: all six
    +60-80% on an admin-only commit), so each case's ratio is divided by the median ratio —
    only a case that got slower than its peers is a regression. The returned delta is that
    "vs median" figure, the one the threshold judges.
    """
    ratios = {c: cur / prev for c, _, prev, cur in comparisons if prev > 0}
    if not ratios:
        return [], 1.0
    median = statistics.median(ratios.values())
    out = []
    for case, source, prev_wall, curr_wall in comparisons:
        if prev_wall <= 0:
            continue
        delta_pct = (ratios[case] / median - 1) * 100
        if delta_pct > threshold and curr_wall - prev_wall * median > MIN_EXCESS_S:
            out.append((case, source, prev_wall, curr_wall, delta_pct))
    return out, median


def main():
    threshold = DEFAULT_THRESHOLD
    args = sys.argv[1:]
    if "--baseline" in args:
        args.remove("--baseline")
        use_baseline = True
    else:
        use_baseline = False

    for arg in args:
        if arg.startswith("--threshold="):
            threshold = int(arg.split("=")[1])

    latest = load_json(LATEST)
    if latest is None:
        print("bench/bench-latest.json not found — run the bench harness first")
        return 1

    latest_map = {row["case"]: row for row in latest}

    comparisons = []

    if use_baseline:
        baseline = load_json(BASELINE)
        if baseline is None:
            print("bench/baseline.json not found")
            return 1
        baseline_map = {row["case"]: row for row in baseline}
        for case, row in latest_map.items():
            if case in baseline_map:
                b = baseline_map[case]
                comparisons.append((case, "baseline", b["wall_s"], row["wall_s"]))
    else:
        history = load_history()
        if history is None or len(history) < 2:
            print("Not enough history for comparison — run bench twice")
            return 0
        prev = history[-2]["rows"]
        prev_map = {row["case"]: row for row in prev}
        for case, row in latest_map.items():
            if case in prev_map:
                p = prev_map[case]
                comparisons.append((case, "previous-run", p["wall_s"], row["wall_s"]))

    regressions, median = find_regressions(comparisons, threshold)

    # ponytail: a real slowdown of every case hides behind the median, so the median itself is capped
    if median > UNIFORM_BACKSTOP:
        print(
            f"WHOLE-SUITE SLOWDOWN: the median case runs at {median:.2f}x its {comparisons[0][1]} time "
            f"(backstop {UNIFORM_BACKSTOP:.1f}x) - every case is slower, not one outlier."
        )
        print("  If the runner is simply slower, refresh wall_s in bench/baseline.json from this run's")
        print("  bench-latest artifact; otherwise something common to every solve regressed.")
        for case, source, prev_w, curr_w in comparisons:
            print(f"  {case}: {source} {prev_w:.3f}s -> {curr_w:.3f}s ({curr_w / prev_w:.2f}x)" if prev_w > 0 else f"  {case}: {curr_w:.3f}s")
        return 2

    if regressions:
        print(f"PERFORMANCE REGRESSION DETECTED (>{threshold}% slower than the median case, which runs at {median:.2f}x):")
        for case, source, prev_w, curr_w, delta in regressions:
            print(f"  {case}: {source} {prev_w:.3f}s -> {curr_w:.3f}s ({delta:+.1f}% vs median case)")
        return 2

    print(f"No performance regression detected (no case >{threshold}% slower than the median case, which runs at {median:.2f}x)")
    for case, source, prev_w, curr_w in comparisons:
        delta = ((curr_w - prev_w) / prev_w) * 100 if prev_w > 0 else 0
        print(f"  {case}: {source} {prev_w:.3f}s -> {curr_w:.3f}s ({delta:+.1f}%)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

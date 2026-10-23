#!/usr/bin/env python
"""A5 P53/P77 — performance regression alert from bench history.

Compares the latest bench results against the previous run and the
committed baseline. Fails (exit 2) when wall_s regresses by more than
the tolerated percentage, signaling a performance regression before it
reaches production.

Usage: python scripts/bench_alert.py [--baseline] [--threshold=50]

Exit codes:
  0 — no regression (within threshold)
  1 — history file missing or malformed
  2 — regression detected (wall_s exceeded threshold)
"""

import json
import sys
from pathlib import Path

BENCH_DIR = Path(__file__).resolve().parents[1] / "bench"
LATEST = BENCH_DIR / "bench-latest.json"
HISTORY = BENCH_DIR / "bench-history.jsonl"
BASELINE = BENCH_DIR / "baseline.json"
DEFAULT_THRESHOLD = 100  # percent a case may exceed the median case's slowdown (see find_regressions)
UNIFORM_BACKSTOP = 3.0  # median slowdown ratio that fails regardless (a whole-suite slowdown, not runner noise)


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
    """Cases whose wall_s grew more than `threshold` % *relative to the median case*.

    A shared runner that is slow today slows every case together (2026-10-17: all six
    +60-80% on an admin-only commit), so each case's ratio is divided by the median ratio —
    only a case that got slower than its peers is a regression.
    """
    ratios = {c: cur / prev for c, _, prev, cur in comparisons if prev > 0}
    if not ratios:
        return []
    ordered = sorted(ratios.values())
    median = ordered[len(ordered) // 2]
    out = []
    for case, source, prev_wall, curr_wall in comparisons:
        if prev_wall <= 0:
            continue
        delta_pct = (ratios[case] / median - 1) * 100
        # ponytail: a uniform real slowdown hides behind the median; backstop below catches >3x
        if delta_pct > threshold or median > UNIFORM_BACKSTOP:
            out.append((case, source, prev_wall, curr_wall, (curr_wall / prev_wall - 1) * 100))
    return out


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

    regressions = find_regressions(comparisons, threshold)

    if regressions:
        print("PERFORMANCE REGRESSION DETECTED:")
        for case, source, prev_w, curr_w, delta in regressions:
            print(f"  {case}: {source} {prev_w:.3f}s -> {curr_w:.3f}s (+{delta:.1f}%)")
        return 2

    print("No performance regression detected (within ±{:.0f}% threshold)".format(threshold))
    for case, source, prev_w, curr_w in comparisons:
        delta = ((curr_w - prev_w) / prev_w) * 100 if prev_w > 0 else 0
        print(f"  {case}: {source} {prev_w:.3f}s -> {curr_w:.3f}s ({delta:+.1f}%)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

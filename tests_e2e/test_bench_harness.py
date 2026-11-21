"""A5 P31 — solver bench harness: measure-only, no thresholds.

The G3 matrix asserts correctness (zero hard violations + frozen placement
counts). This harness is the time/size/load table per CI run: MIN of three
solves per case (shared CI runners add up to ~80% jitter to single samples,
and solve() is deterministic — verified across the repeats here), gen
small/medium + the four frozen samples; large env-gated like G3 via
SCHED_MATRIX_LARGE=1. Rows overwritten into bench/bench-latest.json and one
line appended per run to bench-history.jsonl. Regressions show up as deltas
between runs — nothing here asserts a performance threshold (bench_alert.py
does, against the committed baseline).
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from solver import solve
from solver.gen import instance
from solver.samples import SAMPLES, load_request

BENCH_DIR = Path(__file__).resolve().parents[1] / "bench"
LATEST = BENCH_DIR / "bench-latest.json"
HISTORY = BENCH_DIR / "bench-history.jsonl"
BASELINE = BENCH_DIR / "baseline.json"
ROW_KEYS = {"case", "sessions", "rooms", "placed", "conflicts", "score", "wall_s"}


REPEATS = 3  # min-of-N: shared CI runners jitter single samples; solves are deterministic


def _run(case: str, payload: dict) -> dict:
    walls = []
    row = None
    for _ in range(REPEATS):
        start = time.perf_counter()
        result = solve(payload)
        walls.append(time.perf_counter() - start)
        current = {
            "case": case,
            "sessions": len(payload["sessions"]),
            "rooms": len(payload["rooms"]),
            "placed": len(result["assignments"]),
            "conflicts": len(result["conflicts"]),
            "score": result["score"],
        }
        if row is None:
            row = current
        else:
            for key in ("placed", "conflicts", "score"):
                assert current[key] == row[key], f"{case}: {key} drifted across repeats"
    row["wall_s"] = round(min(walls), 3)
    return row


def test_bench_artifact():
    cases = [(f"gen-{size}-41", instance(41, size)) for size in ("small", "medium")]
    cases += [(f"sample-{name}", load_request(name)) for name in SAMPLES]
    if os.environ.get("SCHED_MATRIX_LARGE") == "1":
        cases.append(("gen-large-41", instance(41, "large")))

    rows = [_run(case, payload) for case, payload in cases]

    BENCH_DIR.mkdir(exist_ok=True)
    LATEST.write_text(json.dumps(rows, indent=2) + "\n")
    with HISTORY.open("a") as handle:
        handle.write(
            json.dumps(
                {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "rows": rows}
            )
            + "\n"
        )

    assert LATEST.is_file()
    written = json.loads(LATEST.read_text())
    assert isinstance(written, list) and len(written) == len(rows)
    assert all(ROW_KEYS <= set(row) for row in written)
    last_history = json.loads(HISTORY.read_text().splitlines()[-1])
    assert ROW_KEYS <= set(last_history["rows"][0])


def test_bench_matches_baseline():
    """P77 regression guard: solution quality vs the committed baseline.

    Compares only deterministic keys (placed/conflicts/score) — wall_s is
    recorded, never asserted (CI runners are noisy). A red test names the
    case and the delta; re-baseline only with an A0 stamp.
    """
    assert BASELINE.is_file(), "bench/baseline.json missing — regenerate from a green run"
    baseline = {row["case"]: row for row in json.loads(BASELINE.read_text())}
    cases = [(f"gen-{size}-41", instance(41, size)) for size in ("small", "medium")]
    cases += [(f"sample-{name}", load_request(name)) for name in SAMPLES]
    for case, payload in cases:
        assert case in baseline, f"{case} missing from baseline — re-baseline with an A0 stamp"
        result = _run(case, payload)
        expected = baseline[case]
        for key in ("placed", "conflicts", "score"):
            assert result[key] == expected[key], (
                f"{case}: {key} {expected[key]} -> {result[key]} (baseline drift)"
            )

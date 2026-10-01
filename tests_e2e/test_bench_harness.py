"""A5 P31 — solver bench harness: measure-only, no thresholds.

The G3 matrix asserts correctness (zero hard violations + frozen placement
counts). This harness is the time/size/load table per CI run: one solve() per
case (gen small/medium + the four frozen samples; large env-gated like G3 via
SCHED_MATRIX_LARGE=1), rows overwritten into bench/bench-latest.json and one
line appended per run to bench-history.jsonl. Regressions show up as deltas
between runs — nothing here asserts a performance threshold.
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
ROW_KEYS = {"case", "sessions", "rooms", "placed", "conflicts", "score", "wall_s"}


def _run(case: str, payload: dict) -> dict:
    start = time.perf_counter()
    result = solve(payload)
    return {
        "case": case,
        "sessions": len(payload["sessions"]),
        "rooms": len(payload["rooms"]),
        "placed": len(result["assignments"]),
        "conflicts": len(result["conflicts"]),
        "score": result["score"],
        "wall_s": round(time.perf_counter() - start, 3),
    }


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

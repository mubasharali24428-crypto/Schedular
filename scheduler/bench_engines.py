"""Phase 7.5 — record heuristic-vs-cpsat quality deltas on the sample cases.

The 5.6 default-engine flip is gated on "bench deltas green"; this module is
the evidence generator. It runs BOTH engines over the solver sample fixtures
(the same ones the timing bench in tests_e2e uses), records
placed/conflicts/score per engine, and appends one JSONL row per run so the
green rule (cpsat placed >= heuristic AND cpsat conflicts <= heuristic, the
shadow page's rule) can be judged on history rather than one observation.

Measure-only: no DB writes, no audit rows, safe to run anywhere.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone as dt_timezone
from pathlib import Path

from solver.engine import solve_current
from solver.samples import SAMPLES, load_request

BENCH_DIR = Path(__file__).resolve().parents[1] / "bench"
LATEST = BENCH_DIR / "engine-deltas-latest.json"
HISTORY = BENCH_DIR / "engine-deltas.jsonl"

ENGINES = ("heuristic", "cpsat")


def _run_engine_once(request: dict, engine: str) -> dict:
    """One solve. Test seam: monkeypatch this to avoid real solver runs."""
    start = time.perf_counter()
    result = solve_current(request, engine=engine)
    return {
        "engine": engine,
        "placed": len(result["assignments"]),
        "conflicts": len(result["conflicts"]),
        "score": result["score"],
        "wall_s": round(time.perf_counter() - start, 3),
    }


def _case_row(case: str, request: dict) -> dict:
    engines = {engine: _run_engine_once(request, engine) for engine in ENGINES}
    heuristic, cpsat = engines["heuristic"], engines["cpsat"]
    deltas = {
        "placed": cpsat["placed"] - heuristic["placed"],
        "conflicts": cpsat["conflicts"] - heuristic["conflicts"],
        "score": cpsat["score"] - heuristic["score"],
    }
    return {
        "case": case,
        "sessions": len(request["sessions"]),
        "engines": engines,
        "deltas": deltas,
        # The shadow page's green rule, evaluated on a fixture instead of live data.
        "cpsat_better": deltas["placed"] >= 0 and deltas["conflicts"] <= 0,
    }


def record_engine_deltas(cases: list | None = None,
                         out_dir: Path | None = None) -> dict:
    """Run every case on both engines; write the artifact pair, return the run."""
    out_dir = Path(out_dir) if out_dir is not None else BENCH_DIR
    if cases is None:
        cases = [(f"sample-{name}", load_request(name)) for name in SAMPLES]
    rows = [_case_row(case, request) for case, request in cases]
    run = {
        "generated_at": datetime.now(dt_timezone.utc).isoformat(timespec="seconds"),
        "all_green": all(row["cpsat_better"] for row in rows),
        "cases": rows,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "engine-deltas-latest.json").write_text(json.dumps(run, indent=1) + "\n")
    with (out_dir / "engine-deltas.jsonl").open("a") as history:
        history.write(json.dumps(run) + "\n")
    return run

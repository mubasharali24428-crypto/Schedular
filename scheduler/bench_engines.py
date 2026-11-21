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

# Phase 8.1 — the hint run reuses the heuristic's placements as CP-SAT
# solution hints (SCHED_CPSAT_HINTS) and is recorded beside the plain cpsat
# run so the promotion evidence can show what warm-starting buys. Measure-only:
# the green rule and the engine default are untouched by it.
HINTS_ENV = "SCHED_CPSAT_HINTS"


def _minutes(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def _warm_rows(result: dict) -> list:
    """Heuristic assignments as warm_starts rows (minutes ints, the solver shape)."""
    return [{"session_id": row["session_id"], "day": row["day"],
             "start": _minutes(row["start"]), "end": _minutes(row["end"]),
             "room_id": row["room_id"]}
            for row in result["assignments"]]


def _run_engine_once(request: dict, engine: str, env: dict | None = None) -> dict:
    """One solve. Test seam: monkeypatch this to avoid real solver runs.

    The real runner attaches the full solve result as a non-serialized `_result`
    key (the 8.1 hints run seeds from the heuristic's assignments); `_case_row`
    pops it before anything is recorded, and stubbed fakes never carry it.
    """
    import os
    saved = {key: os.environ.get(key) for key in (env or {})}
    try:
        os.environ.update({key: value for key, value in (env or {}).items() if value is not None})
        start = time.perf_counter()
        result = solve_current(request, engine=engine)
        return {
            "engine": engine,
            "placed": len(result["assignments"]),
            "conflicts": len(result["conflicts"]),
            "score": result["score"],
            "wall_s": round(time.perf_counter() - start, 3),
            "_result": result,
        }
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _hint_row(request: dict, heuristic_summary: dict) -> dict:
    """8.1 evidence run: the heuristic's placements seed CP-SAT as hints.

    Test seam: monkeypatch to avoid real solver runs (the fake summaries the
    existing bench tests use carry no assignment rows, so the hints run has to
    be stubbed separately from `_run_engine_once`).
    """
    warm = dict(request, warm_starts=_warm_rows(heuristic_summary))
    row = _run_engine_once(warm, "cpsat", env={HINTS_ENV: "1"})
    row.pop("_result", None)
    row["wall_vs_cpsat_s"] = None  # filled by _case_row against the plain cpsat run
    return row


def _case_row(case: str, request: dict) -> dict:
    engines = {engine: _run_engine_once(request, engine) for engine in ENGINES}
    heuristic, cpsat = engines["heuristic"], engines["cpsat"]
    engines["cpsat_hints"] = _hint_row(request, engines["heuristic"].pop("_result", None))
    engines["cpsat_hints"]["wall_vs_cpsat_s"] = round(
        engines["cpsat_hints"]["wall_s"] - cpsat["wall_s"], 3)
    for row in engines.values():
        row.pop("_result", None)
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
        # 8.1 evidence: hints must never hurt placement quality; wall time is
        # recorded but not gated (one-shot wall noise beats a threshold here).
        "hints_green": (engines["cpsat_hints"]["placed"] >= cpsat["placed"]
                        and engines["cpsat_hints"]["conflicts"] <= cpsat["conflicts"]),
    }


def _lns_row(request: dict) -> dict:
    """8.4 evidence row. Only invoked when SCHED_LNS_PASSES > 0, so the default
    bench never pays for it. Test seam: monkeypatch to avoid real solver runs."""
    from solver.lns import configured_passes, solve_lns
    passes = configured_passes()
    start = time.perf_counter()
    result = solve_lns(request, passes=passes)
    return {"engine": "lns", "placed": len(result["assignments"]),
            "conflicts": len(result["conflicts"]), "score": result["score"],
            "wall_s": round(time.perf_counter() - start, 3),
            "lns_rounds": result.get("lns_rounds", 0)}


def record_engine_deltas(cases: list | None = None,
                         out_dir: Path | None = None) -> dict:
    """Run every case (heuristic, cpsat, cpsat+hints, and lns when
    SCHED_LNS_PASSES is set); write artifacts, return the run."""
    from solver.lns import configured_passes
    out_dir = Path(out_dir) if out_dir is not None else BENCH_DIR
    if cases is None:
        cases = [(f"sample-{name}", load_request(name)) for name in SAMPLES]
    rows = [_case_row(case, request) for case, request in cases]
    if configured_passes() > 0:
        for row, (_case, request) in zip(rows, cases):
            engines = row["engines"]
            engines["lns"] = _lns_row(request)
            row["lns_green"] = (engines["lns"]["score"] <= engines["heuristic"]["score"]
                                and engines["lns"]["conflicts"] <= engines["heuristic"]["conflicts"])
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


PROMOTION_STREAK_REQUIRED = 10


def promotion_status(history_path: Path | None = None) -> dict:
    """Council F4 — the shadow→champion evidence, parsed read-only from the
    append-only `engine-deltas.jsonl`.

    The trailing streak of consecutive all_green runs is the evidence a
    promotion decision rests on; eligibility here is EVIDENCE ONLY. The
    default engine stays heuristic until the operator flips it (the S11-E /
    ISSUE-9 gate) — nothing in this module touches the engine choice.
    """
    path = Path(history_path) if history_path is not None else BENCH_DIR / "engine-deltas.jsonl"
    if not path.exists():
        return {"runs": 0, "streak": 0, "required": PROMOTION_STREAK_REQUIRED,
                "eligible": False, "last_run": None, "recent": [],
                "note": "no bench history yet — run manage.py bench_engines"}
    runs, streak, last_run, recent = 0, 0, None, []
    with path.open() as history:
        for line in history:
            line = line.strip()
            if not line:
                continue
            run = json.loads(line)
            runs += 1
            last_run = run.get("generated_at")
            if run.get("all_green"):
                streak += 1
            else:
                streak = 0
            recent.append({"generated_at": last_run, "all_green": bool(run.get("all_green")),
                           "cases": len(run.get("cases") or [])})
    return {"runs": runs, "streak": streak, "required": PROMOTION_STREAK_REQUIRED,
            "eligible": streak >= PROMOTION_STREAK_REQUIRED, "last_run": last_run,
            "recent": list(reversed(recent))[:10], "note": ""}

"""A4 S10 — fixture → golden demo: the whole lane on one page.

Fixture text in; import decided row by row; solver payload built; result validated,
explained and annotated; a move proposed. The output is frozen to JSON so any
behaviour change shows up as a diff instead of a feeling.

The solver here is the REAL A2 engine (`solver.solve`). The pre-S10 stub is gone:
lanes were frozen apart only until integration, and the demo's value is proving the
real pipeline end to end. `model-offline` stays a demo: it freezes what the
assistant says when it cannot work, because that answer is product surface and
must not drift.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from ai import confirm, fixtures, limits, prompts, proposals, validate
from solver.solver import solve

SAMPLE_DIR = Path(__file__).with_name("samples")
SAMPLES = ("csv-messy", "doc-pasted", "model-offline")
ENGINE = "solver.solve"

ROOMS = [
    {"id": "T-101", "erp_id": None, "capacity": 120, "type": "theory", "home_dept": "CSE", "windows": []},
    {"id": "T-102", "erp_id": None, "capacity": 60, "type": "theory", "home_dept": "MATH", "windows": []},
    {
        "id": "L-1",
        "erp_id": None,
        "capacity": 60,
        "type": "lab",
        "home_dept": "PHY",
        "windows": [
            {"days": [0, 1, 2, 3, 4], "start": "11:00", "end": "14:00", "applies_to": "MOCK:freshers"}
        ],
    },
]

# Human decisions, frozen as part of the demo: auto-accept what is clean, repair
# what a person can repair, and leave the vacancy for a person (doc-pasted row 2).
DECISIONS = {
    "csv-messy": {1: {"edit": {"strength": 60}}, 2: {"edit": {"duration_min": 60}}},
    "doc-pasted": {1: "accept"},
}
TEACHER = {"csv-messy": "t-rao", "doc-pasted": "t-phy-1"}


def provisional_request(request: dict, extras: dict) -> tuple:
    """Merge `extras` in for the proposal step and report which fields were merged.

    The assistant needs teacher/department to answer a teacher, but those fields are
    A2 proposals A0 has not stamped, so the merge is explicit and reported rather
    than done silently inside the session dicts.
    """
    merged_fields: set = set()
    sessions = []
    for session in request["sessions"]:
        extra = extras.get(session["id"], {})
        if extra:
            merged_fields.update(extra)
        sessions.append({**session, **extra})
    return {**request, "sessions": sessions}, sorted(merged_fields)


def run(name: str) -> dict:
    fixture = fixtures.load(name)
    ingested = limits.extract_guarded(fixture["text"], fixture["source"])
    preview = confirm.build_preview(ingested, source_label=name)
    decided = confirm.confirm(preview, DECISIONS.get(name, {}))
    frozen_request = confirm.solver_request(decided, rooms=ROOMS)
    # The stub stands in for the solver, so it has to see the same fields the solver
    # would: room type and lab windows are exactly what the frozen Session shape
    # cannot yet carry, hence the explicit merge (reported as `provisional_fields`).
    request, merged_fields = provisional_request(frozen_request, decided["extras"])
    result = solve(request)
    verdict = validate.validate_result(result)
    labels = {s["id"]: s["course"] for s in request["sessions"]}
    explanation = validate.explain_result(result, labels)
    proposal = proposals.propose_move(request, result, TEACHER[name]) if merged_fields else None
    answer = prompts.annotate(
        "\n".join(explanation + ([proposal["notes"][0]] if proposal else [])),
        mock_used=any(room["windows"] for room in ROOMS),
        unstamped=merged_fields,
    )
    return {
        "fixture": name,
        "notes": [
            "solver is the real A2 engine (post-S10 integration); the pre-freeze stub is gone",
            "teacher/room-type/department travel in `extras` and are merged into the request for the demo "
            "(`provisional_fields`) because the frozen Session shape cannot carry them until A0 stamps them",
        ],
        "ingest": {"rows": len(ingested["rows"]), "confidence": ingested["confidence"], "flag_codes": sorted({f["code"] for f in ingested["flags"]})},
        "preview": {**preview["counts"], "disclaimer": bool(preview["disclaimer"])},
        "confirm": {"sessions": [s["id"] for s in decided["sessions"]], "extras": decided["extras"],
                    "blocked": decided["blocked"], "rejected": decided["rejected"], "notes": decided["notes"]},
        "request": {
            "sessions": len(request["sessions"]),
            "rooms": len(request["rooms"]),
            "provisional_fields": merged_fields,
            "frozen_sessions": len(frozen_request["sessions"]),
        },
        "solver": ENGINE,
        "result": result,
        "validation": verdict,
        "explanation": explanation,
        "proposal": proposal,
        "answer": answer,
    }


def offline_run() -> dict:
    """What the assistant says when the model is unreachable — frozen, not improvised."""
    payload = limits.with_fallback(lambda: run("csv-messy"), model_available=False, source="an uploaded CSV")
    return {"fixture": "model-offline", "fallback": payload, "answer": prompts.annotate(payload["text"], mock_used=True)}


def sample_for(name: str) -> dict:
    return offline_run() if name == "model-offline" else run(name)


def dump(payload: dict) -> str:
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def path_for(name: str) -> Path:
    return SAMPLE_DIR / f"{name}.demo.json"


def load(name: str) -> dict:
    return json.loads(path_for(name).read_text())


def drift() -> dict:
    findings: dict = {}
    for name in SAMPLES:
        if not path_for(name).exists():
            findings[name] = ["no frozen demo file"]
            continue
        expected, actual = dump(load(name)), dump(sample_for(name))
        if expected != actual:
            for number, (want, got) in enumerate(zip(expected.splitlines(), actual.splitlines()), start=1):
                if want != got:
                    findings[name] = [f"line {number}: expected {want.strip()} / got {got.strip()}"]
                    break
            else:
                findings[name] = ["line count differs"]
    return findings


def write() -> list:
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)  # fresh checkouts have no samples dir yet
    written = []
    for name in SAMPLES:
        path_for(name).write_text(dump(sample_for(name)))
        written.append(f"ai/samples/{name}.demo.json")
    return written


def main(argv: list) -> int:
    if "--write" in argv:
        for path in write():
            print(f"wrote {path}")
        return 0
    findings = drift()
    if not findings:
        print(f"{len(SAMPLES)} frozen demo(s) reproduce cleanly")
        return 0
    for name, problems in findings.items():
        for problem in problems:
            print(f"DRIFT {name}: {problem}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

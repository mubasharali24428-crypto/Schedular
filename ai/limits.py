"""A4 S9 — limits and fallback.

Everything here exists to make the assistant fail *visibly*. A 50 MB paste must
not hang the app, a dead model must not produce prose that reads like a timetable,
and a retry loop must not turn a permanent failure into a timeout nobody sees.

So: inputs are capped with a flag, rows are capped with a flag, and the fallback
answers plainly that it could not do the work and left the timetable untouched.
"""

from __future__ import annotations

from ai import ingest, prompts

MAX_INPUT_CHARS = 200_000
MAX_ROWS = 500
DEFAULT_ATTEMPTS = 2


def guard_input(text: str, source: str = "csv") -> dict:
    """Cap the paste before parsing. Truncation is flagged, never silent."""
    if len(text) > MAX_INPUT_CHARS:
        return {
            "text": text[:MAX_INPUT_CHARS],
            "flags": [
                {
                    "code": "input_truncated",
                    "line": None,
                    "row": None,
                    "detail": f"kept the first {MAX_INPUT_CHARS} characters; split the upload to import the rest",
                }
            ],
        }
    return {"text": text, "flags": []}


def guard_rows(rows: list) -> tuple:
    """(rows, flags) — keep the first MAX_ROWS so the solver payload stays bounded."""
    if len(rows) > MAX_ROWS:
        return rows[:MAX_ROWS], [
            {
                "code": "row_limit_exceeded",
                "line": None,
                "row": None,
                "detail": f"{len(rows)} rows found; only the first {MAX_ROWS} were kept",
            }
        ]
    return rows, []


def extract_guarded(text: str, source: str = "csv") -> dict:
    """The entry point the UI should call: limits + ingest, one result shape."""
    guarded = guard_input(text, source)
    result = ingest.extract(guarded["text"], source=source)
    rows, row_flags = guard_rows(result["rows"])
    return {
        "rows": rows,
        "confidence": result["confidence"],
        "flags": guarded["flags"] + result["flags"] + row_flags,
    }


def fallback(reason: str, source: str = "upload") -> dict:
    """What the assistant says when it cannot do the job. It says exactly that."""
    return {
        "ok": False,
        "reason": reason,
        "text": (
            f"I could not process {source} ({reason}). Nothing has been imported and no "
            "timetable has been changed."
        ),
        "actions": ["enter the rows manually", "retry when the assistant is available"],
        "flags": [{"code": "assistant_unavailable", "line": None, "row": None, "detail": reason}],
        "disclaimer": prompts.MOCK_DISCLAIMER,
    }


def with_fallback(call, *args, attempts: int = DEFAULT_ATTEMPTS, model_available: bool = True, source: str = "upload", **kwargs):
    """Run `call`, or return an honest fallback. Bounded retries, then stop."""
    if not model_available:
        return fallback("the assistant model is not available", source)
    last_error = None
    for _ in range(max(1, attempts)):
        try:
            return call(*args, **kwargs)
        except Exception as error:  # the point is to degrade, not to crash the request
            last_error = f"{type(error).__name__}: {error}"
    return fallback(last_error or "unknown failure", source)

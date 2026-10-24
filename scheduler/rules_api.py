"""A1 S8 — rule-editor API stubs (Django Ninja-ready, pure validators)."""
import re

_HHMM = re.compile(r"^[0-2]\d:[0-5]\d$")


def validate_window(payload: dict) -> list[str]:
    errors = []
    if not isinstance(payload.get("days"), list) or not payload["days"]:
        errors.append("days must be non-empty list")
    for key in ("start", "end"):
        if not isinstance(payload.get(key), str) or not _HHMM.match(payload[key]):
            errors.append(f"{key} must be HH:MM")
    if payload.get("start", "") >= payload.get("end", ""):
        errors.append("start must be < end")
    return errors


def validate_session(payload: dict) -> list[str]:
    errors = []
    raw = payload.get("duration_min")
    try:
        minutes = int(raw) if raw is not None else None
    except (TypeError, ValueError):
        minutes = None
    if minutes is None or not 60 <= minutes <= 180:
        errors.append("duration_min must be 60-180")
    if not payload.get("section_ids"):
        errors.append("section_ids must be non-empty")
    return errors


# P1.9: the validator surface is live — `scheduler/api.py` exposes these as
# /api/v1/rules/windows (GET read-scoped, POST write-scoped) and
# /api/v1/rules/sessions/validate (read-scoped), with tests in test_phase1_api.py.
ROUTES = [
    "GET /api/v1/rules/windows",
    "POST /api/v1/rules/windows",
    "POST /api/v1/rules/sessions/validate",
]

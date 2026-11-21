"""A1 S8 — rule-editor API stubs (Django Ninja-ready, pure validators)."""
import re

_HHMM = re.compile(r"^[0-2]\d:[0-5]\d$")

# A session code is echoed into HTML exports, ICS UIDs and CSV rows, so it must
# be machine-safe by construction. `import_rooms` already enforces this shape for
# room codes; sessions had no rule at all (only "non-empty"), which is how a
# stored `<svg onload=…>` code could reach a text/html response.
_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")

# The solver contract places a block only in a theory or lab room
# (`solver.types.ROOM_TYPES`). The resource registry also carries a `meeting`
# type for non-teaching rooms, but a session that DEMANDS one can never be
# placed, so it is refused here rather than surfacing as a solver ContractError
# mid-publish. Mirrors import_sessions, which accepts empty/theory/lab only.
SCHEDULABLE_ROOM_TYPES = ("theory", "lab")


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
    code = payload.get("code")
    if code is not None and not _CODE.match(str(code).strip()):
        errors.append("code must be letters/digits/_/-, starting alnum, max 32")
    raw = payload.get("duration_min")
    try:
        minutes = int(raw) if raw is not None else None
    except (TypeError, ValueError):
        minutes = None
    if minutes is None or not 60 <= minutes <= 180:
        errors.append("duration_min must be 60-180")
    if not payload.get("section_ids"):
        errors.append("section_ids must be non-empty")
    required_room_type = payload.get("required_room_type")
    if required_room_type not in (None, "") and required_room_type not in SCHEDULABLE_ROOM_TYPES:
        errors.append(f"required_room_type must be one of {SCHEDULABLE_ROOM_TYPES} or empty")
    return errors


# P1.9: the validator surface is live — `scheduler/api.py` exposes these as
# /api/v1/rules/windows (GET read-scoped, POST write-scoped) and
# /api/v1/rules/sessions/validate (read-scoped), with tests in test_phase1_api.py.
ROUTES = [
    "GET /api/v1/rules/windows",
    "POST /api/v1/rules/windows",
    "POST /api/v1/rules/sessions/validate",
]

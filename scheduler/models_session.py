"""A1 S4 — session/merge policy. Solver only places; admin decides splits.

windows_group / required_room_type are the solver's additive-optional proposal
fields (solver/types.py S3/S4): the MOCK seed payloads carried them, but the DB
had nowhere to store them, so every solve from DB state ran groupless and
type-blind — the lab session landed in a theory room inside the wrong window.
Stored as nullable data, matching "absent => no constraint" solver semantics.
"""
from solver.types import CAPACITY_BUFFER_PERCENT


def merge_capacity_ok(combined_strength: int, room_capacity: int) -> bool:
    """Merged session fits iff combined_strength + 10% buffer <= capacity.

    Integer ceil, same expression as solver/solver.py::_need: `ceil(90 * 1.1)` is 100
    in floats (99.00000000000001), which wrongly refused 90 students in a 99-seat room.
    """
    need = combined_strength + -(-(combined_strength * CAPACITY_BUFFER_PERCENT) // 100)
    return need <= room_capacity


def session_to_contract(obj) -> dict:
    """Session model -> frozen Session{...} shape. is_merged defaults False."""
    return {
        "id": getattr(obj, "code", obj.get("id") if isinstance(obj, dict) else None),
        "course": obj.course if hasattr(obj, "course") else obj["course"],
        "duration_min": obj.duration_min if hasattr(obj, "duration_min") else obj["duration_min"],
        "is_merged": getattr(obj, "is_merged", False) if not isinstance(obj, dict) else obj.get("is_merged", False),
        "section_ids": list(obj.section_ids) if hasattr(obj, "section_ids") else list(obj["section_ids"]),
        "combined_strength": obj.combined_strength if hasattr(obj, "combined_strength") else obj["combined_strength"],
    }


def validate_duration(duration_min: int) -> bool:
    return 60 <= duration_min <= 180

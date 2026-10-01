"""A2 P28 — room utilization, reporting only (never a score term). Pure, no Django."""

from __future__ import annotations

from solver.grid import DAY_END_MIN, DAY_START_MIN, SCHEDULABLE_DAYS, overlaps, to_minutes
from solver.types import ContractError


def _at(value) -> int:
    """Block bound as minutes; public assignments carry HH:MM strings."""
    return value if isinstance(value, int) else to_minutes(value)


def utilization(placements, rooms, days=None):
    """Per-room {used_min, avail_min, pct}; days scopes the week (None = own window days, empty windows = Mon-Fri)."""
    index = {room["id"]: room for room in rooms}
    unknown = sorted({p["room_id"] for p in placements} - set(index))
    if unknown:
        raise ContractError("Utilization", [f"unknown room {r}" for r in unknown])
    week = list(days) if days is not None else None
    busy: dict = {}
    for p in placements:
        start, end = _at(p["start"]), _at(p["end"])
        if end <= start:
            raise ContractError("Utilization", [f"block ends before it starts: {p}"])
        for (s, e) in busy.get((p["room_id"], p["day"]), ()):
            if overlaps(s, e, start, end):
                raise ContractError("Utilization", [f"overlap in {p['room_id']} day {p['day']}"])
        busy.setdefault((p["room_id"], p["day"]), []).append((start, end))
    out = {}
    for room_id, room in index.items():
        windows = room.get("windows") or []
        if windows:
            room_days = sorted({d for w in windows for d in w.get("days", ())})
            if week is not None:
                room_days = [d for d in room_days if d in week]
        else:
            room_days = list(week) if week is not None else list(SCHEDULABLE_DAYS)
        used = sum(e - s for (r, _), blocks in busy.items() if r == room_id for (s, e) in blocks)
        avail = (DAY_END_MIN - DAY_START_MIN) * len(room_days)
        out[room_id] = {"used_min": used, "avail_min": avail, "pct": used * 100.0 / avail if avail else 0.0}
    return out


def summary(util):
    """One report line: {rooms_used, rooms_empty, mean_pct, min_room}."""
    if not util:
        return {"rooms_used": 0, "rooms_empty": 0, "mean_pct": 0.0, "min_room": None}
    used = sum(1 for v in util.values() if v["used_min"] > 0)
    return {"rooms_used": used, "rooms_empty": len(util) - used,
            "mean_pct": sum(v["pct"] for v in util.values()) / len(util),
            "min_room": min(util, key=lambda r: (util[r]["pct"], r))}

"""A5 S6 — export implementation (A3 calls build() stub only)."""
from __future__ import annotations

import csv
import io

DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def build(assignments, version="draft") -> dict:
    """Published-only gate lives with caller; build() just shapes rows."""
    rows = [{"session": a.get("session_id"), "day": a.get("day"),
             "start": a.get("start"), "end": a.get("end"),
             "room": a.get("room_id")} for a in assignments]
    return {"version": version, "rows": rows}


def to_csv(assignments, version="draft") -> str:
    """Real CSV text from solver-shaped assignments; empty input yields headers only."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["session", "day", "start", "end", "room", "version"])
    for row in build(assignments, version=version)["rows"]:
        day = row["day"]
        writer.writerow([
            row["session"],
            DAY_NAMES[day] if isinstance(day, int) and 0 <= day <= 6 else day,
            row["start"], row["end"], row["room"], version,
        ])
    return buffer.getvalue()

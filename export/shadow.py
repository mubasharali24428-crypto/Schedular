"""A5 P20 — shadow compare: manual timetable vs solver output. Pure, no Django/I/O."""
from __future__ import annotations

_DAYS = {d: i for i, d in enumerate(["mon", "tue", "wed", "thu", "fri", "sat", "sun"])}


def _day(d):
    return d if isinstance(d, int) else _DAYS[str(d).strip().lower()[:3]]


def _hhmm(t):
    h, m = str(t).strip().split(":")
    return f"{int(h):02d}:{int(m):02d}"


def _norm(r):
    return {"session_id": r.get("session_id", r.get("session")), "day": _day(r["day"]),
            "start": _hhmm(r["start"]), "end": _hhmm(r["end"]),
            "room_id": r.get("room_id", r.get("room"))}


def _group(rows):
    g = {}
    for r in (_norm(x) for x in rows):
        g.setdefault(r["session_id"], []).append(r)
    return {k: sorted(v, key=lambda d: (d["day"], d["start"], d["end"], d["room_id"]))
            for k, v in g.items()}


def _reason(a, b):
    if [r["day"] for r in a] != [r["day"] for r in b]:
        return "day_move"
    if [(r["start"], r["end"]) for r in a] != [(r["start"], r["end"]) for r in b]:
        return "slot_shift"
    return "room_swap"


def compare(manual, solved, conflicts):
    """Diff manual vs solved rows ([{session_id, day, start, end, room_id}], day int
    or name, either row-key spelling). Sessions compare as sorted block lists, so
    split sessions (2+ blocks) never collapse. Returns {matched[], moved[] (each
    {session_id, from[], to[], reason}), missing[], extra[], manual_conflicts[]
    (verbatim), notes[]} — deterministic, session_id-sorted."""
    m, s = _group(manual), _group(solved)
    matched = sorted(k for k in m if k in s and m[k] == s[k])
    moved = [{"session_id": k, "from": m[k], "to": s[k], "reason": _reason(m[k], s[k])}
             for k in sorted(m.keys() & s.keys()) if m[k] != s[k]]
    missing = sorted(m.keys() - s.keys())
    extra = sorted(s.keys() - m.keys())
    notes = [f"{len(matched)} matched, {len(moved)} moved, {len(missing)} missing, "
             f"{len(extra)} extra, {len(conflicts)} solver conflict(s)"]
    return {"matched": matched, "moved": moved, "missing": missing,
            "extra": extra, "manual_conflicts": list(conflicts), "notes": notes}

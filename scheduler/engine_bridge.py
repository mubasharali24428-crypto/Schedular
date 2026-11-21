"""Engine-backed answers for the assistant: question -> engine call -> facts + chart.

The model never computes a timetable fact here. This module detects what the
caller is asking about, runs the same engine the UI pages run (published
snapshot reads, utilisation, clash scan, or a dry-run solve), and returns a
deterministic English summary plus an `ai.visuals` chart spec. The chat gets
those facts as read-only context and rephrases them.

Read-only by construction: nothing here writes a row. A dry run is labelled as
such and applying it still happens through Reschedule / Publish.
"""
from __future__ import annotations

import json
import logging
import re

from ai import visuals
from scheduler import services

log = logging.getLogger(__name__)

KINDS = ("utilisation", "capacity", "clashes", "grid", "solve", "availability")

_CLASHES = re.compile(r"\b(clash|conflict|double[-\s]?book|overlap)", re.I)
_UTILISATION = re.compile(r"\b(utilis|utiliz|occupan|busy|usage|load factor)", re.I)
_CAPACITY = re.compile(r"\b(capacity|empty seats?|free seats?|spare|wasted)\w*", re.I)
_GRID = re.compile(r"\b(week grid|grid view|timetable grid)\b", re.I)
_SOLVE = re.compile(
    r"\b(generate|regenerate|build|rebuild|re-?run|re-?solve|solve|redraft|produce)\b"
    r".{0,60}\b(timetable|schedule|week|plan)\b", re.I)
_SLOT_WORDS = re.compile(
    r"\b(room|rooms|teacher|teachers|slot|slots|available|availability|free|busy|"
    r"class|classes|lecture|lectures|teach|teaches|teaching|book|booked)\b", re.I)
# C1: "why" aimed at a session code is an explain question; a bare "why" is
# ordinary chat and never touches the engine.
_EXPLAIN = re.compile(r"\bwhy\b", re.I)
_CODE_LIKE = re.compile(r"\b[A-Za-z]{1,6}[-_ ]?\d{1,4}\b")

_DAY_WORDS = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2, "weds": 2, "thursday": 3, "thu": 3,
    "thur": 3, "thurs": 3, "friday": 4, "fri": 4, "saturday": 5,
    "sat": 5, "sunday": 6, "sun": 6,
}
_DAY_PATTERN = "|".join(sorted(_DAY_WORDS, key=len, reverse=True))
_DAY_RE = re.compile(r"\b(" + _DAY_PATTERN + r")s?\b", re.I)
_DAY_RANGE_RE = re.compile(
    r"\b(?:from\s+|between\s+)?(" + _DAY_PATTERN + r")s?\s*"
    r"(?:to|until|till|through|thru|and|[-–])\s*(" + _DAY_PATTERN + r")s?\b", re.I)
_TIME_12 = re.compile(r"\b(1[0-2]|0?[1-9])(?::([0-5]\d))?\s*([ap])\.?\s*m\b", re.I)
_TIME_24 = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_DURATION = re.compile(r"\bfor\s+(\d{1,3})\s*(?:min|minutes|hours?)\b", re.I)
_STOPWORDS = {
    "the", "and", "any", "are", "can", "could", "would", "please", "there",
    "which", "what", "when", "where", "who", "whom", "why", "how", "have",
    "has", "does", "did", "this", "that", "these", "those", "with", "from",
    "for", "how", "need", "want", "find", "show", "give", "tell", "about",
    "available", "availability", "free", "busy", "slot", "slots", "room",
    "rooms", "teacher", "teachers", "teach", "teaches", "teaching", "class",
    "classes", "lecture", "lectures", "book", "booked", "language", "course",
    "courses", "session", "sessions", "time", "day", "monday", "tuesday",
    "wednesday", "thursday", "friday", "saturday", "sunday", "morning",
    "afternoon", "evening", "am", "pm", "yes", "not", "but", "get", "make",
}

_DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_DAY_START_MIN = 8 * 60
_DAY_END_MIN = 18 * 60
_SCHEDULABLE_DAYS = (0, 1, 2, 3, 4)


def parse_day_range(text: str):
    """(start_day, end_day) from 'from monday to wednesday', or None.

    Order is normalised (a reversed range is read as written, then swapped) so
    the printable page always has a column order.
    """
    match = _DAY_RANGE_RE.search(text or "")
    if not match:
        return None
    start = _DAY_WORDS[match.group(1).lower()]
    end = _DAY_WORDS[match.group(2).lower()]
    return (start, end) if start <= end else (end, start)


def parse_day(text: str):
    """The weekday a question names (0 = Monday), or None."""
    match = _DAY_RE.search(text or "")
    return _DAY_WORDS[match.group(1).lower()] if match else None


def parse_slot(text: str):
    """(day, 'HH:MM', duration_min, assumed_duration) from a question, or None.

    Needs a weekday AND a clock time; a bare time is not enough to talk about
    a recurring week, and guessing "today" would make the answer look certain
    about the wrong day.
    """
    day_match = _DAY_RE.search(text or "")
    if not day_match:
        return None
    day = _DAY_WORDS[day_match.group(1).lower()]
    time_match = _TIME_12.search(text)
    if time_match:
        hour = int(time_match.group(1)) % 12
        if time_match.group(3).lower() == "p":
            hour += 12
        minute = int(time_match.group(2) or 0)
    else:
        time_match = _TIME_24.search(text)
        if not time_match:
            return None
        hour, minute = int(time_match.group(1)), int(time_match.group(2))
    duration, assumed = 60, True
    duration_match = _DURATION.search(text)
    if duration_match:
        value = int(duration_match.group(1))
        duration = value * 60 if "hour" in duration_match.group(0).lower() else value
        assumed = False
    return day, f"{hour:02d}:{minute:02d}", duration, assumed


def detect(question: str) -> str | None:
    """The engine topic a natural-language question is asking about, or None.

    Deliberately conservative: only a recognised topic word (or a solve verb
    aimed at the timetable) triggers an engine call, so ordinary chat is not
    answered from unrelated data.
    """
    text = question or ""
    if _EXPLAIN.search(text) and _CODE_LIKE.search(text):
        return "explain"
    if _CLASHES.search(text):
        return "clashes"
    if _UTILISATION.search(text):
        return "utilisation"
    if _CAPACITY.search(text):
        return "capacity"
    if _GRID.search(text):
        return "grid"
    if _SLOT_WORDS.search(text) and (parse_slot(text) or parse_day(text) is not None):
        return "availability"
    if _SOLVE.search(text):
        return "solve"
    return None


# --- snapshot reads -----------------------------------------------------------


def _snapshot(user):
    """(label, rows) for the caller's latest published version, or (None, None).

    Mirrors the export scope: an unrestricted reader sees the global-latest
    published version; a department reader sees only their own version's rows
    for sessions they may read; a caller with no resolvable department sees
    nothing (fail closed).
    """
    from scheduler.views_ui import _saved_assignments  # lazy: views import services

    scope = services.department_scope(user)
    if scope == "":
        return None, None
    label, rows = _saved_assignments(department=scope or None)
    if rows and scope is not None:
        visible = set(services.visible_sessions(user).values_list("code", flat=True))
        rows = [row for row in rows if row["session_id"] in visible]
    return label, rows


def _room_payloads():
    from scheduler.models import Room

    rooms = list(Room.objects.exclude(type="meeting").prefetch_related("window_rows"))
    payloads = [{"id": room.code,
                 "windows": [w.to_contract() for w in room.window_rows.all()]}
                for room in rooms]
    names = {room.code: room.name for room in rooms}
    return rooms, payloads, names


def visual_spec(user, kind: str, query: str = ""):
    """Build a chart spec for `kind` from the caller's published snapshot.

    The single implementation behind the Visualise toolbar, the downloads and
    the bridge: same numbers everywhere. None when there is nothing to draw.
    """
    from scheduler import analytics
    from scheduler.models import Session
    from scheduler.views_ui import build_weekgrid
    from solver.util import summary as util_summary
    from solver.util import utilization

    if kind not in (*KINDS, "grid"):
        return None
    scope = services.department_scope(user)
    if scope == "":
        return None
    label, saved = _snapshot(user)
    if not saved:
        return None
    _rooms, payloads, names = _room_payloads()
    try:
        if kind == "utilisation":
            util = utilization(saved, payloads)
            threshold = visuals.parse_threshold(query)
            bounds = {}
            if threshold:
                bounds = ({"max_pct": threshold["value"]} if threshold["op"] == "max"
                          else {"min_pct": threshold["value"]})
            return visuals.utilisation_chart(util, util_summary(util), names=names, **bounds)
        if kind == "capacity":
            return visuals.capacity_chart(
                analytics.utilization_report(department=scope or None))
        if kind == "grid":
            types = {room.code: room.type for room in _rooms}
            courses = {s.code: s.course for s in Session.objects.all()}
            grid = build_weekgrid(saved, courses, types, room_names=names)
            return visuals.weekgrid_visual(grid, title=f"Week grid · {label}")
        if kind == "clashes":
            report = analytics.utilization_report(department=scope or None)
            unassigned = report.get("unassigned", {}).get("count", 0)
            return visuals.clash_chart(saved, unassigned=unassigned, label=label)
    except Exception:  # engine data drifted: no chart beats a wrong one
        log.exception("visual spec failed for %s", kind)
    return None




# --- explain one block (C1) ---------------------------------------------------


def _explain_answer(user, scope, question):
    """Deterministic 'why is S101 ...' answer over the caller's newest draft —
    the F1 explainability sweep through chat. Read-only: drafts only (D2),
    and every refusal is an honest sentence, never a guessed explanation."""
    from scheduler.models_version import TimetableVersion
    from scheduler.services import explain_block

    # visible_sessions_safe yields code strings (flat=True), not tuples.
    codes = sorted(set(visible_sessions_safe(user)), key=len, reverse=True)
    text = question or ""
    session_id = next((code for code in codes
                       if re.search(rf"\b{re.escape(code)}\b", text, re.I)), None)
    if session_id is None:
        return {"kind": "explain", "label": None, "spec": None,
                "summary": ("No matching session code in your scope. Ask with the "
                            "code, e.g. 'why is S101 at 09:00'."),
                "facts": {"matched_session": None}}
    drafts = TimetableVersion.objects.filter(state="draft")
    if scope:
        drafts = drafts.filter(department=scope)
    draft = drafts.order_by("-created_at").first()
    if draft is None:
        return {"kind": "explain", "label": None, "spec": None,
                "summary": (f"{session_id} matched, but there is no draft to explain — "
                            "explanations run against a draft; published snapshots are "
                            "immutable. Open the draft editor and ask there."),
                "facts": {"matched_session": session_id, "draft": None}}
    result = explain_block(draft, session_id, None)
    if not result.get("ok"):
        return {"kind": "explain", "label": None, "spec": None,
                "summary": result["error"],
                "facts": {"matched_session": session_id, "draft": draft.pk}}
    block = result["block"]
    alternatives = result["alternatives"]
    nearest = alternatives[0] if alternatives else None
    summary = (f"{session_id} ({block['course']}) sits {block['day_name']} "
               f"{block['start']}-{block['end']} in {block['room_id']}. "
               + (f"{result['total_alternatives']} legal alternative slot(s) exist; nearest: "
                  f"{nearest['day_name']} {nearest['start']} in {nearest['room']} — the full "
                  "per-room sweep is on the draft's Explain page."
                  if nearest else
                  "No legal alternative slot exists this week — the block is grid-locked."))
    return {"kind": "explain", "label": f"{draft.semester}/{draft.department} draft #{draft.pk}",
            "spec": None, "summary": summary,
            "facts": {"matched_session": session_id, "draft": draft.pk,
                      "url": f"/drafts/{draft.pk}/explain/", "saved": False,
                      "alternatives_shown": len(alternatives),
                      "total_alternatives": result["total_alternatives"]}}


def visible_sessions_safe(user):
    """visible_sessions without the HTTP assumption — guests see nothing."""
    try:
        return services.visible_sessions(user).values_list("code", flat=True)
    except Exception:
        log.exception("visible_sessions failed in the explain path")
        return []

# --- dry-run solve ------------------------------------------------------------


def _solve_payload(user, scope):
    """The solver request for the caller's scope, read-only."""
    from scheduler.assignments_api import solver_request_from_db

    payload = solver_request_from_db(scope or None)
    if scope is not None:
        visible = set(services.visible_sessions(user).values_list("code", flat=True))
        payload["sessions"] = [row for row in payload["sessions"] if row["id"] in visible]
    payload["change_requests"] = []  # a dry run does not apply the pending queue
    return payload


def _solve_answer(user, scope):
    from solver.engine import solve_current
    from solver.util import summary as util_summary
    from solver.util import utilization

    payload = _solve_payload(user, scope)
    if not payload["sessions"]:
        return {
            "kind": "solve", "label": "dry run", "spec": None,
            "summary": "There are no sessions stored yet, so there is nothing to solve.",
            "facts": {"sessions": 0},
        }
    result = solve_current(payload)
    assignments = result.get("assignments") or []
    conflicts = result.get("conflicts") or []
    placed = {row["session_id"] for row in assignments}
    codes: dict[str, int] = {}
    for row in conflicts:
        code = row.get("code") or "conflict"
        codes[code] = codes.get(code, 0) + 1
    _rooms, room_payloads, names = _room_payloads()
    spec = None
    mean_pct = 0
    try:
        util = utilization(assignments, room_payloads)
        summary = util_summary(util)
        mean_pct = round(summary["mean_pct"], 1)
        spec = visuals.utilisation_chart(util, summary, names=names)
        spec["title"] = "Dry-run room utilisation"
        spec["subtitle"] += " · nothing saved"
    except Exception:
        log.exception("dry-run utilisation failed")
        spec = None
    scope_label = scope or "whole institution"
    unplaced = len(payload["sessions"]) - len(placed)
    summary = (
        f"Dry run over {len(payload['sessions'])} sessions ({scope_label}): "
        f"{len(assignments)} placements covering {len(placed)} sessions, "
        f"{max(unplaced, 0)} unplaced, solver score {result.get('score', 0)}. "
        f"Mean room utilisation {mean_pct:.0f}%. "
        "Nothing was saved — review it in Reschedule to create a draft, then publish.")
    if codes:
        summary += " Conflicts: " + ", ".join(f"{code} ×{n}" for code, n in sorted(codes.items())) + "."
    sample = [row.get("detail") for row in conflicts[:3] if row.get("detail")]
    return {
        "kind": "solve",
        "label": "dry run",
        "spec": spec,
        "summary": summary,
        "facts": {
            "scope": scope_label,
            "sessions": len(payload["sessions"]),
            "placements": len(assignments),
            "sessions_placed": len(placed),
            "unplaced": max(unplaced, 0),
            "score": result.get("score", 0),
            "conflict_codes": codes,
            "conflict_samples": sample,
            "mean_room_utilisation_pct": mean_pct,
            "saved": False,
        },
    }


# --- slot availability --------------------------------------------------------


def _minutes(hhmm: str) -> int:
    hours, _, minutes = (hhmm or "0:0").partition(":")
    return int(hours) * 60 + int(minutes or 0)


def _overlaps(a_start, a_end, b_start, b_end) -> bool:
    return _minutes(a_start) < _minutes(b_end) and _minutes(b_start) < _minutes(a_end)


def _add_minutes(hhmm: str, delta: int) -> str:
    total = min(_minutes(hhmm) + delta, 23 * 60 + 59)
    return f"{total // 60:02d}:{total % 60:02d}"


def _window_covers(room, day: int, start: str, end: str) -> bool:
    """Room windows say when it may be used; no windows = Mon-Fri 08:00-18:00
    (the solver's own fallback), so the answer matches what a solve would accept."""
    windows = list(room.window_rows.all())
    if not windows:
        return (day in _SCHEDULABLE_DAYS
                and _minutes(start) >= _DAY_START_MIN and _minutes(end) <= _DAY_END_MIN)
    return any(day in (w.days or [])
               and _minutes(w.start) <= _minutes(start) and _minutes(w.end) >= _minutes(end)
               for w in windows)


def _keywords(question: str) -> list[str]:
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9+#-]{2,}", question or "")
    return [token.lower() for token in tokens if token.lower() not in _STOPWORDS]


def _availability_answer(user, scope, question):
    from scheduler.models import Room

    parsed = parse_slot(question)
    if parsed is None:
        return None
    day, start, duration, assumed = parsed
    end = _add_minutes(start, duration)
    label, rows = _snapshot(user)
    if not rows:
        return {
            "kind": "availability", "label": None, "spec": None,
            "summary": ("Nothing is published yet, so there is no timetable to check "
                        "availability against. Publish a draft first and ask again."),
            "facts": {"published": False, "slot": {"day": _DAY_NAMES[day], "start": start, "end": end}},
        }

    rooms = list(Room.objects.exclude(type="meeting").prefetch_related("window_rows").order_by("code"))
    busy_rooms = {row["room_id"] for row in rows
                  if row["day"] == day and _overlaps(start, end, row["start"], row["end"])}
    free_rooms = [room for room in rooms
                  if room.code not in busy_rooms
                  and _window_covers(room, day, start, end)]

    sessions = list(services.visible_sessions(user).exclude(teacher=""))
    teacher_by_session = {s.code: s.teacher for s in sessions}
    busy_teachers = {teacher_by_session[row["session_id"]] for row in rows
                     if row["day"] == day and _overlaps(start, end, row["start"], row["end"])
                     and row["session_id"] in teacher_by_session}
    every_teacher = sorted({s.teacher for s in sessions if s.teacher})
    free_teachers = [name for name in every_teacher if name not in busy_teachers]

    placement = {}
    for row in rows:
        placement.setdefault(row["session_id"], row)
    keywords = _keywords(question)
    matches = []
    for session in sessions:
        haystack = f"{session.code} {session.course}".lower()
        if keywords and any(word in haystack for word in keywords):
            placed = placement.get(session.code)
            matches.append({
                "code": session.code, "course": session.course,
                "teacher": session.teacher or "unassigned",
                "placed": (f"{_DAY_NAMES[placed['day']]} {placed['start']}–{placed['end']} "
                           f"in {placed['room_id']}" if placed else "not placed"),
            })
        if len(matches) >= 8:
            break

    slot = {"day": _DAY_NAMES[day], "start": start, "end": end,
            "duration_min": duration, "assumed_duration": assumed}
    facts = {
        "published_snapshot": label,
        "slot": slot,
        "published_placements": len(rows),
        "visible_sessions": len(sessions),
        "rooms_total": len(rooms),
        "rooms_free": len(free_rooms),
        "free_rooms": [room.code for room in free_rooms[:12]],
        "teachers_total": len(every_teacher),
        "teachers_free": len(free_teachers),
        "free_teachers": free_teachers[:12],
        "busy_teachers": sorted(busy_teachers)[:12],
        "keywords": keywords,
        "course_matches": matches,
        "saved": True,
    }
    summary = (
        f"{_DAY_NAMES[day]} {start}–{end}"
        + (" (60 minutes assumed)" if assumed else "")
        + f", published snapshot {label}: {len(free_rooms)} of {len(rooms)} rooms free "
          f"and {len(free_teachers)} of {len(every_teacher)} teachers free. "
        + (f"Free rooms include {', '.join(room.code for room in free_rooms[:8])}. "
           if free_rooms else "No room is free in that slot. ")
        + ("No teacher is free in that slot. " if not free_teachers else "")
    )
    if len(rows) < len(sessions) / 2:
        summary += (f"The published snapshot holds only {len(rows)} placed blocks for "
                    f"{len(sessions)} visible sessions, so this reflects the published "
                    "week — a newer draft may already differ. ")
    if keywords:
        if matches:
            summary += ("Matching courses: "
                        + "; ".join(f"{m['code']} {m['course']} ({m['teacher']}, {m['placed']})"
                                    for m in matches[:4]) + ".")
        else:
            summary += (f"No stored course matches {' / '.join(keywords)}; "
                        "the catalogue is in the data digest.")
    spec = {
        "kind": "stat",
        "title": f"Availability · {_DAY_NAMES[day]} {start}",
        "subtitle": f"{label} · {duration} min" + (" assumed" if assumed else ""),
        "stats": [
            {"label": "Rooms free", "value": f"{len(free_rooms)} of {len(rooms)}"},
            {"label": "Teachers free", "value": f"{len(free_teachers)} of {len(every_teacher)}"},
            # The snapshot may be sparse; keep that visible in the chart itself
            # instead of trusting the model to repeat the caveat.
            {"label": "Published placements", "value": f"{len(rows)} of {len(sessions)} sessions"},
        ],
        "rows": [], "total": 0, "shown": 0,
    }
    return {"kind": "availability", "label": label, "spec": spec,
            "summary": summary, "facts": facts}


def _free_intervals(room, day: int, blocks):
    """Room-local free ranges on `day`: windows minus placed blocks."""
    if room.window_rows.all():
        windows = [(w.start, w.end) for w in room.window_rows.all() if day in (w.days or [])]
    elif day in _SCHEDULABLE_DAYS:
        windows = [("08:00", "18:00")]
    else:
        windows = []
    # Overlapping windows (e.g. a "freshers" and a "seniors" row that overlap)
    # would otherwise repeat the same ground; merge them before subtracting.
    merged = []
    for start, end in sorted(((_minutes(a), _minutes(b)) for a, b in windows)):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    free = []
    for start, end in merged:
        cursor, stop = start, end
        for b_start, b_end in sorted((_minutes(b["start"]), _minutes(b["end"])) for b in blocks):
            if b_end <= cursor or b_start >= stop:
                continue
            if b_start > cursor:
                free.append((cursor, b_start))
            cursor = max(cursor, b_end)
        if cursor < stop:
            free.append((cursor, stop))
    return [(f"{a // 60:02d}:{a % 60:02d}", f"{b // 60:02d}:{b % 60:02d}")
            for a, b in free if b - a >= 30]


def _day_availability_answer(user, scope, question, day):
    from scheduler.models import Room

    label, rows = _snapshot(user)
    if not rows:
        return {
            "kind": "availability", "label": None, "spec": None,
            "summary": ("Nothing is published yet, so there is no timetable to check "
                        "availability against. Publish a draft first and ask again."),
            "facts": {"published": False, "day": _DAY_NAMES[day]},
        }
    rows_by_room = {}
    for row in rows:
        if row["day"] == day:
            rows_by_room.setdefault(row["room_id"], []).append(row)
    rooms = list(Room.objects.exclude(type="meeting").prefetch_related("window_rows").order_by("code"))
    sample, open_rooms, total_minutes = [], 0, 0
    patterns: dict[str, list[str]] = {}
    for room in rooms:
        free = _free_intervals(room, day, rows_by_room.get(room.code, []))
        if not free:
            continue
        open_rooms += 1
        text = " · ".join(f"{a}–{b}" for a, b in free)
        total_minutes += sum(_minutes(b) - _minutes(a) for a, b in free)
        patterns.setdefault(text, []).append(room.code)
        if len(sample) < 12:
            sample.append({"room": room.code, "free": text})
    sessions = services.visible_sessions(user).exclude(teacher="")
    day_blocks = sum(1 for row in rows if row["day"] == day)
    hours = round(total_minutes / 60, 1)
    facts = {
        "published_snapshot": label,
        "day": _DAY_NAMES[day],
        "rooms_total": len(rooms),
        "rooms_with_free_time": open_rooms,
        "free_room_hours": hours,
        "published_blocks_that_day": day_blocks,
        "sessions_visible": sessions.count(),
        "published_placements": len(rows),
        "free_slots": sample,
        "free_patterns": [{"free": text, "rooms": len(codes), "examples": codes[:3]}
                          for text, codes in sorted(patterns.items(), key=lambda kv: -len(kv[1]))],
        "saved": True,
    }
    summary = (
        f"{_DAY_NAMES[day]}, published snapshot {label}: {open_rooms} of {len(rooms)} "
        f"rooms have free time, {hours} room-hours in total, with {day_blocks} placed "
        f"blocks that day. Free-time patterns: "
        + "; ".join(f"{text} ({len(codes)} rooms)" for text, codes in
                    sorted(patterns.items(), key=lambda kv: -len(kv[1]))[:5]) + ". "
    )
    if len(rows) < sessions.count() / 2:
        summary += (f"The published snapshot holds only {len(rows)} placed blocks for "
                    f"{sessions.count()} visible sessions, so this reflects the published "
                    "week — a newer draft may already differ. ")
    spec = {
        "kind": "stat",
        "title": f"Availability · {_DAY_NAMES[day]}",
        "subtitle": f"{label} · free time per room window",
        "stats": [
            {"label": "Rooms with free time", "value": f"{open_rooms} of {len(rooms)}"},
            {"label": "Free room-hours", "value": f"{hours:g}"},
            {"label": "Published blocks that day", "value": str(day_blocks)},
        ],
        "rows": [], "total": 0, "shown": 0,
    }
    return {"kind": "availability", "label": label, "spec": spec,
            "summary": summary, "facts": facts}


def range_schedule(user, start: int, end: int):
    """Per-room, per-day free ranges for a printable schedule, or None.

    One implementation for the chat answer and the print page, so the link in
    the chat cannot disagree with the sheet it opens.
    """
    from scheduler.models import Room

    label, rows = _snapshot(user)
    if not rows:
        return None
    days = list(range(start, end + 1))
    blocks: dict[tuple, list] = {}
    for row in rows:
        if row["day"] in days:
            blocks.setdefault((row["day"], row["room_id"]), []).append(row)
    rooms = list(Room.objects.exclude(type="meeting").prefetch_related("window_rows").order_by("code"))
    table, total_minutes = [], 0
    for room in rooms:
        cells = []
        for day in days:
            free = _free_intervals(room, day, blocks.get((day, room.code), []))
            cells.append(" · ".join(f"{a}–{b}" for a, b in free))
            total_minutes += sum(_minutes(b) - _minutes(a) for a, b in free)
        if any(cells):
            table.append({"code": room.code, "name": room.name, "type": room.type,
                          "capacity": room.capacity, "cells": cells})
    day_rows = []
    for index, day in enumerate(days):
        day_rows.append({"day": _DAY_NAMES[day],
                         "rooms_free": sum(1 for row in table if row["cells"][index])})
    return {
        "label": label,
        "days": [{"index": day, "label": _DAY_NAMES[day]} for day in days],
        "rooms": table,
        "day_rows": day_rows,
        "rooms_total": len(rooms),
        "hours": round(total_minutes / 60, 1),
        "published_placements": len(rows),
        "sessions_visible": services.visible_sessions(user).exclude(teacher="").count(),
    }


def _range_availability_answer(user, scope, question, start, end):
    """The chat answer for a printable Monday-to-Wednesday style schedule."""
    from django.urls import reverse

    schedule = range_schedule(user, start, end)
    if schedule is None:
        return {
            "kind": "availability", "label": None, "spec": None,
            "summary": ("Nothing is published yet, so there is no timetable to build a "
                        "schedule from. Publish a draft first and ask again."),
            "facts": {"published": False, "days": []},
        }
    print_url = (reverse("ui:assistant_availability_print")
                 + f"?from={start}&to={end}")
    facts = {
        "published_snapshot": schedule["label"],
        "days": [row["label"] for row in schedule["days"]],
        "day_stats": schedule["day_rows"],
        "rooms_total": schedule["rooms_total"],
        "rooms_with_free_time": len(schedule["rooms"]),
        "free_room_hours": schedule["hours"],
        "published_placements": schedule["published_placements"],
        "sessions_visible": schedule["sessions_visible"],
        "print_url": print_url,
        "saved": True,
    }
    summary = (
        f"Availability {_DAY_NAMES[start]}–{_DAY_NAMES[end]}, published snapshot "
        f"{schedule['label']}: "
        + ", ".join(f"{row['day']} {row['rooms_free']} rooms free" for row in schedule["day_rows"])
        + f"; {schedule['hours']} room-hours in total. A printable schedule is ready at "
          f"{print_url} (open it and use the Print button). "
    )
    if schedule["published_placements"] < schedule["sessions_visible"] / 2:
        summary += (f"The published snapshot holds only {schedule['published_placements']} "
                    f"placed blocks for {schedule['sessions_visible']} visible sessions, so "
                    "this reflects the published week — a newer draft may already differ. ")
    spec = {
        "kind": "stat",
        "title": f"Availability · {_DAY_NAMES[start]}–{_DAY_NAMES[end]}",
        "subtitle": (f"{schedule['label']} · {len(schedule['rooms'])} rooms with free time "
                     "· printable"),
        "stats": [
            {"label": "Rooms with free time", "value": f"{len(schedule['rooms'])} of {schedule['rooms_total']}"},
            {"label": "Free room-hours", "value": f"{schedule['hours']:g}"},
            {"label": "Published blocks", "value": str(schedule["published_placements"])},
        ],
        "rows": [], "total": 0, "shown": 0,
        "print_url": print_url,
    }
    return {"kind": "availability", "label": schedule["label"], "spec": spec,
            "summary": summary, "facts": facts}


# --- catalogue digest ---------------------------------------------------------

DIGEST_MAX_CHARS = 12000


def data_digest(user) -> str:
    """A bounded catalogue of what this workspace actually contains.

    Attached to every turn (not just engine-topic ones): the model previously
    answered "I have no access to rooms or teachers" because its prompt held
    only an optional snapshot. This is read-only text, department-scoped for
    HODs, and capped so a large faculty cannot inflate a request.
    """
    from scheduler.models import Room

    scope = services.department_scope(user)
    if scope == "":
        return ""
    sessions = services.visible_sessions(user)
    rooms = list(Room.objects.exclude(type="meeting").order_by("code"))
    teacher_names = sorted({name for name in sessions.values_list("teacher", flat=True) if name})
    courses = sorted({(s.code, s.course, s.teacher or "unassigned")
                      for s in sessions.only("code", "course", "teacher")})
    lines = [
        "DATA DIGEST (real rows from this database, generated this turn; read-only):",
        f"counts: rooms {len(rooms)}, teachers {len(teacher_names)}, sessions {sessions.count()}, "
        f"course entries {len(courses)}.",
    ]
    label, _rows = _snapshot(user)
    from scheduler.models_version import TimetableVersion

    versions = TimetableVersion.objects.all()
    if scope is not None:
        versions = versions.filter(department=scope)
    published = versions.filter(state="published").order_by("-id").first()
    draft = versions.filter(state="draft").order_by("-id").first()
    if published is None:
        lines.append("published snapshot: none.")
    else:
        lines.append(f"published snapshot: {label} "
                     f"({published.assignments.count()} placement rows, "
                     f"updated {published.updated_at:%Y-%m-%d %H:%M}).")
    if draft is not None:
        newer = (published is not None and draft.updated_at > published.updated_at)
        lines.append(f"newest draft: {draft.semester}/{draft.department} "
                     f"({draft.assignments.count()} placement rows, "
                     f"updated {draft.updated_at:%Y-%m-%d %H:%M})"
                     + (" — newer than the published snapshot." if newer else "."))
    if rooms:
        lines.append("rooms (code · name · type · capacity · home dept):")
        lines.extend(f"- {room.code} · {room.name or room.code} · {room.type} · "
                     f"{room.capacity} · {room.home_dept or 'shared'}"
                     for room in rooms[:120])
    if teacher_names:
        lines.append("teachers: " + ", ".join(teacher_names[:120]) + ".")
    if courses:
        lines.append("courses (code · title · teacher):")
        lines.extend(f"- {code} · {title} · {teacher}" for code, title, teacher in courses[:200])
    text = "\n".join(lines)
    if len(text) > DIGEST_MAX_CHARS:
        text = text[:DIGEST_MAX_CHARS] + "\n… (digest truncated)"
    return text


# --- public entry point -------------------------------------------------------


def answer(user, question: str):
    """{kind, label, summary, facts, spec} for an engine-topic question, else None."""
    kind = detect(question)
    if kind is None:
        return None
    scope = services.department_scope(user)
    if scope == "":
        return None
    try:
        if kind == "explain":
            return _explain_answer(user, scope, question)
        if kind == "solve":
            return _solve_answer(user, scope)
        if kind == "availability":
            day_range = parse_day_range(question)
            if day_range:
                return _range_availability_answer(user, scope, question, *day_range)
            day = parse_day(question)
            if parse_slot(question) is None and day is not None:
                return _day_availability_answer(user, scope, question, day)
            return _availability_answer(user, scope, question)
        label, rows = _snapshot(user)
        if not rows:
            return {
                "kind": kind, "label": None, "spec": None,
                "summary": ("Nothing is published yet, so there is no snapshot to "
                            "measure. Publish a draft first and ask again."),
                "facts": {"published": False},
            }
        spec = visual_spec(user, kind, query=question)
        return {
            "kind": kind, "label": label, "spec": spec,
            "summary": _summary_from_spec(kind, label, spec),
            "facts": _facts_from_spec(kind, label, spec),
        }
    except Exception:
        log.exception("engine bridge failed for %s", kind)
        return None


def _facts_from_spec(kind, label, spec):
    facts = {"published_snapshot": label, "saved": True}
    if not spec:
        return facts
    if kind in ("utilisation", "capacity"):
        facts["rows"] = [{"room": row["label"], "value": row["value"],
                          "display": row["display"]} for row in spec.get("rows", [])[:8]]
        facts["subtitle"] = spec.get("subtitle", "")
        facts["rooms_shown"] = spec.get("shown")
        facts["rooms_total"] = spec.get("total")
    elif kind == "clashes":
        facts["stats"] = {row["label"]: row["value"] for row in spec.get("stats", [])}
    elif kind == "grid":
        facts["blocks"] = len((spec.get("grid") or {}).get("blocks") or [])
    return facts


def _summary_from_spec(kind, label, spec):
    if not spec:
        return f"Published snapshot {label}: the engine returned no data for this question."
    if kind == "utilisation":
        rows = spec.get("rows") or []
        top = ", ".join(f"{r['label']} {r['display']}" for r in rows[:3]) or "none"
        return (f"Published snapshot {label}: {spec.get('subtitle', '')}. "
                f"Busiest rooms: {top}.")
    if kind == "capacity":
        rows = spec.get("rows") or []
        top = ", ".join(f"{r['label']} {r['display']}" for r in rows[:3]) or "none"
        return (f"Published snapshot {label}: {spec.get('subtitle', '')}. "
                f"Most spare capacity: {top}.")
    if kind == "clashes":
        stats = {row["label"]: row["value"] for row in spec.get("stats", [])}
        return (f"Published snapshot {label}: {stats.get('Double-bookings', '0')} "
                f"double-bookings across {stats.get('Rooms affected', '0')} rooms; "
                f"{stats.get('Sessions unplaced', '0')} sessions unplaced.")
    if kind == "grid":
        blocks = len((spec.get("grid") or {}).get("blocks") or [])
        return f"Published snapshot {label}: {blocks} placed blocks in the week grid."
    return f"Published snapshot {label}."


def context(result) -> str:
    """Prompt context: the engine's facts, with the no-write rule spelled out."""
    if not result:
        return ""
    return (
        "ENGINE RESULT (read-only, computed by the scheduler engine before this "
        "reply; the model must not invent or recompute any number):\n"
        + json.dumps({"kind": result["kind"], "snapshot": result.get("label"),
                      "summary": result["summary"], "facts": result.get("facts") or {}},
                     ensure_ascii=False)
        + "\nUse only these facts. This turn did NOT change the timetable: a dry run "
          "saves nothing, and applying or publishing is a separate admin action in "
          "Reschedule / Publish. Do not claim anything was saved, applied or published. "
          "Do not refuse with 'I cannot generate or change a timetable': the engine has "
          "already produced this result for the turn. Open with one sentence naming what "
          "the engine found (snapshot or dry run), then summarise the facts. If the summary "
          "says the published snapshot is sparse (fewer placed blocks than visible sessions) "
          "or that a newer draft exists, repeat that caveat so the reader is not misled. "
          "If the facts include print_url, tell the user the printable schedule is ready "
          "and quote that path exactly as given: it is a relative path on this site, so "
          "never add a domain (example.com and the like) and never alter the query string. "
          "Do not say you cannot generate schedules."
    )

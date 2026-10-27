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

KINDS = ("utilisation", "capacity", "clashes", "grid", "solve")

_CLASHES = re.compile(r"\b(clash|conflict|double[-\s]?book|overlap)", re.I)
_UTILISATION = re.compile(r"\b(utilis|utiliz|occupan|busy|usage|load factor)", re.I)
_CAPACITY = re.compile(r"\b(capacity|empty seats?|free seats?|spare|wasted)\w*", re.I)
_GRID = re.compile(r"\b(week grid|grid view|timetable grid)\b", re.I)
_SOLVE = re.compile(
    r"\b(generate|regenerate|build|rebuild|re-?run|re-?solve|solve|redraft|produce)\b"
    r".{0,60}\b(timetable|schedule|week|plan)\b", re.I)

_DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def detect(question: str) -> str | None:
    """The engine topic a natural-language question is asking about, or None.

    Deliberately conservative: only a recognised topic word (or a solve verb
    aimed at the timetable) triggers an engine call, so ordinary chat is not
    answered from unrelated data.
    """
    text = question or ""
    if _CLASHES.search(text):
        return "clashes"
    if _UTILISATION.search(text):
        return "utilisation"
    if _CAPACITY.search(text):
        return "capacity"
    if _GRID.search(text):
        return "grid"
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
        if kind == "solve":
            return _solve_answer(user, scope)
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
          "the engine found (snapshot or dry run), then summarise the facts."
    )

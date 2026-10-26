"""Phase 5.4/5.5 — analytics over existing rows; read-only, no new writes.

`utilization_report` reads the latest published snapshot the way exports do
(saved Assignment rows, never a re-solve); `request_analytics` reads the
ChangeRequest queue. Both return plain dicts a page or a CSV can render, and
both are computed here — not in a view — so an API caller or a management
command gets the same numbers the page shows.
"""
from __future__ import annotations

from datetime import timedelta
import csv
import io
from statistics import median as statistical_median

from django.db.models import Avg

from scheduler.models import ChangeRequest, Room, Session
from scheduler.models_version import TimetableVersion

# The solver/grid week: Mon-Fri, 08:00-18:00 (grid.py START/END, STEP).
WEEK_MINUTES_PER_ROOM = 5 * (18 - 8) * 60


def _minutes(hhmm: str) -> int:
    h, _, m = (hhmm or "").partition(":")
    return int(h) * 60 + int(m or 0)


def _latest_published(department: str | None):
    qs = TimetableVersion.objects.filter(state="published")
    if department:
        qs = qs.filter(department=department)
    return qs.order_by("-pk").first()


def utilization_report(department: str | None = None) -> dict:
    """Room utilization, teacher load, unassigned-room rate, per-version trend.

    Utilization is placed minutes per week against the grid week
    (WEEK_MINUTES_PER_ROOM); the trend walks every version's snapshot so "are
    we getting fuller?" is answerable across publishes, not just today.
    """
    version = _latest_published(department)
    rooms = Room.objects.all()
    room_count, capacity_rooms = rooms.count(), list(rooms)
    if version is None:
        return {"version": None, "department": department, "rooms": [], "teachers": [],
                "unassigned": {"count": 0, "total": Session.objects.count(), "pct": 0},
                "trend": [], "overall_pct": 0, "room_count": room_count}
    blocks = list(version.assignments.all())
    sessions = Session.objects.all()
    if department:
        from scheduler.models_section import Section
        codes = set(Section.objects.filter(department=department).values_list("code", flat=True))
        sessions = [s for s in sessions if s.dept == department or codes.intersection(s.section_ids)]
    else:
        sessions = list(sessions)
    visible = {s.code for s in sessions}
    blocks = [a for a in blocks if a.session_id in visible]
    durations = {}
    for a in blocks:
        durations[a.room_id] = durations.get(a.room_id, 0) + (_minutes(a.end) - _minutes(a.start))
    teachers = {s.code: (s.teacher or "") for s in sessions}
    load: dict[str, dict] = {}
    for a in blocks:
        who = a.substitute_teacher or teachers.get(a.session_id, "")
        slot = load.setdefault(who, {"teacher": who, "blocks": 0, "minutes": 0})
        slot["blocks"] += 1
        slot["minutes"] += _minutes(a.end) - _minutes(a.start)
    room_rows = [{
        "room": r.code, "type": r.type, "minutes": durations.get(r.code, 0),
        "pct": round(100 * durations.get(r.code, 0) / WEEK_MINUTES_PER_ROOM),
    } for r in capacity_rooms]
    room_rows.sort(key=lambda row: (-row["minutes"], row["room"]))
    placed_minutes = sum(durations.values())
    available = WEEK_MINUTES_PER_ROOM * max(room_count, 1)
    total_sessions = len(sessions)
    placed_sessions = len({a.session_id for a in blocks})
    unassigned_count = max(total_sessions - placed_sessions, 0)
    trend = []
    versions = TimetableVersion.objects.all()
    if department:
        versions = versions.filter(department=department)
    for v in versions.order_by("created_at"):
        snapshots = [a for a in v.assignments.all() if a.session_id in visible]
        placed = len(snapshots)
        minutes = sum(_minutes(a.end) - _minutes(a.start)
                      for a in snapshots)
        trend.append({"label": f"{v.semester}/{v.department}", "state": v.state,
                      "created": v.created_at, "placed": placed,
                      "pct": round(100 * minutes / available) if available else 0})
    return {
        "version": version, "department": department,
        "label": f"{version.semester}/{version.department}",
        "rooms": room_rows,
        "teachers": [load[k] for k in sorted(load)],
        "overall_pct": round(100 * placed_minutes / available) if available else 0,
        "unassigned": {"count": unassigned_count, "total": total_sessions,
                       "pct": round(100 * unassigned_count / total_sessions) if total_sessions else 0},
        "trend": trend, "room_count": room_count,
    }


def utilization_csv(report: dict) -> str:
    """One flat CSV: rooms, then teachers, then the summary lines."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["section", "room", "type", "minutes_per_week", "utilization_pct"])
    for row in report["rooms"]:
        writer.writerow(["room", row["room"], row["type"], row["minutes"], row["pct"]])
    for row in report["teachers"]:
        writer.writerow(["teacher", row["teacher"], "", row["minutes"], row["blocks"]])
    u = report["unassigned"]
    writer.writerow(["summary", "overall_utilization", "", "", report["overall_pct"]])
    writer.writerow(["summary", "unassigned_sessions", "", u["count"], u["pct"]])
    return output.getvalue()


def request_analytics(department: str | None = None) -> dict:
    """Queue health: volume by status, approval rate, median time-to-decision
    (needs decided_at — Phase-5 rows; older rows report as unknown), and
    hotspots by proposed room. Department scoping joins through the teacher's
    AppUser row (name-keyed, best effort — teachers without a profile row are
    counted under '(no department)')."""
    from scheduler.models_version import AppUser

    qs = ChangeRequest.objects.exclude(kind="swap", counterpart_consent_at__isnull=True)
    if department:
        profiles = AppUser.objects.filter(department=department).select_related("user")
        names = {name for p in profiles for name in (p.name, p.user.username if p.user else "") if name}
        qs = qs.filter(teacher__in=names) if names else qs.none()
    rows = list(qs)
    by_status = {s: 0 for s in ("pending", "approved", "rejected")}
    for r in rows:
        by_status[r.status] = by_status.get(r.status, 0) + 1
    decided = [r for r in rows if r.status in ("approved", "rejected")]
    approval_rate = None
    if decided:
        approval_rate = round(100 * by_status.get("approved", 0) / len(decided))
    ages = []
    for r in rows:
        if r.created_at and r.decided_at and r.decided_at >= r.created_at:
            ages.append((r.decided_at - r.created_at).total_seconds())
    median = None
    if ages:
        ages.sort()
        median = timedelta(seconds=statistical_median(ages))
    rooms: dict[str, int] = {}
    for r in rows:
        if r.proposed_room:
            rooms[r.proposed_room] = rooms.get(r.proposed_room, 0) + 1
    hotspots = sorted(({"room": k, "count": v} for k, v in rooms.items()),
                      key=lambda row: (-row["count"], row["room"]))[:8]
    return {"total": len(rows), "by_status": by_status, "approval_rate": approval_rate,
            "median_decision": median, "decided_with_age": len(ages),
            "hotspots": hotspots}


def avg_solve_score():
    """Bench context for the shadow page (5.6): mean score per engine."""
    from scheduler.models_publish import SolveRun

    rows = (SolveRun.objects.filter(score__isnull=False)
            .values("engine").annotate(mean=Avg("score")).order_by("engine"))
    return {r["engine"]: round(r["mean"], 2) for r in rows}

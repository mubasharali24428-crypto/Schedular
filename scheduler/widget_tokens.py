"""Phase 6.8 — signed JSON widget feeds (lock-screen friendly).

Same scheme as the teacher/room ICS tokens, its own salt: a widget app holds
one URL, no login, tiny payload. `feed_for(token)` resolves the token and
builds the payload — the next blocks from now on the published pattern.
"""
from __future__ import annotations

from django.conf import settings
from django.core.signing import BadSignature, TimestampSigner

from scheduler.ics_tokens import TTL_SECONDS

SALT = "widget-feed"
_PREFIXES = ("teacher:", "student:")


def _signer() -> TimestampSigner:
    return TimestampSigner(salt=SALT)


def teacher_token(teacher: str) -> str:
    return _signer().sign(f"teacher:{(teacher or '').strip()}")


def student_token(roll_number: str) -> str:
    return _signer().sign(f"student:{(roll_number or '').strip()}")


def resolve(token, max_age=None) -> tuple[str, str] | None:
    """`(kind, key)` for a live widget token, or None for forged/expired/revoked.

    A revoked link resolves to None like a forged one — see `models_feed`. The check
    sits here because this is the only path that turns a widget token into data; the
    JSON feed and the public student page (`/share/<token>/`) both go through it.
    """
    if not token or not isinstance(token, str):
        return None
    if max_age is None:
        max_age = getattr(settings, "SCHED_ICS_TTL_SECONDS", TTL_SECONDS)
    try:
        value = _signer().unsign(token, max_age=max_age)
    except BadSignature:
        return None
    kind, _, key = value.partition(":")
    if kind not in ("teacher", "student") or not key:
        return None
    from scheduler.models_feed import is_revoked

    if is_revoked(token):
        return None
    return kind, key


def feed_for(token, max_age=None) -> dict | None:
    """Resolve a widget token into the feed payload, or None (never raises)."""
    resolved = resolve(token, max_age)
    if resolved is None:
        return None
    kind, key = resolved
    rows, label = _rows(kind, key)
    return {"kind": kind, "key": key, "version": label,
            "next": rows[:10],
            "count": len(rows)}


def _rows(kind: str, key: str) -> tuple[list, str | None]:
    from django.utils import timezone

    from scheduler.models import Room, Session, Student
    from scheduler.models_version import TimetableVersion
    from scheduler.timeslots import parse_hhmm

    if kind == "teacher":
        versions = list(TimetableVersion.objects.filter(state="published").order_by("-pk"))
        if not versions:
            return [], None
        owners = {s.code: (s.teacher or "") for s in Session.objects.all()}
        qs = [a for version in versions for a in version.assignments.all()
              if (a.substitute_teacher or owners.get(a.session_id)) == key]
        label = ", ".join(f"{v.semester}/{v.department}" for v in versions)
    else:
        student = Student.objects.filter(roll_number=key).first()
        if student is None:
            return [], None
        version = TimetableVersion.objects.filter(state="published", semester=student.semester,
                                                   department=student.department).first()
        if version is None:
            return [], None
        enrolled = {e.session.code for e in
                    student.enrollments.filter(is_active=True).select_related("session")}
        qs = [a for a in version.assignments.all() if a.session_id in enrolled]
        label = f"{version.semester}/{version.department}"
    now = timezone.localtime()
    today, minutes = now.weekday(), now.hour * 60 + now.minute
    courses = {s.code: s.course for s in Session.objects.all()}
    rooms = {r.code: r for r in Room.objects.all()}
    upcoming = []
    from datetime import timedelta
    for horizon in range(7):
        day = (today + horizon) % 7
        for a in qs:
            if a.day != day:
                continue
            start = parse_hhmm(a.start) or 0
            if horizon == 0 and start < minutes:
                continue
            room = rooms.get(a.room_id)
            upcoming.append({
                "date": (now.date() + timedelta(days=horizon)).isoformat(),
                "day": day, "start": a.start, "end": a.end,
                "course": courses.get(a.session_id, a.session_id),
                "room": a.room_id,
                "room_type": room.type if room else "",
                "minutes_until": (horizon * 24 * 60 + start - minutes) if horizon or start >= minutes else 0,
            })
    upcoming.sort(key=lambda r: (r["date"], r["start"]))
    return upcoming, label

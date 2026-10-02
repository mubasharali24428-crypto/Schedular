"""P49 (A1) — published-read API v1: published versions + saved assignments.

Published-only (drafts/archived never listed; unknown term -> 404, never 500).
Auth: `Authorization: Bearer <token>` vs settings.SCHED_API_TOKEN (getattr
default ""); an empty expected token fails closed (every request 401s).
A0 mounts this at `api/` -> /api/v1/... endpoints with /api/docs browser.
"""
from __future__ import annotations

import hmac

from django.conf import settings
from ninja import NinjaAPI, Schema
from ninja.errors import HttpError
from ninja.security import HttpBearer

from scheduler.models_version import TimetableVersion
from scheduler.reschedule_api import published_version


class ApiTokenAuth(HttpBearer):
    """ERP bearer token; empty SCHED_API_TOKEN denies everything (fail-closed)."""

    def authenticate(self, request, token: str):
        expected = getattr(settings, "SCHED_API_TOKEN", "") or ""
        if not expected:
            return None
        try:
            ok = hmac.compare_digest(token, expected)
        except (TypeError, ValueError):
            return None
        return token if ok else None


class VersionOut(Schema):
    semester: str
    department: str
    label: str


class AssignmentOut(Schema):
    session: str
    day: int
    start: str
    end: str
    room: str
    substitute_teacher: str | None = None


api = NinjaAPI(version="1", auth=ApiTokenAuth())


@api.get("/v1/versions", response=list[VersionOut])
def list_versions(request):
    """Every published version (semester/department/label); drafts never listed."""
    versions = TimetableVersion.objects.filter(state="published").order_by("semester", "department")
    return [
        {"semester": v.semester, "department": v.department, "label": f"{v.semester}/{v.department}"}
        for v in versions
    ]


@api.get("/v1/versions/{semester}/{department}/assignments", response=list[AssignmentOut])
def version_assignments(request, semester: str, department: str):
    """Saved Assignment rows for one published version (404 when none published)."""
    version = published_version(semester, department)
    if version is None:
        raise HttpError(404, f"no published version for {semester}/{department}")
    return [
        {"session": a.session_id, "day": a.day, "start": a.start, "end": a.end,
         "room": a.room_id, "substitute_teacher": a.substitute_teacher}
        for a in version.assignments.all()
    ]

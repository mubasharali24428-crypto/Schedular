"""P49 (A1) — published-read API v1: published versions + saved assignments.

Published-only (drafts/archived never listed; unknown term -> 404, never 500).

AUTH PRECEDENCE (`ApiTokenAuth.authenticate`), in order:
  1. the legacy static `settings.SCHED_API_TOKEN` — unchanged, including the
     fail-closed rule (an empty expected token denies that branch outright);
  2. a hashed `ApiToken` row (models_token.py) that is neither revoked nor
     expired — one caller, one scope set, one label, revocable on its own;
  3. otherwise `None` -> 401.

Why the scopes are enforced HERE and not in the middleware:
`SecurityMiddleware.EXEMPT_PREFIXES` contains `/api/`, so the session gate and
its `WRITE_ROLES` check never run for these paths. `ApiTokenAuth` is the only
thing in front of a view mounted under `/api/`. Every endpoint therefore
carries `@scoped(...)` declaring what it needs; a future write endpoint adds
`@scoped(SCOPE_WRITE)` next to its `@api.post`, and nothing else changes.

v1 vs v2 (`docs/integration_contract.md` freezes the v1 wire shapes as bare
arrays and requires a new major for a breaking change). v1 stays
byte-identical; the paginated, bounded reads live on `/v2/`, which carries the
same row shapes inside `{"items": [...], "count": N}`. The unbounded v1 reads
therefore still exist until that freeze is lifted — see the wave report.
"""
from __future__ import annotations

import hmac
import logging
from datetime import datetime, timezone as dt_timezone
from email.utils import format_datetime
from functools import wraps

from django.conf import settings
from django.db import DatabaseError
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from ninja import NinjaAPI, Schema
from ninja.errors import HttpError
from ninja.pagination import PageNumberPagination, paginate
from ninja.security import HttpBearer

from scheduler.models_token import SCOPE_READ, SCOPE_WRITE, ApiToken, hash_token
from scheduler.models_version import TimetableVersion
from scheduler.models_windows import RoomWindow
from scheduler.reschedule_api import published_version

v1_log = logging.getLogger("scheduler.api")

#: Page size for the v2 list endpoints, and the ceiling a caller can ask for.
#: Bounded on purpose: `version.assignments` is unbounded per version (5,000+
#: rows per term), which is the whole reason v1's unpaginated read is a problem.
PAGE_SIZE = 100
MAX_PAGE_SIZE = 500


class ApiPrincipal:
    """Who is calling /api/. Set as `request.auth`; never a Django `User`.

    django-ninja stores whatever `authenticate()` returns on `request.auth`
    and gates on its truthiness (`Operation._run_authentication`: `if result:`),
    so this is always truthy — see `__bool__`. A legacy principal carries
    only `SCOPE_READ` (R-legacy): writes need a scoped `ApiToken`
    (`manage.py api_token issue`).
    """

    __slots__ = ("label", "scopes", "user_id", "username", "is_legacy")

    def __init__(
        self, *, label: str, scopes=(), user_id=None, username: str = "",
        is_legacy: bool = False,
    ):
        self.label = label
        self.scopes = tuple(scopes)
        self.user_id = user_id
        self.username = username
        self.is_legacy = is_legacy

    def has_scope(self, name: str) -> bool:
        return name in self.scopes

    def __bool__(self) -> bool:
        # Reached only because ninja gates on truthiness. Pinned by a test.
        return True

    def __repr__(self) -> str:
        kind = "legacy" if self.is_legacy else "db"
        return f"<ApiPrincipal {kind} {self.label} scopes={','.join(self.scopes)}>"


class ApiTokenAuth(HttpBearer):
    """Bearer auth: the legacy static token first, then a hashed ApiToken."""

    def authenticate(self, request, token: str):
        principal = self._legacy_principal(token)
        if principal is not None:
            return principal
        return self._db_principal(token)

    @staticmethod
    def _legacy_principal(token: str):
        """The SCHED_API_TOKEN branch, semantics unchanged (#36/#37 keeps it).

        Empty expected token -> None (fail closed). A token that makes
        `compare_digest` raise (non-ASCII str) -> None. Otherwise the
        constant-time comparison decides. The only difference from the
        pre-token version is the return type: an `ApiPrincipal` with read
        scope rather than the raw token string, because the scope gate needs
        something to read.
        """
        expected = getattr(settings, "SCHED_API_TOKEN", "") or ""
        if not expected:
            return None
        try:
            ok = hmac.compare_digest(token, expected)
        except (TypeError, ValueError):
            return None
        if not ok:
            return None
        return ApiPrincipal(
            label="SCHED_API_TOKEN", scopes=(SCOPE_READ,), is_legacy=True
        )

    @staticmethod
    def _db_principal(token: str):
        """A hashed `ApiToken` row that is live. None when there is none.

        The revoked/expired filter is in SQL, so a dead or unknown token costs
        one indexed miss and never reaches Python. A `DatabaseError` here
        (0015 not applied, table unreadable) is swallowed on purpose: a broken
        token table must not turn the legacy static token — which worked a
        second earlier — into a 500.
        """
        try:
            row = (
                ApiToken.objects.select_related("user")
                .filter(token_hash=hash_token(token), revoked_at__isnull=True)
                .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now()))
                .first()
            )
        except DatabaseError:
            return None
        if row is None:
            return None
        row.touch_last_used()
        username = ""
        if row.user_id is not None:
            username = getattr(row.user, "get_username", lambda: "")() or ""
        return ApiPrincipal(
            label=row.label,
            scopes=tuple(row.scopes or ()),
            user_id=row.user_id,
            username=username,
        )


# --- the scope gate ------------------------------------------------------------
def scoped(*required: str):
    """Declare AND enforce the scopes one endpoint needs.

    This decorator is THE place an endpoint states its authorization: a future
    write endpoint reads `@api.post(...)` + `@scoped(SCOPE_WRITE)` and gets the
    403 for free. An endpoint with no `@scoped` is caught by
    `test_every_endpoint_declares_its_scopes` rather than shipping open.

    403, not 401: authentication already succeeded, so telling the caller to
    re-authenticate would be a lie.
    """
    def decorate(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            principal = getattr(request, "auth", None)
            granted = getattr(principal, "scopes", ())
            if principal is None or not any(name in granted for name in required):
                raise HttpError(403, "insufficient scope")
            return view(request, *args, **kwargs)

        wrapper.required_scopes = tuple(required)
        return wrapper

    return decorate


# --- v1 deprecation (P1.10) -----------------------------------------------------
# v1 stays byte-identical per the integration contract, but it is now marked:
# every v1 response carries `Deprecation: true`, `Sunset: <http-date>` when the
# operator configured SCHED_API_V1_SUNSET (stamped api-wide by
# V1AwareNinjaAPI.create_temporal_response — see the class docstring for why
# this cannot live in a per-endpoint decorator), and each request logs one
# structured usage line (principal + endpoint) so the consumer inventory is
# measured, not guessed. v2 is the migration target; nothing about v1's shapes
# changed.


def v1_deprecated(view):
    """Instrument a v1 endpoint: one structured usage line per call."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        principal = getattr(request, "auth", None)
        v1_log.info("api.v1.usage", extra={
            "event": "api_v1_usage", "entity": "api",
            "detail": {"endpoint": request.path[:200],
                       "principal": getattr(principal, "label", "unknown")},
        })
        return view(request, *args, **kwargs)

    return wrapper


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


class V1AwareNinjaAPI(NinjaAPI):
    """NinjaAPI that stamps the P1.10 deprecation headers on every /api/v1/*
    response at the ONE place ninja builds responses (the per-request temporal
    response). A decorator cannot do this reliably: an endpoint returning a
    plain list gets its HttpResponse built AFTER the decorator returns, so
    headers set there are lost — this api-level stamp covers list, dict and
    HttpResponse returns (and any future v1 endpoint) uniformly."""

    def create_temporal_response(self, request: HttpRequest) -> HttpResponse:
        response = super().create_temporal_response(request)
        # Segment match, not a prefix: production mounts this API at /api/ so a
        # real request path is /api/v1/... while ninja's TestClient sees /v1/...
        # (the prefix check matched only the test client — the audit caught it).
        if "v1" in request.path.lstrip("/").split("/"):
            response["Deprecation"] = "true"
            sunset = str(getattr(settings, "SCHED_API_V1_SUNSET", "") or "").strip()
            if sunset:
                try:
                    when = datetime.fromisoformat(sunset).replace(tzinfo=dt_timezone.utc)
                    response["Sunset"] = format_datetime(when, usegmt=True)
                except ValueError:
                    v1_log.warning(
                        "SCHED_API_V1_SUNSET %r is not ISO YYYY-MM-DD; no Sunset header", sunset)
        return response


api = V1AwareNinjaAPI(version="1", auth=ApiTokenAuth())


@api.get("/v1/versions", response=list[VersionOut])
@v1_deprecated
@scoped(SCOPE_READ)
def list_versions(request):
    """Every published version (semester/department/label); drafts never listed."""
    versions = TimetableVersion.objects.filter(state="published").order_by("semester", "department")
    return [
        {"semester": v.semester, "department": v.department, "label": f"{v.semester}/{v.department}"}
        for v in versions
    ]


@api.get("/v1/versions/{semester}/{department}/assignments", response=list[AssignmentOut])
@v1_deprecated
@scoped(SCOPE_READ)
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


# --- v2: the same rows, bounded -------------------------------------------------
# Added rather than reshaped: `docs/integration_contract.md` freezes the v1
# arrays and requires a new major for a shape change. Row schemas are the same
# `VersionOut`/`AssignmentOut` objects, so a caller moving v1 -> v2 only
# unwraps `items` and reads `count`.
#
# OWED (docs/ is not mine this wave): list `/v2/*` in
# docs/integration_contract.md ("Surfaces" + "Shapes") and docs/api_guide.md.


@api.get("/v2/versions", response=list[VersionOut])
@paginate(PageNumberPagination, page_size=PAGE_SIZE, max_page_size=MAX_PAGE_SIZE)
@scoped(SCOPE_READ)
def list_versions_v2(request):
    """Published versions, paginated: {items: [...], count: int}."""
    published = TimetableVersion.objects.filter(state="published").order_by(
        "semester", "department"
    )
    return [
        {"semester": v.semester, "department": v.department,
         "label": f"{v.semester}/{v.department}"}
        for v in published
    ]


@api.get("/v2/versions/{semester}/{department}/assignments", response=list[AssignmentOut])
@paginate(PageNumberPagination, page_size=PAGE_SIZE, max_page_size=MAX_PAGE_SIZE)
@scoped(SCOPE_READ)
def version_assignments_v2(request, semester: str, department: str):
    """Saved assignments for one published version, paginated."""
    version = published_version(semester, department)
    if version is None:
        raise HttpError(404, f"no published version for {semester}/{department}")
    return [
        {"session": a.session_id, "day": a.day, "start": a.start, "end": a.end,
         "room": a.room_id, "substitute_teacher": a.substitute_teacher}
        for a in version.assignments.all()
    ]


class RoomWindowOut(Schema):
    id: int
    room: str
    days: list
    start: str
    end: str
    applies_to: str
    is_official: bool


class RoomWindowIn(Schema):
    room_code: str
    days: list
    start: str
    end: str
    applies_to: str = ""


class SessionValidateIn(Schema):
    course: str = ""
    duration_min: int | None = None
    section_ids: list = []


@api.get("/v1/rules/windows", response=list[RoomWindowOut])
@v1_deprecated
@scoped(SCOPE_READ)
def list_room_windows(request):
    """Every room window, MOCK and official (P1.9: the stub's GET is real)."""
    return [
        {"id": w.pk, "room": w.room.code, "days": list(w.days or []), "start": w.start,
         "end": w.end, "applies_to": w.applies_to, "is_official": w.is_official}
        for w in RoomWindow.objects.select_related("room").order_by("room__code", "start")
    ]


@api.post("/v1/rules/windows", response=RoomWindowOut)
@v1_deprecated  # usage log: every v1 request is inventoried, writes included
@scoped(SCOPE_WRITE)
def create_room_window(request, payload: RoomWindowIn):
    """Create one room window through the same domain path as the UI form
    (services.create_room_window: validation + MOCK:/OFFICIAL: labelling +
    audit). The FIRST write endpoint on /api/ — it needs a SCOPE_WRITE token."""
    from scheduler import services

    try:
        window = services.create_room_window(
            room_code=payload.room_code, days=payload.days,
            start=payload.start, end=payload.end, applies_to=payload.applies_to)
    except services.DomainError as exc:
        raise HttpError(400, "; ".join(exc.errors)) from None
    return {"id": window.pk, "room": window.room.code, "days": list(window.days or []),
            "start": window.start, "end": window.end, "applies_to": window.applies_to,
            "is_official": window.is_official}


@api.post("/v1/rules/sessions/validate")
@v1_deprecated
@scoped(SCOPE_READ)
def validate_session_rules(request, payload: SessionValidateIn):
    """Run the frozen session rules over a payload — stateless, writes nothing."""
    from scheduler.rules_api import validate_session

    errors = validate_session({
        "course": payload.course, "duration_min": payload.duration_min,
        "section_ids": payload.section_ids,
    })
    return {"ok": not errors, "errors": errors}

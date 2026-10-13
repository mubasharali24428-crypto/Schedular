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
from functools import wraps

from django.conf import settings
from django.db import DatabaseError
from django.db.models import Q
from django.utils import timezone
from ninja import NinjaAPI, Schema
from ninja.errors import HttpError
from ninja.pagination import PageNumberPagination, paginate
from ninja.security import HttpBearer

from scheduler.models_token import ALL_SCOPES, SCOPE_READ, ApiToken, hash_token
from scheduler.models_version import TimetableVersion
from scheduler.reschedule_api import published_version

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
    `ALL_SCOPES`: the shared secret has always been unrestricted-read, and
    narrowing it here would break every deployed integration at once with no
    migration saying so.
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
        pre-token version is the return type: an `ApiPrincipal` with full
        scopes rather than the raw token string, because the scope gate needs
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
            label="SCHED_API_TOKEN", scopes=ALL_SCOPES, is_legacy=True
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
@scoped(SCOPE_READ)
def list_versions(request):
    """Every published version (semester/department/label); drafts never listed."""
    versions = TimetableVersion.objects.filter(state="published").order_by("semester", "department")
    return [
        {"semester": v.semester, "department": v.department, "label": f"{v.semester}/{v.department}"}
        for v in versions
    ]


@api.get("/v1/versions/{semester}/{department}/assignments", response=list[AssignmentOut])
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

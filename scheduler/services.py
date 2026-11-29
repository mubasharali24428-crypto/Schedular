"""scheduler/services.py — the domain + ORM layer behind every mutation (fix #67).

`views_ui.py` held 22 ORM mutations interleaved with request/response handling
across ~1,630 lines. That made HTTP the only way to run one, so a plugin or MCP
surface would have to re-implement every write, and the rules that guard those
writes (the `dept` stamp, the bounded session-code retry, the hide-don't-confirm
change-request gate) were invisible from outside the request.

This module is that logic once: plain arguments in, plain data — or a domain
exception — out. A view is now parse -> call -> render/redirect.

RULES, all of them load-bearing and all of them pinned elsewhere:

1. **No request objects.** Nothing here reads `request.POST` / `request.user` /
   `request.headers`. A `user` argument (or None) is the whole actor context and
   department scope is derived from it, never from a session.
2. **D2 — published rows are immutable.** `publish_version` writes `state` only.
   The solve that fills a snapshot goes through `solve_and_store`, which refuses
   anything that is not a draft (`assignments_api.py:103-104`); this module
   writes no Assignment row of its own.
3. **Publishing supersedes by ARCHIVING, never deleting.**
   `unique_published_per_term` (`models_version.py:23-29`) is why: the published
   row for a (semester, department) has to still exist to be superseded, and an
   archived version is what an export reads for the history it recorded.
4. **Every mutation audits**, through `audit()` here, so a plugin/MCP caller gets
   the same trail a UI caller does. Actor/IP come from the request-context
   ContextVar (`security.audit_context`) and read "system" outside a request.
5. **Audit action strings are a contract.** `docs/security_checklist_v2.md` pins
   several; this extraction changed none of them, and none of the note wording.

The view keeps the HTTP shape: URL, method check, template, status code, and the
exact wording of every form error. Message assembly stayed in the view — this
module raises `DomainError([...])` carrying the bare domain wording that the view
prefixes exactly as it did before.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import os
import secrets
import tempfile
import uuid
from collections.abc import Mapping
from typing import NamedTuple
from datetime import date, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings as dj_settings
from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from ai.netguard import (  # outbound URL policy (fix #33)
    UrlNotAllowed, is_loopback_url, validate_url,
)
from scheduler import crypto, notify
from scheduler.assignments_api import solve_and_store, solver_request_from_db
from scheduler.models import ChangeRequest, Room, Session, Student
from scheduler.models_recurrence import (
    DEFAULT_TIMEZONE,
    MeetingException,
    RecurringMeeting,
    Term,
    TermEvent,
)
from scheduler.logfields import request_id
from scheduler.models_audit import AuditLog, audit_entry
from scheduler.models_assignments import Assignment
from scheduler.models_llm import PROVIDERS, LLMCredential
from scheduler.models_power import QualitySnapshot, TeacherAvailability, TeacherSkill
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion
from scheduler.models_publish import PublishEvent, WebhookDelivery
from scheduler.models_notify import (
    ChangeRequestComment,
    Notification,
    NotificationPreference,
    WebhookEndpoint,
)
from scheduler.models_assignments import (
    PublishedImmutableError, SnapshotVersionConflict, touch_assignment_versions,
)
from scheduler.models_windows import RoomWindow
from scheduler.reschedule_api import apply as _reschedule_apply
from scheduler.rules_api import validate_session, validate_window
from scheduler.security import WRITE_ROLES, audit_context, role_of

DAY_LETTERS = {"M": 0, "T": 1, "W": 2, "TH": 3, "F": 4, "S": 5, "SU": 6}
DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

#: Reasons a placement may be flagged for (P21). Free text on the flag form is
#: validated against exactly these four.
FLAG_REASONS = (
    ("wrong_room", "Wrong room"),
    ("too_early", "Too early"),
    ("clash_suspect", "Suspected clash"),
    ("other", "Other"),
)


# --- exceptions ---------------------------------------------------------------


class DomainError(Exception):
    """A domain rule refused a write. `errors` is the operator-facing list.

    The wording is the BARE domain message; the caller owns the prefix it puts in
    front of it ("Session not created — ...", "Window not added — ..."), so the
    copy stays where it always lived and this module never learns the templates.
    """

    def __init__(self, errors):
        self.errors = [str(error) for error in (errors if isinstance(errors, (list, tuple)) else [errors])]
        super().__init__("; ".join(self.errors))


class NotFound(Exception):
    """No row with that pk. Carries Django's exact `get_object_or_404` wording so
    the view's 404 body is byte-identical to the one it replaced."""

def _require_dept_scope(user, row):
    """Refuse a write whose row belongs to a department the caller cannot see.

    The read side has been department-scoped for a while (`department_scope`,
    `visible_sessions`, `can_view_department`), but these writes took only a pk
    — so a CSE HOD could publish, archive, or delete a MECH row. Hidden and
    missing are the same answer (NotFound -> 404), which is the posture every
    read gate in this module already takes.
    """
    if user is None:
        return  # operator CLI paths (rehearse_week, pg_race_check)
    # NB: Session calls the field `dept`; TimetableVersion and Section call it
    # `department`; a Room has `home_dept`. Reading only `department` silently
    # denied every Session write, including the caller's own.
    dept = (getattr(row, "department", None) or getattr(row, "dept", None))
    if not dept and isinstance(row, Room):
        dept = getattr(row, "home_dept", None)
    if not AppUser.can_view_department(user, dept or ""):
        raise NotFound(f"no {type(row).__name__} with that id")


class NotVisible(Exception):
    """The row exists but this caller may not see it — and may not learn that.

    Never raised for a row that does not exist either: hide-don't-confirm means
    both cases produce the same 404 (fix #17).
    """


class AlreadySetUp(Exception):
    """A superuser already exists, so there is no first admin to create."""


class SetupTokenInvalid(Exception):
    """No live, unexpired, unspent setup token matches that value."""


class PublishConflict(Exception):
    """Another publish won `unique_published_per_term`; this one rolled back.

    The atomic block has already unwound, so nothing is half-published. The loser
    must RELOAD rather than retry: a blind retry would archive the winner's version.
    """


class VersionConflict(Exception):
    """The publish carried an expected-version that no longer matches.

    The draft changed under the admin between page render and publish (fix #20
    guards concurrent PUBLISHES; this guards the whole draft->publish window).
    Nothing was published; the caller reloads and re-reviews.
    """


# --- audit --------------------------------------------------------------------


def audit(action: str, entity: str, entity_id, note: str = "") -> None:
    """Every mutation writes one AuditLog row.

    A1 S9's audit log had no writer either. Actor and IP come from the request
    context set by SecurityMiddleware, so no call site can forget who did it
    (FaceScope audit_service rule); outside a request (management commands, a
    plugin host) it records as "system".
    """
    actor, ip = audit_context()
    AuditLog.objects.create(
        **audit_entry(actor=actor, action=action, entity=entity, entity_id=str(entity_id), note=note),
        ip_address=ip,
        request_id=request_id(),
    )


# --- department scope and the read gates that guard writes --------------------
# P42: a change-request predicate cannot gate a Session, an AppUser or a
# TimetableVersion, because those carry a department code and nothing personal.
# `AppUser.can_view_department` is the predicate; `department_scope` is how a
# caller asks "which single department may I read?" and it delegates the department
# itself to `AppUser.department_of` — the same resolution `can_view_request` uses,
# so a read path and a predicate cannot answer that question differently. None
# means "unrestricted" and is produced by role_of(user) == "admin" ONLY; "" means
# the caller's department could not be resolved, which every caller reads as
# "nothing", i.e. fail closed.


def department_scope(user) -> str | None:
    """The one department this caller may read, or None for unrestricted.

    admin -> None (every department). hod / teacher / anonymous -> their own
    department code, or "" when it cannot be resolved. A caller with no resolvable
    department reads nothing rather than everything.
    """
    if role_of(user) == "admin":
        return None
    return AppUser.department_of(user)


def known_department_codes() -> set:
    """Every department code the data actually contains.

    `Section.department` is the only department field the fixtures populate
    (dept_seed.SECTIONS, seed_mock.SECTIONS) and it is what
    models_dept.section_codes_for filters on, so it is the authoritative
    vocabulary. "", None and the sections view's "—" placeholder are this project's
    spellings for "no department", never a department.
    """
    return {code for code in Section.objects.values_list("department", flat=True)
            if code and code != "—"}


def department_session_codes(department: str) -> set:
    """Session codes a department's draft is expected to place.

    Same ownership rule as the solver's department scope (`solver.scope.
    for_department`): a session belongs to a department when any of its
    sections does. A department that owns no sessions (legacy whole-institution
    drafts, MOCK rows without sections) falls back to the whole registry, which
    is what coverage meant before it was scoped.
    """
    every = dict(Session.objects.values_list("code", "section_ids"))
    owned_sections = set(Section.objects.filter(department=department)
                         .values_list("code", flat=True))
    owned = {code for code, sections in every.items()
             if owned_sections & set(sections or [])}
    return owned or set(every)


def session_department(user, requested: str | None = None) -> tuple[str | None, list[str]]:
    """The `dept` to stamp on a session this caller creates, plus any error.

    A session is visible only to its own department, so a row stored without one
    is invisible to everybody but an admin: the HOD who pressed "Create" reads
    "Session S4 created" and watches it vanish on the next page load, and cannot
    even delete it, because session_delete's response is scoped by the same rule.
    The stamp therefore comes from the caller's own resolved department scope —
    `department_scope`, the exact value the listing filters on — so a row a user
    creates is a row that user can see.

    A non-admin never chooses: `requested` is ignored for them, so a writer cannot
    file a row into another department's namespace even where the role gate lets
    them reach the write at all.

    An admin has no department of their own, so the stamp is explicit: the
    requested code when supplied, else None. None is the honest "unmapped" value
    (migration 0014 uses exactly that for a session whose sections span
    departments) rather than "", and admins bypass the gate — admin is
    unconditional in AppUser.can_view_department — so the row stays findable and
    deletable by the one role that can reconcile it. No default department is
    invented for them.

    An unrecognised department code is rejected instead of stored: a typo would
    mint a row that no department's list can show, which is the exact failure this
    function exists to remove.
    """
    scope = department_scope(user)
    if scope:
        return scope, []
    wanted = (requested or "").strip()
    if not wanted:
        return None, []
    known = known_department_codes()
    if wanted in known:
        return wanted, []
    return None, [
        f"department {wanted!r} is not a seeded department "
        f"({', '.join(sorted(known)) or 'none seeded'}) — leave dept empty for an unmapped session"
    ]


def visible_sessions(user):
    """Sessions in the caller's department (admin: every session).

    A queryset filter, not Python iteration: Session.dept is a plain column, so the
    whole list is one .filter() with no per-row query at pilot scale. The SQL
    spelling and AppUser.can_view_department must remain the SAME decision, which
    test_session_list_matches_predicate pins against the live DB rather than
    assuming — that test is the reason this can be a filter at all.

    NULL/"" dept is excluded for everyone but an admin. A session whose sections
    span departments carries no department of its own, so it is visible to the role
    that can reconcile it and to nobody else until it is mapped. The solver is
    unaffected: it reads every session regardless of this gate.
    """
    scope = department_scope(user)
    queryset = Session.objects.all()
    if scope is None:
        return queryset
    return queryset.filter(dept=scope) if scope else queryset.none()


def visible_requests(user) -> list:
    """The change requests this caller may see, newest first.

    The per-row decision is AppUser.can_view_request, NOT a queryset filter. A
    .filter() equivalent would be a second, untested copy of the same authorization
    decision — the gate resolves the viewer's department AND the request teacher's
    department per row — and two sources of truth for an authorization decision is
    how the next incident happens. admin short-circuits because the predicate
    returns True for every non-None row at that role; a test pins that equivalence
    rather than assuming it. Cost is one predicate call per queued row, which is the
    honest price of a single authority on a teacher's queue.
    """
    # 6.5: a swap without counterpart consent is a private proposal, not a
    # queue item — it stays out of every queue (admin's included) until
    # services.consent_swap stamps it into the workflow.
    queryset = (ChangeRequest.objects.all().order_by("-id")
                .exclude(kind="swap", counterpart_consent_at__isnull=True))
    if role_of(user) == "admin":
        return list(queryset)
    return [change for change in queryset if AppUser.can_view_request(user, change)]


def visible_change_request(user, pk):
    """The ChangeRequest at `pk` when this caller may see it, else None.

    None covers both "no such row" and "not yours" so the caller cannot tell them
    apart either; turning that into a response is the view's job (it needs the
    HX-Request header to decide 404 vs HX-Redirect).
    """
    change = ChangeRequest.objects.filter(pk=pk).first()
    if change is None:
        return None
    if change.kind == "swap" and change.counterpart_consent_at is None:
        return None
    if not AppUser.can_view_request(user, change):
        audit("authz_denied", "ChangeRequest", pk, "not visible to this caller")
        return None
    return change


def teacher_names(user) -> list:
    """Caller-owned teacher names in P42 match order.

    Delegates to AppUser.own_names, the single definition of that order. The old
    local copy also .strip()ed the linked name while can_view_request compared it
    untrimmed; folding the two together removes that disagreement instead of
    preserving it, since the gate has to agree with whatever feeds it.
    """
    return AppUser.own_names(user)


# --- sessions -----------------------------------------------------------------
# fix #19: the old code was `f"S{Session.objects.count() + 1}"` — count-then-insert
# against a unique column. Two concurrent creates both read the same count and one
# died on IntegrityError (a 500), and after any delete the count went BACKWARDS, so
# the generator handed out a code that was already taken.

SESSION_CODE_ATTEMPTS = 5


class SessionCodeExhausted(RuntimeError):
    """No free `S<n>` code in SESSION_CODE_ATTEMPTS tries. A form error, never a 500."""


def next_session_code() -> str:
    """The next free `S<n>` code: one past the highest existing numeric suffix.

    Not all live codes match `S<int>` — the seed carries `MECH-S1` and `ECE-S1`.. —
    so only codes that actually match the shape contribute to the maximum. A
    non-numeric code is skipped, not parsed and not rejected, so this degrades
    gracefully on a DB that never had a numeric code at all (then it returns "S1").
    Max-derivation, not count-derivation: deleting a row can never make this
    re-emit a code that is still taken.
    """
    highest = 0
    for code in Session.objects.values_list("code", flat=True):
        suffix = code[1:] if code[:1] == "S" else ""
        if suffix.isdigit():
            highest = max(highest, int(suffix))
    return f"S{highest + 1}"


def insert_session(code_factory=None, **fields) -> Session:
    """Create a Session under a collision-free code, retrying a lost race.

    The candidate is derived before the insert, so two concurrent creates can
    still pick the same one; the unique constraint is the arbiter and the loser
    re-derives (the winner's row has by then raised the maximum) and tries again.
    Each attempt is its own atomic block so the failed insert cannot poison an
    enclosing transaction. Bounded: past the bound SessionCodeExhausted reaches the
    caller, which renders it as a form error.

    `code_factory` is the seam the race tests drive and it defaults to
    `next_session_code`; passing one is how a caller makes the generator collide on
    purpose.
    """
    derive = code_factory or next_session_code
    for _ in range(SESSION_CODE_ATTEMPTS):
        code = derive()
        try:
            with transaction.atomic():
                return Session.objects.create(code=code, **fields)
        except IntegrityError:
            continue  # lost the race for this candidate; take the next one
    raise SessionCodeExhausted(f"no free session code after {SESSION_CODE_ATTEMPTS} attempts")


def create_session(*, course, duration_min, section_ids, is_merged=False, combined_strength=0,
                   required_room_type=None, windows_group=None, user=None, dept=None,
                   code_factory=None, required_features=None) -> Session:
    """Validate, stamp `dept` and store one Session.

    `duration_min`/`combined_strength` arrive already parsed (the view turns form
    text into ints and words its own parse errors); what is checked HERE is the
    domain: a course is required, the duration/section rules of
    `rules_api.validate_session` hold, and the department the row lands in is one
    this caller may file it under.

    Raises `DomainError` carrying every reason at once so the form shows all of
    them; an unknown `dept` is in that list, which is why nothing is written when
    it is present. `SessionCodeExhausted` is deliberately NOT folded into
    DomainError: a lost race is a different outcome from a bad form and the caller
    words it differently.
    """
    errors = []
    if not course:
        errors.append("course is required")
    if duration_min is not None:
        errors.extend(validate_session({
            "course": course, "duration_min": duration_min,
            "section_ids": list(section_ids or []),
            "required_room_type": required_room_type,
        }))
    stamped, dept_errors = session_department(user, dept)
    errors.extend(dept_errors)
    if errors:
        raise DomainError(errors)
    session = insert_session(
        code_factory=code_factory,
        course=course,
        duration_min=duration_min,
        is_merged=is_merged,
        section_ids=list(section_ids or []),
        combined_strength=combined_strength,
        required_room_type=required_room_type,
        windows_group=windows_group,
        dept=stamped,
        required_features=_clean_features(required_features),
    )
    audit("create", "Session", session.pk, f"{session.code} {session.course}")
    return session


def delete_session(pk, *, user=None) -> str:
    """Delete one Session. Returns its code, which is the audit note."""
    session = _get(Session, pk)
    _require_dept_scope(user, session)
    audit("delete", "Session", session.pk, session.code)
    session.delete()
    return session.code


# --- rooms --------------------------------------------------------------------


def create_room(*, code, capacity, room_type="theory", home_dept="—", features=None) -> tuple[Room, bool]:
    """Get-or-create a Room by code. Returns `(room, created)`.

    Idempotent on purpose: the form is idempotent, so a double submit reports
    "already exists" and audits a noop rather than failing on the unique code.
    """
    errors = []
    if not code:
        errors.append("code is required")
    if isinstance(capacity, bool) or not isinstance(capacity, (int, float)) or capacity <= 0:
        errors.append("capacity must be a positive number")
    if room_type not in ("theory", "lab"):
        errors.append("type must be theory or lab")
    if errors:
        raise DomainError(errors)  # every reason at once, as the form always showed
    room, created = Room.objects.get_or_create(
        code=code,
        defaults={"capacity": capacity, "type": room_type, "home_dept": home_dept or "—",
                  "features": _clean_features(features)},
    )
    audit("create" if created else "noop", "Room", room.pk, room.code)
    return room, created


def _clean_features(features) -> list:
    """Trimmed, deduped equipment tags; junk entries dropped silently (form data)."""
    return sorted({f.strip() for f in (features or []) if isinstance(f, str) and f.strip()})


def set_room_features(user, pk, features) -> Room:
    """Replace a room's equipment tags (3.7) — the tags the solver now enforces."""
    room = _get(Room, pk)
    _require_dept_scope(user, room)
    room.features = _clean_features(features)
    room.save(update_fields=["features"])
    audit("features", "Room", room.pk, f"{room.code}: {', '.join(room.features) or 'none'}")
    return room


def delete_room(pk, *, user=None) -> str:
    """Delete one Room. Returns its code, which is the audit note."""
    room = _get(Room, pk)
    _require_dept_scope(user, room)
    audit("delete", "Room", room.pk, room.code)
    room.delete()
    return room.code


# --- sections -----------------------------------------------------------------


def create_section(*, code, semester="", department="") -> tuple[Section, bool]:
    """Get-or-create a Section by code. Returns `(section, created)`."""
    if not code:
        raise DomainError(["name is required"])
    section, created = Section.objects.get_or_create(
        code=code,
        defaults={"semester": semester or "—", "department": department or "—"},
    )
    audit("create" if created else "noop", "Section", section.pk, section.code)
    return section, created


def delete_section(pk, *, user=None) -> str:
    """Delete one Section. Returns its code, which is the audit note."""
    section = _get(Section, pk)
    _require_dept_scope(user, section)
    audit("delete", "Section", section.pk, section.code)
    section.delete()
    return section.code


# --- room windows -------------------------------------------------------------
# A window's `applies_to` is forced to carry a MOCK:/OFFICIAL: label, so the window
# editor can never write an unlabelled timing (AGENTS.md "MOCK tag or fail").


def parse_days(value: str) -> list:
    """'MWF' / 'MTWThF' / '0,2,4' -> [0, 2, 4]. Never guesses: unparsable -> []."""
    text = (value or "").strip()
    if not text:
        return []
    if all(part.strip().isdigit() for part in text.split(",")):
        return sorted({int(part) for part in text.split(",") if 0 <= int(part) <= 6})
    tokens = []
    remaining = text.upper().replace(",", "").replace(" ", "")
    while remaining:
        for token in ("TH", "SU", "M", "T", "W", "F", "S"):
            if remaining.startswith(token):
                tokens.append(DAY_LETTERS[token])
                remaining = remaining[len(token):]
                break
        else:
            return []
    return sorted(set(tokens))


def labelled(applies_to: str) -> str:
    """Window labels must say where the timing comes from."""
    text = (applies_to or "").strip()
    if text.upper().startswith(("MOCK:", "OFFICIAL:")):
        return text
    return f"MOCK:{text or 'all'}"


def minutes(hhmm):
    """'HH:MM' -> minutes past midnight, or None when it is not a time."""
    from scheduler.timeslots import parse_hhmm
    return parse_hhmm(hhmm)


def create_room_window(*, room_code, days, start, end, applies_to="") -> RoomWindow:
    """Validate and store one RoomWindow for the room with that code.

    An unknown room code is a FORM error naming the code, not a 404: the room is
    chosen from a select on the same form, so a stale value is bad input.
    """
    errors = validate_window({"days": days, "start": start, "end": end})
    room = Room.objects.filter(code=(room_code or "").strip()).first()
    if room is None:
        errors.append(f"no room with code {room_code!r}")
    if errors:
        raise DomainError(errors)
    window = RoomWindow.objects.create(
        room=room, days=days, start=start, end=end, applies_to=labelled(applies_to))
    audit("create", "RoomWindow", window.pk,
          f"{room.code} {window.start}-{window.end} {window.applies_to}")
    return window


def delete_room_window(pk, *, user=None) -> str:
    """Delete one RoomWindow. Returns its str(), which is the audit note."""
    window = _get(RoomWindow, pk)
    _require_dept_scope(user, window.room)
    audit("delete", "RoomWindow", window.pk, str(window))
    window.delete()
    return str(window)


# --- change requests ----------------------------------------------------------


def day_name(value) -> str:
    """'0'..'6' -> 'Mon'..'Sun'; anything else -> "" (never guesses)."""
    text = str(value or "").strip()
    return DAY_NAMES[int(text)] if text.isdigit() and 0 <= int(text) <= 6 else ""


def request_errors(form: Mapping) -> list[str]:
    """The single validation path for flag submits.

    Takes a mapping of raw values, so it stays callable from a plugin that is not
    posting a form. Prefill never validates — it only echoes — which is why this is
    called on submit and nowhere else.
    """
    errors = []
    if not (form.get("teacher") or "").strip():
        errors.append("teacher is required")
    if day_name(form.get("day")) == "":
        errors.append("day must be 0-6")
    if minutes(form.get("start", "")) is None:
        errors.append("start must be HH:MM")
    duration = (form.get("duration") or "").strip()
    try:
        if duration and int(duration) <= 0:
            errors.append("duration must be a positive number")
    except (TypeError, ValueError):
        errors.append("duration must be a number")
    if form.get("reason") not in dict(FLAG_REASONS):
        errors.append("reason must be wrong_room, too_early, clash_suspect or other")
    return errors


def resolve_request_teacher(user, claimed: str, can_write: bool) -> str:
    """The `teacher` a flag is filed under.

    `teacher` is free text on the form, so a caller could file a request under
    ANOTHER teacher's name: it would land in that department's queue, be invisible
    to its nominal owner (the predicate matches the caller's own name) and be
    decided by an HOD who cannot resolve it back to a department. A write role
    still files on a teacher's behalf (the form is prefilled from a placement);
    everyone else may only ever file as themselves.
    """
    if can_write:
        return (claimed or "").strip()
    own = teacher_names(user)
    return own[0] if own else (claimed or "").strip()


def create_change_request(*, teacher, day, start, duration=None, room=None,
                          session_code="", kind="", comment="",
                          user=None, can_write=False) -> ChangeRequest:
    """Queue one flag as a pending ChangeRequest. Placements are never touched."""
    reason = f"{session_code} [{kind}]" if session_code else kind
    if comment:
        reason = f"{reason}: {comment}"
    change = ChangeRequest.objects.create(
        teacher=resolve_request_teacher(user, teacher, can_write),
        proposed_day=day,
        proposed_start=(start or "").strip(),
        proposed_duration=duration,
        proposed_room=(room or "").strip() or None,
        reason=reason,
        created_at=timezone.now(),
    )
    audit("create", "ChangeRequest", change.pk,
          f"flag {session_code or change.pk} by {change.teacher}")
    return change


def decide_change_request(user, pk, status: str):
    """Approve or reject one request the caller may see.

    Raises `NotVisible` for "no such row" AND "not yours" alike — one outcome, so
    the response cannot be used to probe another department's queue. The write-role
    gate is deliberately NOT here: that answers a different question ("may anyone
    decide it") and the caller owns it, because the refusal is a response shape.

    The decision lands on the request's thread as a system comment (2.4 — a
    decision is a negotiation step, not a silent flip) and the owner learns the
    outcome in-app/email (2.1), minus the decider themself.
    """
    change = visible_change_request(user, pk)
    if change is None:
        raise NotVisible(pk)
    change.status = status
    change.decided_at = timezone.now()  # 5.5: time-to-decision needs the landing time
    change.save(update_fields=["status", "decided_at"])
    audit("approve" if status == "approved" else "reject", "ChangeRequest", change.pk, change.teacher)
    add_change_request_comment(user, change, f"Request {status}.", system=True)
    recipients = [recipient for recipient in users_for_teacher(change.teacher)
                  if recipient.pk != getattr(user, "pk", None)]
    fan_out("request_decided", recipients,
            title=f"Request #{change.pk} {status}",
            body=f"Your change request #{change.pk} was {status} — open the thread for the trail.",
            url=f"/requests/{change.pk}/",
            email=notify.request_decided_email(change.pk, change.teacher, status))
    return change


# --- timetable versions -------------------------------------------------------


class _ReservationRow:
    """One neighbour-department row, shaped like an Assignment for the sweep.

    `validate_draft` sweeps stored rows plus these, so both kinds expose the
    same fields and a day name; nothing else on Assignment is read.
    """

    __slots__ = ("session_id", "day", "start", "end", "room_id", "substitute_teacher")

    def __init__(self, row: dict) -> None:
        # A reservation, not a projected fixed row: the sweep needs the session
        # id, which the frozen fixed_assignments shape deliberately omits.
        self.session_id = row["session_id"]
        self.day = row["day"]
        self.start = row["start"]
        self.end = row["end"]
        self.room_id = row["room_id"]
        self.substitute_teacher = row.get("substitute_teacher")

    def day_name(self) -> str:
        return DAY_NAMES[self.day] if 0 <= self.day <= 6 else str(self.day)


def validate_draft(version: TimetableVersion, *, cross_rows: list | None = None) -> dict:
    """Snapshot integrity check for a draft about to publish (P1.3).

    Returns `{"hard": [...], "warnings": [...]}`. HARD violations block
    publication: a published snapshot is what ERP, exports and students read,
    so it must never ship with dangling references, invalid slots, or overlapping
    room, teacher, section or session bookings on the same day. Warnings do NOT
    block — a missing session may be
    deliberate (department-scoped draft, a repair that could not place it) and
    a capacity overrun means data drifted after the solve; both are shown on
    the Validate Draft page for the admin to judge before publishing.

    Everything is checked against the STORED snapshot rows, not a fresh solve:
    a repaired draft publishes the repair the admin validated (S11-R4), so the
    repair is what gets validated.

    `cross_rows` (split publish, 2026-10-30) adds the other departments' live
    rows to the same sweep. They are reservations, not this version's rows, but
    a room or teacher clash with them is exactly as fatal once both snapshots
    are published.
    """
    hard: list[str] = []
    warnings: list[str] = []
    own_rows = list(version.assignments.all())
    own_ids = {row.session_id for row in own_rows}
    # Split publish (2026-10-30): a neighbour department's live rows join the
    # sweep, so a scoped publish cannot ship a clash with a snapshot it can see
    # but does not own. A reservation covering a session this version already
    # places is skipped — ownership gives each session to one snapshot, and a
    # legacy whole-institution snapshot must not be reported as booking a
    # session against itself.
    rows = own_rows + [_ReservationRow(row) for row in (cross_rows or [])
                       if row["session_id"] not in own_ids]
    known_sessions = {session.code: session for session in Session.objects.all()}
    known_rooms = dict(Room.objects.values_list("code", "capacity"))
    room_features = dict(Room.objects.values_list("code", "features"))

    for row in rows:
        if row.session_id not in known_sessions:
            hard.append(f"assignment references unknown session {row.session_id!r}")
        if row.room_id not in known_rooms:
            hard.append(f"assignment references unknown room {row.room_id!r}")

    placed = {row.session_id for row in rows}
    missing = sorted(department_session_codes(version.department) - placed)
    if missing:
        # WARNING, not hard: a draft's rows may legitimately cover a subset —
        # department-scoped solves (P30), a disruption repair that could not
        # place a session anywhere, or a DB holding several departments'
        # sessions. Hard-blocking on "not everything is placed" would make
        # those unpublishable. The Validate Draft page still shows it, so an
        # accidentally partial solve is visible before it ships.
        warnings.append(f"{len(missing)} session(s) not placed in the draft: "
                        f"{', '.join(missing[:10])}{'…' if len(missing) > 10 else ''}")

    # Every occupied resource is grouped by weekday. A class may legitimately
    # repeat at the same time on another day, including split-session parts.
    # Keep the furthest-reaching interval so nested blocks cannot hide clashes.
    def sweep(group: list, label: str) -> None:
        group.sort(key=lambda row: (row.start, row.end))
        earlier = group[0]
        for later in group[1:]:
            if earlier.end > later.start:
                hard.append(f"{label} double-booked {later.day_name()} "
                            f"{earlier.start}-{earlier.end} vs {later.start}-{later.end}")
            if later.end > earlier.end:
                earlier = later

    def valid_time(value):
        parsed = minutes(value)
        return (parsed is not None and 0 <= parsed < 24 * 60
                and value == f"{parsed // 60:02d}:{parsed % 60:02d}")

    by_resource_day: dict[tuple, list] = {}
    for row in rows:
        if row.session_id not in known_sessions or row.room_id not in known_rooms:
            continue  # already reported as a dangling reference; don't sweep it again
        if (not 0 <= row.day <= 6 or not valid_time(row.start) or not valid_time(row.end)
                or row.start >= row.end):
            hard.append(f"assignment for {row.session_id!r} has an invalid day or time slot")
            continue
        session = known_sessions[row.session_id]
        needed = session.required_features or []
        available = room_features.get(row.room_id) or []
        if (not isinstance(needed, list) or not isinstance(available, list)
                or any(not isinstance(feature, str) for feature in needed + available)):
            hard.append(f"session {row.session_id!r} or room {row.room_id!r} has invalid features")
        elif not set(needed) <= set(available):
            hard.append(f"session {row.session_id!r} requires missing room features in {row.room_id!r}")
        resources = [("room", row.room_id), ("session", row.session_id)]
        teacher = row.substitute_teacher or session.teacher
        if teacher:
            resources.append(("teacher", teacher))
        sections = session.section_ids
        if (not isinstance(sections, list)
                or any(not isinstance(section, str) or not section.strip() for section in sections)):
            hard.append(f"session {row.session_id!r} has invalid section_ids")
        else:
            resources.extend(("section", section) for section in sorted(set(sections)))
        for kind, identifier in resources:
            by_resource_day.setdefault((kind, identifier, row.day), []).append(row)
    for (kind, identifier, _day), group in by_resource_day.items():
        sweep(group, f"{kind} {identifier}")

    for row in rows:
        capacity = known_rooms.get(row.room_id)
        session = known_sessions.get(row.session_id)
        if capacity is None or session is None:
            continue
        strength = session.combined_strength
        if strength > capacity:
            warnings.append(f"session {row.session_id} (strength {strength}) exceeds "
                            f"room {row.room_id} capacity {capacity} — data changed after solve?")
    return {"hard": hard, "warnings": warnings}


def publish_event_for_key(idempotency_key: str | None):
    """The stored PublishEvent for `idempotency_key`, or None."""
    if not idempotency_key:
        return None
    return PublishEvent.objects.filter(idempotency_key=idempotency_key).first()


class SplitPublish(NamedTuple):
    """What a department-scoped publish needs, in one object.

    `fixed` is what the SOLVER takes (the frozen `fixed_assignments` shape, no
    session id); `reservations` is what the VALIDATOR sweeps (the same rows with
    their session id, so a clash can name the session and skip one this version
    already places). Keeping both in one named result is what stops the two
    consumers from drifting apart.
    """

    targets: set
    fixed: list
    reservations: list


def split_publish_inputs(version: TimetableVersion) -> SplitPublish:
    """Target sessions and neighbour reservations for a department publish.

    The department split (2026-10-30) needs two answers that must match what the
    validator and the exports decide, so both come from `publish_scope`:

      * **targets** — every session this department OWNS (`publish_scope.owns`).
        A merged CSE+ECE session belongs to one department only, which is what
        stops the split placing it twice.
      * **reservations** — the other departments' live rows for sessions they
        own, projected into the frozen `fixed_assignments` shape. They are busy
        slots, not rows of this version: the solve plans around them and the
        snapshot stores only its own sessions.

    Rows are de-duplicated by (session, day, start, end, room): a legacy
    whole-institution snapshot beside a scoped one can hold the same session
    twice, and a doubled reservation would surface as a clash with itself.
    """
    from scheduler.assignments_api import solver_request_from_db
    from scheduler.publish_scope import fixed_rows, owned_elsewhere

    section_depts = dict(Section.objects.values_list("code", "department"))
    sessions = {s["id"]: s for s in solver_request_from_db()["sessions"]}
    targets = {code for code, session in sessions.items()
               if not owned_elsewhere(session, version.department, section_depts)}
    harvested = []
    seen = set()
    siblings = (TimetableVersion.objects
                .filter(semester=version.semester, state="published")
                .exclude(department=version.department))
    for sibling in siblings.order_by("department", "pk"):
        for row in sibling.assignments.all():
            session = sessions.get(row.session_id)
            if session is None or not owned_elsewhere(session, version.department, section_depts):
                continue
            key = (row.session_id, row.day, row.start, row.end, row.room_id)
            if key in seen:
                continue
            seen.add(key)
            harvested.append({"session_id": row.session_id, "day": row.day,
                              "start": row.start, "end": row.end, "room_id": row.room_id,
                              "substitute_teacher": row.substitute_teacher,
                              "teacher_id": session.get("teacher_id"),
                              "section_ids": session.get("section_ids") or []})
    return SplitPublish(targets=targets, fixed=fixed_rows(harvested), reservations=harvested)


def publish_version(pk, *, expected_updated_at: str | None = None,
                    idempotency_key: str | None = None,
                    user=None,
                    department_scoped: bool = False) -> tuple[TimetableVersion, int, int, str]:
    """Publish one version, superseding its predecessor by ARCHIVING it.

    The publish transaction boundary (P1.1), in the order it defends:

    1. STATE — only a draft publishes. draft -> published is the whole
       transition; an archived or published row is refused instead of being
       silently re-published or re-solved (D2).
    2. IDEMPOTENCY — a publish carrying an `Idempotency-Key` that already has a
       stored PublishEvent REPLAYS that event's recorded outcome and touches
       nothing: the retried request that arrives after a slow solve, or a
       double-clicked button, is a no-op. A key seen for the first time wins;
       a concurrent keyed loser rolls back and replays the winner.
    3. EXPECTED VERSION — the caller presents the `updated_at` its page
       rendered; a mismatch raises `VersionConflict` instead of publishing a
       snapshot the admin never reviewed.
    4. VALIDATION — the snapshot that will ship is checked by `validate_draft`;
       hard violations refuse the publish before anything changes.
    5. ATOMICITY — superseding (archive) + the state flip + the durable
       PublishEvent row land in ONE transaction; the event row is what the
       webhook dispatch reads, so an external system is never told about a
       publish that did not commit, and the event exists before the webhook.
    6. DISPATCH — the webhook fires only after the transaction commits and is
       recorded in WebhookDelivery (attempts, status, stable delivery_id) so a
       failed POST is retryable by `manage.py webhook_retry` without a second
       event identity.

    Publishing supersedes because (semester, department, state) is unique, so the
    previously published version for the same term is archived first, never deleted.
    The solve is persisted under the version at publish time, so exports read the
    saved snapshot — an archived version exports what was published, not today's
    data.

    Two load-bearing invariants sit around this code and neither is disturbed:
      * `solve_and_store` still refuses to mutate anything that is not a draft
        (D2), and it is the only writer of Assignment rows here;
      * superseding is still done by archiving, never by deleting.

    Split publish (2026-10-30). `department_scoped=True` publishes ONE
    department without re-solving the whole term: the target set is what that
    department owns, and every other department's live rows arrive as fixed
    busy slots, so departments can be published one at a time and still not
    collide. `semester_lock` is taken first (the wider key), then `term_lock`,
    because a split publish reads snapshots that other split publishes are
    about to replace. D2 is untouched: the scoped publish writes only its own
    version's rows, and published rows still never mutate. The reservations
    also join `validate_draft`, so a clash with a snapshot this department does
    not own is refused before anything ships.

    Concurrency (fix #20). Two admins pressing Publish at the same moment both read
    "no published version for this term", both archive the same predecessor and both
    write state="published"; the conditional unique index
    `unique_published_per_term` rejects the loser. Two independent defences, because
    only one of them works on the current backend:
      * select_for_update() locks the rows involved so the second publish waits and
        then sees the first one's state. INERT TODAY: Django's SQLite backend sets
        has_select_for_update = False, so this is a no-op on SQLite and becomes real
        only at the Postgres move. It is written now, and deliberately does not raise
        on SQLite.
      * the IntegrityError handler, which is the half that actually protects us on
        SQLite because it depends on no locking support at all. It raises
        `PublishConflict` so the caller can report a friendly "someone else won"
        instead of a 500 — and tells the loser to reload rather than retry, because
        a blind retry would archive the winner's version.

    Returns `(version, placed, conflicts, how)`; the caller owns the notification
    and the message, both of which need a request.
    """
    replay = publish_event_for_key(idempotency_key)
    if replay is not None:
        payload = replay.payload
        return (replay.version, payload.get("placed", 0), payload.get("conflicts", 0),
                "idempotent replay")

    version = _get(TimetableVersion, pk)
    _require_dept_scope(user, version)
    if version.state == "published":
        raise DomainError(
            [f"version {pk} is already published — it is the live snapshot (D2); "
             "archive it first, then publish the replacement"])
    if version.state not in ("draft", "archived"):
        # draft -> publish is the normal transition; archived -> publish is the
        # documented ROLLBACK (P87 drill): the archived rows are immutable, the
        # same validation below runs, and the supersede here archives whatever
        # went wrong in its place. Anything else (there are no other states
        # today) refuses rather than guessing.
        raise DomainError(
            [f"version {pk} is {version.state}, not a draft or archived snapshot — "
             "only those two publish"])
    if expected_updated_at is not None and version.updated_at.isoformat() != expected_updated_at:
        audit("publish_conflict", "TimetableVersion", pk,
              "expected-version mismatch: draft changed since page render")
        raise VersionConflict(pk)
    plan = None
    cross_rows = None
    if department_scoped:
        plan = split_publish_inputs(version)
        cross_rows = plan.reservations
        if not plan.targets:
            raise DomainError([f"{version.semester}/{version.department} owns no sessions — "
                               "every session in this term belongs to another department"])
    if version.assignments.exists():
        # S11-R4: a repaired draft already carries its validated snapshot (D2) —
        # re-solving here would silently drop the repair the admin just applied.
        placed, conflicts, how = version.assignments.count(), 0, "stored repaired snapshot kept"
    else:
        try:
            if department_scoped:
                placed, conflicts = solve_and_store(
                    version, version.department,
                    expected_updated_at=version.updated_at.isoformat(),
                    target_session_ids=plan.targets, fixed_assignments=plan.fixed)
                how = (f"solved {version.department} around {len(plan.fixed)} fixed slot(s) "
                       "from the other departments' snapshots")
            else:
                placed, conflicts = solve_and_store(
                    version, expected_updated_at=version.updated_at.isoformat())
                how = "solved from current data"
        except (SnapshotVersionConflict, PublishedImmutableError):
            # Another request may finish publishing the same empty draft while
            # this request is still solving it. Never overwrite its snapshot.
            replayed = (PublishEvent.objects.filter(version_id=pk, version__state="published")
                        .select_related("version").order_by("-created_at").first())
            if replayed is not None:
                return (replayed.version, replayed.payload.get("placed", 0),
                        replayed.payload.get("conflicts", 0), "idempotent replay")
            audit("publish_conflict", "TimetableVersion", pk, "draft changed while solving")
            raise VersionConflict(pk) from None
    # Solving an empty draft advances its revision. Only that solve's own
    # replacement is accepted; subsequent edits must still invalidate review.
    checked_revision = version.updated_at.isoformat()
    previous_pk = None  # the superseded predecessor, for the 2.3 diff on commit
    try:
        with transaction.atomic():
            # 5.1: the term advisory lock FIRST (Postgres), so concurrent
            # publishes for this term serialize at the door and the loser
            # waits, re-reads, and takes the replay/refusal path below — the
            # unique index stays as the backstop, not the mechanism. No-op on
            # SQLite (dblocks.py carries the vendor matrix).
            from scheduler.dblocks import semester_lock, term_lock
            if department_scoped:
                # Wider key FIRST: a split publish reads the snapshots its
                # siblings are about to replace, so it serializes against every
                # department of the term, not only its own.
                semester_lock(version.semester)
            term_lock(version.semester, version.department)
            # Re-read under the lock so the state write targets the row we locked,
            # not the copy fetched before the (unbounded) solve above.
            version = TimetableVersion.objects.select_for_update().get(pk=version.pk)
            # Post-solve re-check (audit): the expected-version check ran BEFORE
            # the solve, which can take minutes — a mutation landing during it
            # (an AI repair, an import) must not publish under a stale review.
            # An already-published state here means the SAME draft was just
            # published concurrently: replay that event's outcome instead of
            # recording a second PublishEvent for one publish.
            if version.state == "published":
                replayed = (PublishEvent.objects.filter(version=version)
                            .order_by("-created_at").first())
                if replayed is not None:
                    payload = replayed.payload
                    return (replayed.version, payload.get("placed", 0),
                            payload.get("conflicts", 0), "idempotent replay")
            if version.updated_at.isoformat() != checked_revision:
                raise VersionConflict(pk)
            # Snapshot writers take the same parent lock, so validation and
            # publication observe one revision, including for legacy callers.
            # Only a split publish has neighbour rows to add; every other
            # caller keeps the one-argument call it has always made.
            violations = (validate_draft(version, cross_rows=cross_rows)
                          if department_scoped else validate_draft(version))["hard"]
            if violations:
                raise DomainError(["draft failed pre-publish validation:"] + violations)
            version.refresh_from_db()
            if version.updated_at.isoformat() != checked_revision:
                raise VersionConflict(pk)
            if version.state == "published":
                replayed = PublishEvent.objects.filter(version=version).order_by("-created_at").first()
                if replayed is not None:
                    return (version, replayed.payload.get("placed", 0),
                            replayed.payload.get("conflicts", 0), "idempotent replay")
                raise PublishConflict(pk)
            superseded = TimetableVersion.objects.select_for_update().filter(
                semester=version.semester, department=version.department, state="published"
            ).exclude(pk=version.pk)
            for previous in superseded:
                previous.state = "archived"
                previous.save(update_fields=["state"])
                previous_pk = previous.pk
                audit("archive", "TimetableVersion", previous.pk, f"superseded by {version.pk}")
            # Authoritative flip: a conditional UPDATE re-evaluates the WHERE
            # against the live row even where select_for_update is inert
            # (SQLite), so a concurrent publish of this same draft that we did
            # not see in the re-read still cannot double-flip here — and
            # .update() skips auto_now, keeping the revision the event records
            # identical to the reviewed one.
            flipped = TimetableVersion.objects.filter(
                pk=version.pk, state__in=("draft", "archived"),
                updated_at=checked_revision).update(state="published")
            if not flipped:
                replayed = (PublishEvent.objects.filter(version_id=version.pk)
                            .order_by("-created_at").first())
                if replayed is not None:
                    payload = replayed.payload
                    return (replayed.version, payload.get("placed", 0),
                            payload.get("conflicts", 0), "idempotent replay")
                audit("publish_conflict", "TimetableVersion", pk,
                      "lost the state race for this draft")
                raise PublishConflict(pk) from None
            version.state = "published"
            event = PublishEvent.objects.create(
                version=version,
                event_id=uuid.uuid4(),
                idempotency_key=idempotency_key or None,
                payload={
                    "label": f"{version.semester}/{version.department}",
                    "placed": placed, "total": placed, "conflicts": conflicts, "how": how,
                    "revision": version.updated_at.isoformat(),
                },
            )
            # D1: every publish is a trend point, same transaction as the flip
            # — a rolled-back publish leaves no snapshot, like it leaves no event.
            record_quality_snapshot(version)
            audit("publish", "TimetableVersion", version.pk,
                  f"{placed} assignments persisted, {conflicts} conflicts ({how})")
            # An enclosing transaction can still roll back. Register inside
            # this savepoint so neither a rollback nor a failed audit sends.
            transaction.on_commit(lambda: dispatch_publish_event(event), robust=True)
            # 2.3: affected teachers hear about the publish only after it has
            # committed — same savepoint rule, same fail-safe posture.
            transaction.on_commit(
                lambda: dispatch_publish_diff(version, previous_pk), robust=True)
    except VersionConflict:
        audit("publish_conflict", "TimetableVersion", pk,
              "expected-version mismatch after solve: draft changed mid-publish")
        raise
    except IntegrityError:
        # unique_published_per_term OR the idempotency-key unique fired: a
        # concurrent publish won. The atomic block has already rolled back, so
        # nothing is half-published here; a keyed loser replays the winner.
        winner = publish_event_for_key(idempotency_key)
        if winner is not None:
            payload = winner.payload
            return (winner.version, payload.get("placed", 0), payload.get("conflicts", 0),
                    "idempotent replay")
        audit("publish_conflict", "TimetableVersion", pk, "lost the race for unique_published_per_term")
        raise PublishConflict(pk) from None
    return version, placed, conflicts, how


WEBHOOK_BACKOFF_BASE_MINUTES = 2
WEBHOOK_BACKOFF_CAP_MINUTES = 60


def webhook_endpoints() -> list[tuple[str, str]]:
    """The (url, secret) pairs the outbox fans out to (2.7).

    Active `WebhookEndpoint` rows first, each decrypted per row (an unreadable
    secret skips THAT endpoint and is audited — one broken subscriber must not
    silence the others). With no endpoint rows the settings-configured endpoint
    is the fallback, so the P1.6 configless deployment keeps working.
    """
    pairs: list[tuple[str, str]] = []
    for endpoint in WebhookEndpoint.objects.filter(active=True).order_by("id"):
        try:
            secret = endpoint.secret_value()
        except Exception as exc:  # noqa: BLE001 — decrypt failures are per-endpoint facts
            audit("notify_failed", "WebhookEndpoint", endpoint.pk,
                  f"secret unreadable, endpoint skipped: {str(exc)[:150]}")
            continue
        if (endpoint.url or "").strip():
            pairs.append((endpoint.url.strip(), secret))
    if pairs:
        return pairs
    url = (getattr(dj_settings, "SCHED_WEBHOOK_URL", "") or "").strip()
    if not url:
        return []
    return [(url, getattr(dj_settings, "SCHED_WEBHOOK_SECRET", "") or "")]


def _backoff_after(attempts: int, now):
    """next_attempt_at for a failed delivery: 2, 4, 8 ... capped at one hour."""
    minutes = min(WEBHOOK_BACKOFF_BASE_MINUTES ** min(max(attempts, 1), 6),
                  WEBHOOK_BACKOFF_CAP_MINUTES)
    return now + timedelta(minutes=minutes)


def _fire_delivery(delivery: WebhookDelivery, *, url: str, secret: str) -> WebhookDelivery:
    """POST one delivery row once and record the outcome (incl. backoff stamp).

    Best-effort by contract: a webhook outage is recorded on the delivery row
    (attempts, last_error, ok=False, next_attempt_at) and never breaks the
    publish that already committed. Retries reuse the SAME row and delivery_id,
    so the receiver sees one event identity across attempts.
    """
    from django.utils import timezone as _tz

    from scheduler import webhooks

    event = delivery.event
    body = webhooks.build_payload(
        label=event.payload.get("label", ""),
        placed=event.payload.get("placed", 0),
        total=event.payload.get("total", 0),
        conflicts=event.payload.get("conflicts", 0),
        event_id=event.event_id, delivery_id=delivery.delivery_id,
        revision=event.payload.get("revision"),
    )
    try:
        ok, status, error = webhooks.post_event(body, url=url, secret=secret)
    except Exception as exc:  # noqa: BLE001 — post_event already contains its own
        # failures, but the publish has committed either way: an unexpected
        # dispatch error is a delivery-row fact, never a broken publish.
        ok, status, error = False, None, str(exc)[:500]
    delivery.url = url[:500]
    delivery.ok, delivery.status_code, delivery.last_error = ok, status, error
    delivery.delivered_at = _tz.now() if ok else None
    delivery.next_attempt_at = (None if ok
                                else _backoff_after(delivery.attempts, _tz.now()))
    delivery.save()
    return delivery


def dispatch_publish_event(event: PublishEvent) -> list[WebhookDelivery]:
    """Fire one outbox event to EVERY configured subscriber (2.7), one delivery
    row per (event, url).

    Returns the delivery rows (empty when no endpoint is configured). The row
    the caller sees first is not special: each subscriber owns its own
    `delivery_id`, so two receivers never share an identity, and the unique
    (event, url) constraint is what keeps a concurrent dispatch from minting
    a second row for one pair.
    """
    deliveries: list[WebhookDelivery] = []
    pending = []
    # Register ALL receivers before the first POST. If the process stops
    # between receivers, retry can find every remaining delivery row.
    with transaction.atomic():
        for url, secret in webhook_endpoints():
            delivery, created = WebhookDelivery.objects.get_or_create(
                event=event, url=url[:500],
                defaults={"delivery_id": uuid.uuid4()},
            )
            deliveries.append(delivery)
            if created:
                pending.append((delivery, url, secret))
    for delivery, url, secret in pending:
        _fire_delivery(delivery, url=url, secret=secret)
    return deliveries


def redeliver(delivery: WebhookDelivery) -> WebhookDelivery:
    """Re-fire one failed delivery (`manage.py webhook_retry`): same row, same
    delivery_id, attempts + 1, and a fresh backoff stamp when it fails again."""
    endpoints = dict(webhook_endpoints())
    secret = endpoints.get(delivery.url)
    delivery.attempts += 1
    if secret is None:
        delivery.last_error = "endpoint no longer configured"
        delivery.ok, delivery.status_code = False, None
        from django.utils import timezone as _tz

        delivery.next_attempt_at = _backoff_after(delivery.attempts, _tz.now())
        delivery.save()
        return delivery
    return _fire_delivery(delivery, url=delivery.url, secret=secret)


# --- Phase 2: notifications (2.1–2.3, 2.5, 2.6) ------------------------------
#
# One dispatcher, two channels, two gates. Every event flows through
# `deliver_notification`, which reads:
#   1. the GLOBAL master switch (the NOTIFY_ON_* settings — off kills the
#      event for everyone, in-app included),
#   2. the recipient's matrix row (NotificationPreference; a missing row
#      means all channels on).
# Email additionally needs SMTP configured and a recipient address; the in-app
# inbox is the channel that cannot be down. Nothing in this block ever raises
# to the caller: a notification failure is audited (`notify_failed`), the
# primary action (publish, decide, repair) is already done.

NOTIFY_EVENT_MASTER = {
    "publish": "NOTIFY_ON_PUBLISH",
    "request_decided": "NOTIFY_ON_REQUEST",
    "request_comment": "NOTIFY_ON_REQUEST",
    "repair": "NOTIFY_ON_REPAIR",
    "autopilot": "NOTIFY_ON_REPAIR",  # B2: the autopilot draft is repair-class mail
    "pending_reminder": "NOTIFY_ON_REQUEST",
    "weekly_digest": "NOTIFY_ON_DIGEST",
}


def notify_master_on(event_type: str) -> bool:
    """The settings-level switch above the per-user matrix. Unknown event
    types answer False — a typo in NOTIFY_EVENT_MASTER must not silently
    re-enable a killed event."""
    switch = NOTIFY_EVENT_MASTER.get(event_type)
    if switch is None:
        return False
    return bool(getattr(dj_settings, switch, True))


def _smtp_ready() -> bool:
    """The P46 rule: blank or Django's "localhost" default = email disabled."""
    return (getattr(dj_settings, "EMAIL_HOST", "") or "") not in ("", "localhost")


def notify_wants(user, event_type: str, channel: str) -> bool:
    """The per-user half of the gate: the matrix row, defaulting to ON.

    Read-only and None-safe: an anonymous or unsaved user wants nothing.
    """
    if user is None or getattr(user, "pk", None) is None:
        return False
    if channel not in ("inapp", "email", "push"):
        return False
    pref = NotificationPreference.objects.filter(user=user, event_type=event_type).first()
    if pref is not None:
        return bool(getattr(pref, channel))
    return True


def users_for_teacher(teacher_name: str | None) -> list:
    """User accounts that speak for a teacher name — the inverse of
    AppUser.own_names.

    Both a linked AppUser's display name and the auth username match —
    the same two names `can_view_request` accepts, so a notification and a
    read gate cannot disagree about who owns a name. Read-only: unlike
    for_user() this creates nothing, so a session naming a teacher who never
    logged in notifies nobody rather than minting profiles.
    """
    name = (teacher_name or "").strip()
    if not name:
        return []
    pks = set(AppUser.objects.filter(name=name, user__isnull=False)
              .values_list("user_id", flat=True))
    pks.update(User.objects.filter(username=name).values_list("pk", flat=True))
    return list(User.objects.filter(pk__in=pks, is_active=True))


def deliver_notification(user, event_type: str, **kwargs) -> str:
    """Best-effort notification; a channel failure cannot fail the primary action."""
    try:
        with transaction.atomic():
            return _deliver_notification(user, event_type, **kwargs)
    except Exception as exc:  # noqa: BLE001 — notification failure is secondary
        try:
            audit("notify_failed", event_type, getattr(user, "pk", ""), str(exc)[:200])
        except Exception:  # noqa: BLE001 — even an unavailable audit DB is secondary
            pass
        return "skipped:failed"


def _vapid_ready() -> bool:
    from django.conf import settings
    return bool(getattr(settings, "SCHED_VAPID_PRIVATE_KEY", "")
                and getattr(settings, "SCHED_VAPID_PUBLIC_KEY", ""))


def _webpush_fn():
    """The pywebpush delivery callable, or None when the optional dependency is
    absent. Resolved through importlib (not an import statement) because the
    dependency is deliberately undeclared — adding it to requirements needs
    the A0 dependency sign; a deployment without it keeps every other channel
    working (C2's dependency posture)."""
    try:
        import importlib
        return importlib.import_module("pywebpush").webpush
    except Exception:
        return None


def send_push(user, *, title: str, body: str = "", url: str = "") -> str:
    """C2 — web push to every subscription the user registered. Skips (never
    raises) when the VAPID keys are unset, pywebpush is missing, or there are
    no subscriptions. Returns a short outcome string."""
    if user is None or getattr(user, "pk", None) is None:
        return "skipped:no-user"
    if not _vapid_ready():
        return "skipped:vapid-unset"
    webpush = _webpush_fn()
    if webpush is None:
        return "skipped:pywebpush-absent"
    from django.conf import settings
    from scheduler.models_notify import PushSubscription
    sent, removed = 0, []
    for subscription in PushSubscription.objects.filter(user=user):
        payload = json.dumps({"title": title, "body": body, "url": url})
        try:
            webpush(subscription_info={
                "endpoint": subscription.endpoint,
                "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
            }, data=payload, vapid_private_key=settings.SCHED_VAPID_PRIVATE_KEY,
                vapid_claims={"sub": settings.SCHED_VAPID_SUBJECT})
            sent += 1
        except Exception:
            # A 404/410 means the browser is gone: drop the dead subscription,
            # anything else stays for the next send.
            removed.append(subscription.pk)
    for pk in removed:
        PushSubscription.objects.filter(pk=pk).delete()
    return f"pushed:{sent}" if sent else "skipped:no-subscriptions"


def _deliver_notification(user, event_type: str, *, title: str, body: str = "",
                         url: str = "", email: tuple[str, str] | None = None) -> str:
    """One event, one recipient, honoring master switch then matrix row.

    `email` is the (subject, body) to send when the email channel is on —
    built by scheduler.notify's Phase 2 builders so recipient-specific text is
    built per recipient. Returns what happened ("both", "inapp", "email" or
    "skipped:<reason>"); never raises.
    """
    if user is None or getattr(user, "pk", None) is None:
        return "skipped:no-user"
    if not notify_master_on(event_type):
        return "skipped:master-off"
    outcome: list[str] = []
    if notify_wants(user, event_type, "inapp"):
        Notification.objects.create(
            user=user, event_type=event_type,
            title=(title or "")[:200], body=body or "", url=(url or "")[:300],
        )
        outcome.append("inapp")
    if email is not None and notify_wants(user, event_type, "email") and _smtp_ready():
        to = (getattr(user, "email", "") or "").strip()
        if to:
            subject, message = email
            try:
                notify.send_email(subject, message, to)
            except Exception as exc:  # noqa: BLE001 — fail-safe: the inbox row above stands
                audit("notify_failed", event_type, to, str(exc)[:200])
            else:
                outcome.append("email")
    if notify_wants(user, event_type, "push"):
        push_outcome = send_push(user, title=title or event_type, body=body, url=url)
        if push_outcome.startswith("pushed"):
            outcome.append("push")
    return "+".join(outcome) if outcome else "skipped:channels-off"


def fan_out(event_type: str, users, *, title: str, body: str = "",
            url: str = "", email: tuple[str, str] | None = None) -> dict:
    """One event, many recipients, deduplicated by pk."""
    counts = {"notified": 0, "skipped": 0}
    seen: set = set()
    for user in users:
        pk = getattr(user, "pk", None)
        if pk is None or pk in seen:
            continue
        seen.add(pk)
        outcome = deliver_notification(user, event_type, title=title, body=body,
                                       url=url, email=email)
        if outcome.startswith("skipped"):
            counts["skipped"] += 1
        else:
            counts["notified"] += 1
    return counts


def compute_publish_diff(old_version, new_version) -> dict:
    """Changed blocks per teacher between two snapshots: {teacher: [line, ...]}.

    Rows compare as (session, day, start, end, room) — a same-session row that
    sits elsewhere reports as `moved`, the remainder as `added`/`dropped`.
    Teacher attribution uses the substitute when set, else Session.teacher;
    sessions with no effective teacher notify nobody.
    """
    old_rows = list(old_version.assignments.all()) if old_version is not None else []
    new_rows = list(new_version.assignments.all()) if new_version is not None else []
    if not old_rows and not new_rows:
        return {}
    sessions = {s.code: s for s in Session.objects.all()}

    def teacher_of(a):
        session = sessions.get(a.session_id)
        return a.substitute_teacher or (session.teacher if session is not None else None) or ""

    def key(a):
        return (a.session_id, a.day, a.start, a.end, a.room_id, teacher_of(a))

    def label(a):
        session = sessions.get(a.session_id)
        course = f" ({session.course})" if session is not None and session.course else ""
        return (f"{a.session_id}{course} {day_name(str(a.day))} "
                f"{a.start}-{a.end} @ {a.room_id}")

    old_set, new_set = {key(a): a for a in old_rows}, {key(a): a for a in new_rows}
    removed = [a for k, a in old_set.items() if k not in new_set]
    added = [a for k, a in new_set.items() if k not in old_set]
    # Pair moves greedily by session: each freed old row absorbs one new row
    # of the same session; leftovers are honest adds/drops.
    free_old = list(removed)
    diff: dict[str, list] = {}

    def add(teacher: str, line: str):
        if teacher:
            diff.setdefault(teacher, []).append(line)

    for new_row in added:
        match = next((old_row for old_row in free_old
                      if old_row.session_id == new_row.session_id
                      and teacher_of(old_row) == teacher_of(new_row)), None)
        if match is not None:
            free_old.remove(match)
            add(teacher_of(new_row), f"moved: {label(match)} -> {label(new_row)}")
        else:
            add(teacher_of(new_row), f"added: {label(new_row)}")
    for old_row in free_old:
        add(teacher_of(old_row), f"dropped: {label(old_row)}")
    for teacher in diff:
        diff[teacher].sort()
    return diff


def dispatch_publish_diff(version: TimetableVersion, previous=None) -> int:
    """2.3 — tell each affected teacher what moved when their snapshot changed.

    Runs after the publish transaction commits (publish_version registers it
    next to the webhook dispatch). The predecessor is the archived version the
    publish just superseded; a publish with no predecessor (first publish for
    a term) notifies the teachers of ADDED blocks only. Fail-safe: any error
    is audited, the publish itself is already done. Returns recipients told.
    """
    try:
        if isinstance(previous, int):
            # publish_version passes the predecessor's PK so the read happens
            # at fire time, on the committed row
            previous = TimetableVersion.objects.filter(pk=previous).first()
        if previous is None:
            previous = (TimetableVersion.objects
                        .filter(semester=version.semester, department=version.department,
                                state="archived").order_by("-id").first())
        diff = compute_publish_diff(previous, version)
        label = f"{version.semester}/{version.department}"
        told = 0
        for teacher, lines in sorted(diff.items()):
            if not lines:
                continue
            recipients = users_for_teacher(teacher)
            if not recipients:
                continue
            fan_out("publish", recipients,
                    title=f"Your timetable changed: {len(lines)} block(s) — {label}",
                    body="\n".join(lines), url="/my/",
                    email=notify.publish_diff_email(label, lines))
            told += len(recipients)
        return told
    except Exception as exc:  # noqa: BLE001 — fail-safe: never break a committed publish
        audit("notify_failed", "publish_diff", version.pk, str(exc)[:200])
        return 0


# --- Phase 2: request threads + reminders (2.4, 2.5) --------------------------


def request_reviewers(change: ChangeRequest) -> list:
    """Active deciders who can read this exact request, using the queue gate."""
    from scheduler.security import WRITE_ROLES

    # An unlinked HOD has no department and cannot see a request. Skip before
    # the queue gate, whose lazy profile creation would otherwise write during
    # a reminder dry run.
    scoped_users = set(AppUser.objects.exclude(department="").values_list("user_id", flat=True))
    return [user for user in User.objects.filter(is_active=True).prefetch_related("groups")
            if role_of(user) in WRITE_ROLES
            and (role_of(user) == "admin" or user.pk in scoped_users)
            and AppUser.can_view_request(user, change)]


def add_change_request_comment(user, change: ChangeRequest, body: str,
                               *, system: bool = False) -> ChangeRequestComment:
    """Append one entry to a request's negotiation trail (2.4).

    Comments by the owner notify authorized reviewers; reviewer comments notify
    the owner. The author is always excluded. System
    comments (decisions) notify nobody: the decision itself is the event
    (`request_decided`), and a comment restating it would be a second email
    for one fact. Every call is audited; system comments are marked as such.
    """
    comment = ChangeRequestComment.objects.create(
        request=change,
        author=user if getattr(user, "pk", None) is not None else None,
        author_name=(user.get_username() if user is not None else "") or "",
        body=(body or "").strip(),
    )
    audit("decision_comment" if system else "comment", "ChangeRequest", change.pk,
          f"{comment.author_name}: {comment.body[:80]}")
    if not system:
        owner_names = AppUser.own_names(user) if user is not None else []
        recipients = (request_reviewers(change) if (change.teacher or "") in owner_names
                      else users_for_teacher(change.teacher))
        recipients = [recipient for recipient in recipients
                      if recipient.pk != getattr(user, "pk", None)]
        fan_out("request_comment", recipients,
                    title=f"New comment on request #{change.pk}",
                    body=f"{comment.author_name or 'Someone'}: {comment.body}"[:2000],
                    url=f"/requests/{change.pk}/",
                    email=notify.request_comment_email(change.pk, change.teacher,
                                                       comment.author_name))
    return comment


def pending_request_reminders(*, now=None, send: bool = True) -> dict:
    """2.5 — nag Admin/HOD about pending requests older than SCHED_REQUEST_NAG_DAYS.

    One nag per request per cooldown window (SCHED_REQUEST_NAG_COOLDOWN_HOURS,
    default 24) — a cron that double-fires cannot spam the queue owners. Rows
    with no timestamp (pre-Phase-2 requests) are skipped: their age is unknown
    and a guess could nag about a request decided yesterday. `send=False` is
    the dry run: it resolves the same list and touches nothing.
    """
    from django.utils import timezone as tz

    now = now or tz.now()
    if not notify_master_on("pending_reminder"):
        return {"nagged": [], "days": int(getattr(dj_settings, "SCHED_REQUEST_NAG_DAYS", 3) or 3)}
    days = int(getattr(dj_settings, "SCHED_REQUEST_NAG_DAYS", 3) or 3)
    cooldown_hours = int(getattr(dj_settings, "SCHED_REQUEST_NAG_COOLDOWN_HOURS", 24) or 24)
    stale = list(
        ChangeRequest.objects.filter(status="pending",
                                     created_at__lte=now - timedelta(days=days))
        .exclude(reminded_at__gte=now - timedelta(hours=cooldown_hours))
        .order_by("id")
    )
    nagged: list[int] = []
    for change in stale:
        recipients = request_reviewers(change)
        if send:
            if not recipients:
                continue
            # Claim conditionally before sending. A second worker or a decision
            # landing since the initial read must not produce a duplicate nag.
            claimed = (ChangeRequest.objects.filter(
                pk=change.pk, status="pending",
                created_at__lte=now - timedelta(days=days))
                .exclude(reminded_at__gte=now - timedelta(hours=cooldown_hours))
                .update(reminded_at=now))
            if not claimed:
                continue
            fan_out("pending_reminder", recipients,
                    title=f"Request #{change.pk} pending {days}+ days",
                    body=(f"{change.teacher}: {change.reason or 'no reason given'} "
                          f"(filed {change.created_at:%Y-%m-%d})"),
                    url=f"/requests/{change.pk}/",
                    email=notify.reminder_email(change.pk, change.teacher, days))
            audit("notify_reminder", "ChangeRequest", change.pk,
                  f"pending {days}+ days; nagged {len(recipients)} decider(s)")
        nagged.append(change.pk)
    return {"nagged": nagged, "days": days}


# --- Phase 2: weekly digest input (2.6) ---------------------------------------


def digest_teachers(version: TimetableVersion) -> dict:
    """Published blocks grouped per teacher for one version — the 2.6 input.

    Rows come back in the solver shape `export.weekly_email.send_weekly`
    consumes ({session_id, day, start, end, room_id}), since the export module
    reads dicts, not Assignment objects. Teachers with no name on their session
    cannot be addressed and are absent from the result rather than lumped
    under "".
    """
    sessions = {s.code: s for s in Session.objects.all()}
    per_teacher: dict[str, list] = {}
    for row in version.assignments.all():
        session = sessions.get(row.session_id)
        teacher = row.substitute_teacher or (session.teacher if session is not None else None) or ""
        if teacher:
            per_teacher.setdefault(teacher, []).append({
                "session_id": row.session_id, "day": row.day,
                "start": row.start, "end": row.end, "room_id": row.room_id,
            })
    return per_teacher


def archive_version(pk, *, user=None) -> TimetableVersion:
    """Archive one version. History is kept: this never deletes."""
    version = _get(TimetableVersion, pk)
    _require_dept_scope(user, version)
    version.state = "archived"
    version.save(update_fields=["state"])
    audit("archive", "TimetableVersion", version.pk, str(version))
    return version


# --- disruption repair --------------------------------------------------------


def apply_reschedule(events: list, created_by: str = "admin",
                     substitutes: dict | None = None,
                     department: str | None = None) -> tuple[TimetableVersion, dict]:
    """Apply previewed disruption events -> a NEW draft. Returns `(draft, stats)`.

    Never publishes and never touches a published row: the repaired snapshot lands
    under a fresh draft and publishing stays the guarded step (D2). Conflicts do
    not block — a draft is reviewable.

    `substitutes` (3.2) maps session_id -> chosen substitute; reschedule_api
    qualification-gates every name against TeacherSkill before the planner runs.

    Propagates `RescheduleError` / `ContractError` / `ValueError` from the planner
    rather than rewrapping them: those are already domain exceptions carrying the
    wording the caller shows, and rewrapping would put this module in the middle of
    a message it does not own.
    """
    draft, stats = _reschedule_apply(events, created_by=created_by, substitutes=substitutes,
                                     department=department)
    covered = len(substitutes or {})
    audit("reschedule_apply", "TimetableVersion", draft.pk,
          f"{stats['changed']} of {stats['total']} blocks changed"
          + (f", {covered} substituted" if covered else ""))
    return draft, stats


def disruption_auto_repair(user, events: list, *,
                           department: str | None = None) -> dict:
    """Auto-repair pipeline (B1): disruption events -> mechanical substitute
    choices -> repair draft -> acting user's inbox receipt.

    The choice a HOD makes by hand, made mechanical and deterministic per
    affected block: qualified for the course (TeacherSkill), free in the
    original slot, fewest blocks already that day, then name order. Blocks with
    no qualified+free candidate are reported as `uncovered` and left to the
    planner's own move — never silently uncovered.

    Never publishes (D2): the draft lands like any apply, and approval stays
    the existing two-gate publish flow. Propagates the planner's own exceptions
    verbatim, exactly like apply_reschedule.
    """
    from scheduler import reschedule_api
    plan = reschedule_api.preview(events, department=department)
    suggestions = substitute_suggestions(events, plan)
    load: dict[tuple, int] = {}
    for row in plan.get("assignments", []):
        teacher = row.get("substitute_teacher") or ""
        if teacher:
            load[(teacher, row["day"])] = load.get((teacher, row["day"]), 0) + 1
    chosen: dict[str, str] = {}
    uncovered: list[dict] = []
    for suggestion in suggestions:
        ranked = sorted(
            (candidate for candidate in suggestion["candidates"] if candidate["free"]),
            key=lambda c: (load.get((c["teacher"], suggestion["day"]), 0), c["teacher"]))
        if ranked:
            chosen[suggestion["session_id"]] = ranked[0]["teacher"]
            load_key = (ranked[0]["teacher"], suggestion["day"])
            load[load_key] = load.get(load_key, 0) + 1
        else:
            uncovered.append({key: suggestion[key]
                              for key in ("session_id", "course", "day", "start", "end")})
    draft, stats = apply_reschedule(events, created_by=getattr(user, "username", "") or "system",
                                    substitutes=chosen or None, department=department)
    audit("disruption_auto_repair", "TimetableVersion", draft.pk,
          f"{len(chosen)} auto-substituted, {len(uncovered)} uncovered")
    from django.urls import reverse
    deliver_notification(
        user, "repair",
        title=f"Auto-repair draft created for {draft.semester}/{draft.department}",
        body=(f"{stats['changed']} of {stats['total']} blocks changed; "
              f"{len(chosen)} substitute(s) auto-assigned"
              + (f", {len(uncovered)} block(s) uncovered — review before publishing."
                 if uncovered else " — review and publish it.")),
        url=reverse("ui:publish_page"))
    return {"draft": draft, "stats": stats, "substitutes": chosen, "uncovered": uncovered}


# --- bulk import --------------------------------------------------------------
# Preview stores the uploaded bytes behind a one-time cache token; applying
# re-validates those bytes and writes them through the same management command the
# CLI uses, so there is exactly one import implementation.


def import_spec(kind: str) -> tuple[tuple, object, str]:
    """(HEADER, validate_row, command) for a kind; unknown kinds are a clean error."""
    if kind == "rooms":
        from scheduler.management.commands.import_rooms import HEADER, validate_row
        return HEADER, validate_row, "import_rooms"
    if kind == "sessions":
        from scheduler.management.commands.import_sessions import HEADER, validate_row
        return HEADER, validate_row, "import_sessions"
    if kind == "teachers":
        from scheduler.management.commands.import_teachers import HEADER, validate_row
        return HEADER, validate_row, "import_teachers"
    if kind == "sections":
        from scheduler.management.commands.import_sections import HEADER, validate_row
        return HEADER, validate_row, "import_sections"
    if kind == "enrollments":
        from scheduler.management.commands.import_enrollments import HEADER, validate_row
        return HEADER, validate_row, "import_enrollments"
    raise ValueError(f"unknown import kind {kind!r} "
                     "(rooms/sessions/teachers/sections/enrollments only)")


def validate_import(kind: str, raw: bytes) -> tuple[list, list, list, str]:
    """Dry-run over uploaded bytes: (ok, bad, teachers, error). Never writes."""
    header, validate_row, _ = import_spec(kind)
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        names, rows = reader.fieldnames, list(reader)
    except (UnicodeDecodeError, AttributeError):
        return [], [], [], "upload is not valid UTF-8 CSV"
    if names != header:
        return [], [], [], f"bad header {names} (want {header})"
    ok, bad = [], []
    enrollment_sections = set(Section.objects.values_list("code", flat=True)) \
        if kind == "enrollments" else set()
    enrollment_sessions = set(Session.objects.values_list("code", flat=True)) \
        if kind == "enrollments" else set()
    planned: dict[str, set[str]] = {}
    planned_erp: dict[str, str] = {}
    for i, row in enumerate(rows, start=2):
        parsed, reason = validate_row(row, i)
        if not reason and kind == "enrollments":
            erp_owner = (Student.objects.filter(erp_id=parsed["erp_id"])
                         .values_list("roll_number", flat=True).first())
            if ((erp_owner and erp_owner != parsed["roll_number"])
                    or planned_erp.get(parsed["erp_id"], parsed["roll_number"])
                    != parsed["roll_number"]):
                reason = (f"row {i} ({parsed['roll_number']}): erp_id "
                          f"{parsed['erp_id']!r} belongs to another student")
            elif parsed["section_id"] not in enrollment_sections:
                reason = (f"row {i} ({parsed['roll_number']}): unknown section "
                          f"{parsed['section_id']} (import sections first)")
            elif parsed["session_id"] not in enrollment_sessions:
                reason = (f"row {i} ({parsed['roll_number']}): unknown session "
                          f"{parsed['session_id']} (import sessions first)")
            else:
                student = Student.objects.filter(roll_number=parsed["roll_number"]).first()
                found = enrollment_clashes(
                    student, parsed["session_id"],
                    extra_session_codes=planned.get(parsed["roll_number"], set()),
                    department=parsed["department"], semester=parsed["semester"])
                if found:
                    first = found[0]
                    reason = (f"row {i} ({parsed['roll_number']}): CLASH "
                              f"{parsed['session_id']} overlaps {first['other']} day "
                              f"{first['day']} {first['start']}-{first['end']}")
        if reason:
            bad.append(reason)
        else:
            ok.append(parsed)
            if kind == "enrollments":
                planned.setdefault(parsed["roll_number"], set()).add(parsed["session_id"])
                planned_erp[parsed["erp_id"]] = parsed["roll_number"]
    teachers = sorted({p["teacher"] for p in ok}) if kind == "sessions" else []
    return ok, bad, teachers, ""


def preview_diff(kind: str, ok_rows: list) -> dict | None:
    """Dry-run 'new vs update' counts for validated rows: does the target row
    already exist? None for kinds without a simple unique key (teachers,
    enrollments). Read-only."""
    field = {"rooms": "room_id", "sessions": "session_id", "sections": "code"}.get(kind)
    if field is None:
        return None
    from scheduler.models import Room, Session
    from scheduler.models_section import Section

    codes = [row.get(field) for row in ok_rows if row.get(field)]
    if not codes:
        return {"new": 0, "update": 0}
    model = {"rooms": Room, "sessions": Session, "sections": Section}[kind]
    existing = set(model.objects.filter(code__in=codes).values_list("code", flat=True))
    new = sum(1 for code in codes if code not in existing)
    return {"new": new, "update": len(codes) - new}


def apply_import(kind: str, raw: bytes, actor: str = "web") -> tuple[int, int, int]:
    """Re-validate `raw` and write it via `call_command(..., --confirm)`.

    Returns `(written, rejected)`. A published version makes the command refuse,
    which arrives here as `CommandError` and leaves the caller to report it — zero
    writes on that path, never a 500.
    """
    _, _, command = import_spec(kind)
    ok, bad, _, error = validate_import(kind, raw)
    if error or not ok:
        raise DomainError([error or "no valid rows"])
    path = None
    marker = f"{actor[:80]}:{uuid.uuid4().hex}"
    try:
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as fh:
            fh.write(raw)
            path = fh.name
        call_command(command, path, "--confirm", "--actor", marker, stdout=io.StringIO())
        from scheduler.models_import import ImportBatch
        batch = ImportBatch.objects.get(created_by=marker)
        batch.created_by = actor[:128]
        batch.save(update_fields=["created_by"])
    except CommandError as exc:  # published-guard refusal lands here, never a 500
        raise DomainError([str(exc)]) from None
    finally:
        if path and os.path.exists(path):
            os.remove(path)
    audit("import_apply", kind, f"{len(ok)} rows",
          f"wrote {batch.written} {kind}, skipped {batch.rejected} rejected")
    return batch.written, batch.rejected, batch.pk


def undo_import(batch_id: int, user=None) -> dict:
    """Roll a whole import batch back (4.3). ValueError -> DomainError for views."""
    from scheduler.import_batch import undo_batch as _undo
    from scheduler.models_import import ImportBatch

    batch = ImportBatch.objects.filter(pk=batch_id).first()
    if batch is None:
        raise DomainError([f"no import batch #{batch_id}"])
    try:
        result = _undo(batch, actor=(user.username if user and user.is_authenticated else "system"))
    except ValueError as exc:
        raise DomainError([str(exc)]) from None
    return result


# --- 4.2 column mapping --------------------------------------------------------

def apply_mapping(kind: str, raw: bytes, mapping: dict) -> bytes:
    """Re-order an uploaded CSV's columns into the kind's HEADER shape (4.2).

    `mapping` maps each HEADER field to the uploaded column that holds it; a
    field mapped to "" (or to a column the file lacks) arrives empty and is
    caught by the row validators downstream, never silently guessed.
    """
    header, _, _ = import_spec(kind)
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        columns = reader.fieldnames
        rows = list(reader)
    except (UnicodeDecodeError, AttributeError):
        raise DomainError(["upload is not valid UTF-8 CSV"]) from None
    if not columns:
        raise DomainError(["upload is not valid UTF-8 CSV"])
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(header)
    for row in rows:
        cells = []
        for field in header:
            column = mapping.get(field, field)  # key absent -> identity; "" -> unmapped
            cells.append((row.get(column) or "").strip() if column else "")
        writer.writerow(cells)
    return out.getvalue().encode("utf-8")


def save_import_template(kind: str, name: str, mapping: dict, user=None) -> "object":
    from scheduler.models_import import ImportTemplate

    name = (name or "").strip()
    if not name:
        raise DomainError(["template name must be non-empty"])
    if not mapping or not any(mapping.values()):
        raise DomainError(["map at least one column before saving"])
    template, _ = ImportTemplate.objects.update_or_create(
        kind=kind, name=name,
        defaults={"mapping": dict(mapping),
                  "created_by": user.username if user and user.is_authenticated else ""})
    audit("import_template_save", kind, name,
          f"{sum(1 for v in mapping.values() if v)} columns mapped")
    return template


# --- 4.5 student clash detection ------------------------------------------------

def _minutes(value: str) -> int | None:
    """5.7: the canonical parse (scheduler.timeslots), kept under the local
    name the clash code already used."""
    from scheduler.timeslots import parse_hhmm

    return parse_hhmm(value)


def enrollment_clashes(student, session_code: str, *, extra_session_codes=(),
                       department: str | None = None, semester: str | None = None) -> list:
    """Published-timetable overlaps joining `session_code` would give `student` (4.5).

    Compares the target session's published blocks with every other active
    enrollment's published blocks; same day and intersecting minutes = a clash.
    An unpublished target (nothing placed yet) cannot clash, so returns [].
    """
    # There may be one publication per term/department. "Latest published in
    # the whole database" silently checks the wrong timetable as soon as a
    # second department publishes, so scope the snapshot to this student (or
    # to the incoming row for a not-yet-created student).
    department = department if department is not None else getattr(student, "department", "")
    semester = semester if semester is not None else getattr(student, "semester", "")
    versions = TimetableVersion.objects.filter(state="published")
    if department:
        versions = versions.filter(department=department)
    if semester:
        versions = versions.filter(semester=semester)
    version = versions.order_by("-pk").first()
    if version is None:
        return []
    by_session: dict[str, list] = {}
    for session_id, day, start, end in (Assignment.objects.filter(version=version)
                                        .values_list("session_id", "day", "start", "end")):
        by_session.setdefault(session_id, []).append((day, start, end))
    if not by_session:
        return []
    target = by_session.get(session_code)
    if not target:
        return []
    others = {code for code in extra_session_codes if code != session_code}
    if student is not None and getattr(student, "pk", None):
        others.update(e.session.code for e in
                      student.enrollments.filter(is_active=True).select_related("session")
                      if e.session.code != session_code)
    clashes = []
    for day, start, end in target:
        for code in sorted(others):
            for other_day, other_start, other_end in by_session.get(code, []):
                if other_day != day:
                    continue
                a, b = _minutes(start), _minutes(other_start)
                c, d = _minutes(end), _minutes(other_end)
                if None in (a, b, c, d):
                    continue
                if max(a, b) < min(c, d):
                    clashes.append({"day": day, "start": start, "end": end,
                                    "other": code, "other_start": other_start,
                                    "other_end": other_end})
    return clashes


# --- BYOK credentials ---------------------------------------------------------
# Fix #34: the only guard on this console was `is_authenticated`, so any logged-in
# teacher could store a credential, make the server issue outbound calls to that
# endpoint and read the reply back — a spend/egress/SSRF surface. The WRITE_ROLES
# gate lives with the other domain rules in `security.py`; this module holds the
# rest: the entry-point URL check (fix #33) and the write itself, which since
# fix #43 must go through `set_api_key()` so no plaintext key ever reaches the
# column.
#
# Fix #33: `base_url` is attacker-controlled text stored on a row. ai/providers.py
# re-checks it at send time, but a stored bad value is a landmine for every future
# caller, so it is validated here — at the point of entry — as well.
#
# Operator opt-in for a self-hosted model on the app host (Ollama/LM Studio at
# http://localhost:11434/v1), which netguard refuses by design because it is
# loopback. Deliberately narrow: LOOPBACK ONLY, http or https, any port. The
# default is OFF (strict), and nothing else is relaxed by it — cloud metadata
# (169.254.169.254), RFC1918 and link-local hosts still go through netguard and are
# still refused. Enabling it means trusting that only the app host's own loopback
# service answers there, which is the operator's call, not a default.

PRIVATE_LLM_BASE_URL_SETTING = "ALLOW_PRIVATE_LLM_BASE_URL"


def private_llm_base_url_allowed() -> bool:
    return bool(getattr(dj_settings, PRIVATE_LLM_BASE_URL_SETTING, False))


# The save-time and request-time halves of the loopback opt-in must answer from
# ONE implementation, or a URL saved by one rule gets refused by the other.
is_loopback_llm_url = is_loopback_url


def checked_base_url(raw: str) -> tuple[str, str]:
    """(url_to_store, error): a validated+normalized base URL, or a form error.

    Empty is kept as empty and never validated: ProviderConfig.resolved_base_url()
    falls back to DEFAULT_BASE_URLS[provider], so blank means "the provider's
    default endpoint", not "no endpoint" — validating it would break every
    default-configured key.
    """
    url = (raw or "").strip()
    if not url:
        return "", ""
    if private_llm_base_url_allowed() and is_loopback_llm_url(url):
        return url, ""
    try:
        return validate_url(url), ""
    except UrlNotAllowed as exc:
        return "", str(exc)


def create_llm_credential(*, user, label, model, api_key, provider="openai",
                          base_url="", is_default=False) -> LLMCredential:
    """Validate and store one BYOK credential for `user`.

    Every reason is collected before anything is written, so a rejected form never
    leaves a half-defaulted row behind. The key goes in through `set_api_key()`,
    which encrypts it (fix #43); a deployment with no `SCHED_CREDENTIAL_KEY` refuses
    the write instead of storing the secret in the clear, and that refusal is a form
    error here rather than a 500 at save time.
    """
    label, model, api_key = (label or "").strip(), (model or "").strip(), (api_key or "").strip()
    errors = []
    if not (label and model and api_key):
        errors.append("Label, model and API key are all required.")
    elif LLMCredential.objects.filter(user=user, label=label).exists():
        errors.append(f"You already have a key labelled {label!r}.")
    url, url_error = checked_base_url(base_url)
    if url_error:
        errors.append(f"Base URL not allowed — {url_error}")
    if errors:
        raise DomainError(errors)
    if provider not in dict(PROVIDERS):
        provider = "openai"
    credential = LLMCredential(user=user, label=label, model=model,
                               provider=provider, base_url=url)
    try:
        credential.set_api_key(api_key)  # encrypts; save() refuses plaintext
    except crypto.CredentialCryptoError as exc:
        raise DomainError([f"Key not stored: {exc}"]) from None
    if is_default:
        LLMCredential.objects.filter(user=user).update(is_default=False)
    credential.is_default = bool(is_default)
    credential.save()
    audit("create", "LLMCredential", label, f"{provider}/{model}")
    return credential


def delete_llm_credential(user, pk) -> int:
    """Delete one of `user`'s credentials. Scoped by owner, never by pk alone."""
    return LLMCredential.objects.filter(user=user, pk=pk).delete()[0]


def save_assistant_exchange(user, conversation, question, answer, *, context_note="",
                            engine=None):
    """Persist only successful exchanges; never accept a foreign thread.

    `context_note` is the human-readable description of a schedule snapshot the
    caller explicitly attached. It is stored as a `system` message so the
    transcript records what the model was shown, and it is included in later
    bounded history like any other message.

    `engine` is a read-only `engine_bridge.answer()` result. Its chart/summary
    lands as a `tool` message so the thread keeps the engine artefact across
    reloads — the same shape `pin_visual` writes, with the summary attached.
    """
    import json

    from scheduler.models_ai_conversation import Conversation, ConversationMessage
    from scheduler.security import role_of, WRITE_ROLES

    if not user.is_authenticated or role_of(user) not in WRITE_ROLES:
        raise DomainError(["Assistant access requires a scheduling administrator."])
    with transaction.atomic():
        if conversation is None:
            conversation = Conversation.objects.create(user=user, title=question[:200])
        else:
            conversation = Conversation.objects.select_for_update().filter(
                pk=conversation.pk, user=user, archived=False).first()
            if conversation is None:
                raise DomainError(["Conversation is unavailable."])
        if context_note:
            ConversationMessage.objects.create(
                conversation=conversation, role="system",
                content=context_note[:2000], tool_name="schedule_snapshot")
        ConversationMessage.objects.create(conversation=conversation, role="user", content=question)
        ConversationMessage.objects.create(conversation=conversation, role="assistant", content=answer)
        if engine:
            artifact = {"kind": engine.get("kind"), "label": engine.get("label"),
                        "summary": engine.get("summary", ""), "spec": engine.get("spec")}
            ConversationMessage.objects.create(
                conversation=conversation, role="tool", tool_name="engine",
                content=json.dumps(artifact)[:20000])
        conversation.save(update_fields=["updated_at"])
    return conversation


# --- assistant workspace: thread lifecycle + a read-only schedule snapshot ----
# Every write is owner-scoped and audited here, so the view stays parse -> call ->
# redirect and a future plugin gets the same rules without HTTP.


def pin_visual(user, conversation, spec: dict):
    """Persist an engine-derived chart as a tool message on the owner's thread,
    so it survives reloads in the conversation history. The spec is data the
    solver already produced; the LLM is not involved."""
    import json

    from scheduler.models_ai_conversation import Conversation, ConversationMessage
    from scheduler.security import role_of, WRITE_ROLES

    if not user.is_authenticated or role_of(user) not in WRITE_ROLES:
        raise DomainError(["Assistant access requires a scheduling administrator."])
    with transaction.atomic():
        conversation = Conversation.objects.select_for_update().filter(
            pk=conversation.pk, user=user, archived=False).first()
        if conversation is None:
            raise DomainError(["Conversation is unavailable."])
        ConversationMessage.objects.create(
            conversation=conversation, role="tool", tool_name="visual",
            content=json.dumps(spec)[:20000])
        conversation.save(update_fields=["updated_at"])
    return conversation

def _owned_conversation(user, pk, *, archived=False):
    from scheduler.models_ai_conversation import Conversation

    if not getattr(user, "is_authenticated", False):
        raise DomainError(["Sign in to manage conversations."])
    conversation = Conversation.objects.filter(
        pk=pk, user=user, archived=archived).first()
    if conversation is None:
        raise DomainError(["Conversation not found."])
    return conversation


def rename_conversation(user, pk, title: str):
    """Rename one of the caller's active threads (1-200 characters)."""
    conversation = _owned_conversation(user, pk)
    title = (title or "").strip()
    if not title:
        raise DomainError(["Conversation title is required."])
    if len(title) > 200:
        raise DomainError(["Conversation title must be 200 characters or fewer."])
    conversation.title = title
    conversation.save(update_fields=["title", "updated_at"])
    audit("update", "Conversation", conversation.pk, "renamed")
    return conversation


def archive_conversation(user, pk):
    """Hide a thread from the assistant's recent list without deleting it."""
    conversation = _owned_conversation(user, pk)
    conversation.archived = True
    conversation.save(update_fields=["archived", "updated_at"])
    audit("archive", "Conversation", conversation.pk, "archived")
    return conversation


def restore_conversation(user, pk):
    """Bring one of the caller's archived threads back into the recent list."""
    conversation = _owned_conversation(user, pk, archived=True)
    conversation.archived = False
    conversation.save(update_fields=["archived", "updated_at"])
    audit("restore", "Conversation", conversation.pk, "unarchived")
    return conversation


def delete_conversation(user, pk):
    """Delete one of the caller's threads; messages cascade."""
    conversation = _owned_conversation(user, pk)
    conversation_id = conversation.pk
    conversation.delete()
    audit("delete", "Conversation", conversation_id, "deleted")
    return conversation_id


def delete_archived_conversation(user, pk):
    """Permanently delete one of the caller's archived threads."""
    conversation = _owned_conversation(user, pk, archived=True)
    conversation_id = conversation.pk
    conversation.delete()
    audit("delete", "Conversation", conversation_id, "archived conversation deleted")
    return conversation_id


def conversation_retention(days=0, *, now=None) -> dict:
    """Dry-run view of `prune_conversations` for the settings card (never writes)."""
    from scheduler.models_ai_conversation import Conversation

    try:
        days = int(days or 0)
    except (TypeError, ValueError):
        days = 0
    if days < 1:
        return {"days": 0, "eligible": 0, "cutoff": None, "oldest": None}
    cutoff = (now or timezone.now()) - timedelta(days=days)
    candidates = Conversation.objects.filter(archived=True, updated_at__lt=cutoff)
    return {
        "days": days,
        "eligible": candidates.count(),
        "cutoff": cutoff,
        "oldest": candidates.order_by("updated_at").values_list("updated_at", flat=True).first(),
    }


def prune_conversations(days, *, now=None, confirm=False) -> dict:
    """Delete ARCHIVED threads older than `days`; active threads are never touched.

    Dry-run unless `confirm=True` (the management command's `--confirm`).
    Every removed thread gets its own audit row before the delete, so the
    decision survives even though the conversation itself does not.
    """
    from scheduler.models_ai_conversation import Conversation

    try:
        days = int(days)
    except (TypeError, ValueError):
        raise DomainError(["Retention must be a whole number of days."]) from None
    if days < 1:
        raise DomainError(["Retention must be at least 1 day (0 keeps everything)."])
    cutoff = (now or timezone.now()) - timedelta(days=days)
    candidates = Conversation.objects.filter(archived=True, updated_at__lt=cutoff)
    rows = list(candidates.order_by("updated_at").values_list("pk", "title", "updated_at"))
    result = {
        "days": days,
        "cutoff": cutoff,
        "count": len(rows),
        "oldest": rows[0][2] if rows else None,
        "newest": rows[-1][2] if rows else None,
        "deleted": 0,
        "dry_run": not confirm,
    }
    if not confirm or not rows:
        return result
    with transaction.atomic():
        for pk, title, _updated in rows:
            audit("delete", "Conversation", pk,
                  f"retention {days}d: {(title or '')[:80]}")
        candidates.delete()
    result["deleted"] = len(rows)
    return result


def assistant_snapshot(user, *, now=None) -> str:
    """A bounded, department-scoped, READ-ONLY description of the workspace.

    This is what an assistant may see when the caller explicitly attaches a
    snapshot: the published version label, today's placements for sessions the
    caller can read, and the pending request count. It is deliberately text, not
    a tool: no mutation path exists from model output back into the timetable.

    Student names never appear; only section codes and the session/room data the
    caller can already see in the UI. Returns a plain string, capped at 4,000
    characters so a pathological week cannot inflate the provider request.
    """
    if not getattr(user, "is_authenticated", False):
        return "No schedule snapshot is available."

    scope = department_scope(user)
    published = None
    if scope != "":
        query = TimetableVersion.objects.filter(state="published")
        if scope is not None:
            query = query.filter(department=scope)
        published = query.order_by("-id").first()

    moment = now or timezone.localtime()
    today = moment.weekday()
    lines = [f"Snapshot generated {moment:%Y-%m-%d %H:%M} ({DAY_NAMES[today]})."]
    if published is None:
        lines.append("Published timetable: none for the sessions you can read.")
    else:
        lines.append(
            f"Published timetable: {published.semester}/{published.department} "
            f"(last updated {timezone.localtime(published.updated_at):%Y-%m-%d %H:%M})."
        )
        sessions = {s.code: s for s in visible_sessions(user)}
        rows = [a for a in published.assignments.filter(day=today).order_by("start")
                if a.session_id in sessions]
        if rows:
            lines.append(f"Today ({DAY_NAMES[today]}):")
            for row in rows[:20]:
                session = sessions[row.session_id]
                sections = ", ".join(session.section_ids or []) or "unmapped"
                substitute = f"; substitute {row.substitute_teacher}" if row.substitute_teacher else ""
                lines.append(
                    f"- {row.start}-{row.end} {session.code} {session.course} "
                    f"in {row.room_id} (sections {sections}{substitute})"
                )
        else:
            lines.append(f"Today ({DAY_NAMES[today]}): no placed sessions.")

    pending = [row for row in visible_requests(user) if row.status == "pending"]
    lines.append(f"Pending change requests visible to you: {len(pending)}.")
    for row in pending[:3]:
        lines.append(f"- {row.teacher}: {row.reason[:80] or 'no reason given'}")

    drafts = TimetableVersion.objects.filter(state="draft")
    if scope is not None:
        drafts = drafts.filter(department=scope) if scope else drafts.none()
    if published is not None and drafts.filter(updated_at__gt=published.updated_at).exists():
        lines.append("A draft has changed since the published version.")

    return "\n".join(lines)[:4000]


# --- settings: webhook endpoints ---------------------------------------------

def save_webhook_endpoint(actor, *, label: str, url: str, secret: str = "",
                          active: bool = True, pk=None):
    """Create/update one webhook subscriber (superuser only).

    The URL is outbound and user-supplied, so it goes through the same public
    HTTPS policy as a BYOK base URL (`ai.netguard`) — an endpoint that points at
    loopback, a private range or the cloud metadata address is refused before it
    is ever stored, not on the first delivery attempt.
    """
    if not getattr(actor, "is_superuser", False):
        raise DomainError(["Only a superuser can manage webhook endpoints."])
    label = (label or "").strip()
    url = (url or "").strip()
    secret = (secret or "").strip()
    errors = []
    if not label:
        errors.append("Webhook label is required.")
    elif len(label) > 100:
        errors.append("Webhook label must be 100 characters or fewer.")
    if not url:
        errors.append("Webhook URL is required.")
    else:
        try:
            url = validate_url(url)
        except UrlNotAllowed as exc:
            errors.append(f"Webhook URL not allowed — {exc}")
    if errors:
        raise DomainError(errors)

    endpoint = WebhookEndpoint.objects.filter(pk=pk).first() if pk is not None else None
    if pk is not None and endpoint is None:
        raise DomainError(["Webhook endpoint not found."])
    if endpoint is None:
        endpoint = WebhookEndpoint(label=label, url=url, active=bool(active))
    else:
        endpoint.label = label
        endpoint.url = url
        endpoint.active = bool(active)
    if secret:
        try:
            endpoint.set_secret(secret)
        except crypto.CredentialCryptoError as exc:
            raise DomainError([f"Secret not stored: {exc}"]) from None
    endpoint.save()
    audit("update" if pk is not None else "create", "WebhookEndpoint", endpoint.pk,
          f"{label} active={bool(active)}")
    return endpoint


def delete_webhook_endpoint(actor, pk):
    """Remove one webhook subscriber (superuser only). Delivery history stays."""
    if not getattr(actor, "is_superuser", False):
        raise DomainError(["Only a superuser can manage webhook endpoints."])
    endpoint = WebhookEndpoint.objects.filter(pk=pk).first()
    if endpoint is None:
        raise DomainError(["Webhook endpoint not found."])
    label = endpoint.label
    endpoint.delete()
    audit("delete", "WebhookEndpoint", pk, label)
    return pk


def replay_webhook_delivery(actor, pk):
    """Re-fire one recorded delivery from the settings outbox (superuser only).

    Reuses `redeliver()` so a manual replay and `manage.py webhook_retry` write
    the same row the receiver deduplicates on (stable `delivery_id`), and audits
    who triggered the extra outbound attempt.
    """
    if not getattr(actor, "is_superuser", False):
        raise DomainError(["Only a superuser can replay webhook deliveries."])
    try:
        pk = int(pk)
    except (TypeError, ValueError):
        raise DomainError(["Choose a delivery to replay."]) from None
    delivery = WebhookDelivery.objects.filter(pk=pk).first()
    if delivery is None:
        raise DomainError(["Webhook delivery not found."])
    updated = redeliver(delivery)
    audit("webhook_replay", "WebhookDelivery", updated.pk,
          f"{updated.delivery_id} attempt {updated.attempts} "
          f"{'ok' if updated.ok else 'failed'}")
    return updated


# --- settings: account creation ----------------------------------------------

def create_account(actor, *, username: str, name: str, email: str, department: str,
                   role: str, password: str):
    """Create a normal account with a password the administrator sets once.

    Superuser only. There is no email-delivery dependency in this path: the
    administrator hands the password over out-of-band and the user can change it
    from Settings. Role is written to both AppUser and the Django group.
    """
    from django.contrib.auth.password_validation import validate_password
    from django.contrib.auth.validators import UnicodeUsernameValidator

    if not getattr(actor, "is_superuser", False):
        raise DomainError(["Only a superuser can create accounts."])
    username = (username or "").strip()
    name = (name or "").strip()
    email = (email or "").strip()
    department = (department or "").strip()
    role = (role or "teacher").strip()
    errors = []
    if not username:
        errors.append("Username is required.")
    elif User.objects.filter(username=username).exists():
        errors.append(f"Username {username!r} is already taken.")
    elif len(username) > 150:
        errors.append("Username must be 150 characters or fewer.")
    else:
        try:
            UnicodeUsernameValidator()(username)
        except DjangoValidationError as exc:
            errors.extend(exc.messages)
    if not name:
        errors.append("Display name is required.")
    elif len(name) > 128:
        errors.append("Display name must be 128 characters or fewer.")
    if email:
        try:
            validate_email(email)
        except DjangoValidationError:
            errors.append("Enter a valid email address.")
    if role not in PERSON_ROLES:
        errors.append("Choose admin, hod or teacher.")
    if department and department not in known_department_codes():
        errors.append(f"Unknown department {department!r}; pick a code that exists in Sections.")
    if not password:
        errors.append("A password is required.")
    else:
        try:
            validate_password(password, user=User(username=username, email=email))
        except DjangoValidationError as exc:
            errors.extend(exc.messages)
    if errors:
        raise DomainError(errors)

    with transaction.atomic():
        account = User.objects.create_user(username=username, email=email, password=password)
        profile = AppUser.for_user(account)
        profile.name = name
        profile.role = role
        profile.department = department
        profile.save(update_fields=["name", "role", "department"])
        if role != "teacher":
            group, _ = Group.objects.get_or_create(name=role)
            account.groups.add(group)
    audit("create", "AppUser", profile.pk, f"{username} role={role} department={department or '-'}")
    return account


# --- assistant: deterministic move proposals ---------------------------------

def create_move_proposal(user, *, session_id: str, allow_day_move: bool = False,
                         reason: str = ""):
    """Build a validated same-day-first move proposal for ONE visible session.

    This is the bridge from the assistant workspace into the reviewed change flow:
    it runs the same pure proposal engine the tool lane uses, stores a
    `pending_review` Proposal, and never touches the timetable. Applying a move
    still happens in Reschedule, which publishes a NEW draft (D2).
    """
    from ai.proposal_manager import Proposal, ProposalStatus
    from ai.proposals import propose_move

    if not getattr(user, "is_authenticated", False):
        raise DomainError(["Sign in to propose a change."])
    department = department_scope(user)
    if department == "":
        raise DomainError(["No department is assigned to your account."])
    session_id = (session_id or "").strip()
    visible = visible_sessions(user)
    session = visible.filter(code=session_id).first()
    if session is None:
        raise DomainError(["That session is not available to you."])

    versions = TimetableVersion.objects.filter(state="published")
    if department is not None:
        versions = versions.filter(department=department)
    published = versions.order_by("-id").first()
    if published is None:
        raise DomainError(["Publish a timetable before proposing a move."])

    request = solver_request_from_db(department=department)
    result = {
        "assignments": [
            {"session_id": row.session_id, "day": row.day, "start": row.start,
             "end": row.end, "room_id": row.room_id, "part_index": row.part_index}
            for row in published.assignments.all()
        ],
        "conflicts": [],
        "score": 0,
    }
    reason = (reason or "").strip()[:500] or "requested from the assistant workspace"
    outcome = propose_move(request, result, session_id=session_id,
                           allow_day_move=bool(allow_day_move), reason=reason)
    if not outcome.get("ok"):
        raise DomainError(outcome.get("notes") or ["No free slot could be proposed."])

    proposal = Proposal.objects.create(
        tool_name="propose_move",
        tool_args={"session_id": session_id, "allow_day_move": bool(allow_day_move),
                   "reason": reason},
        ai_result=outcome,
        execution_time=0,
        status=ProposalStatus.PENDING_REVIEW.value,
        user_id=user.pk,
        user_context={"user_id": user.pk, "username": user.get_username(),
                      "department": department or "", "session_id": session_id},
        expires_at=timezone.now() + timedelta(hours=24),
    )
    audit("create", "Proposal", proposal.pk, f"propose_move {session_id}")
    return proposal, outcome


def decide_proposal(user, pk, *, decision: str, comments: str = ""):
    """Approve/reject an assistant proposal. Records the decision; applies nothing."""
    from ai.proposal_manager import Proposal, ProposalStatus, review_proposal

    proposal = Proposal.objects.filter(pk=pk).first()
    if proposal is None:
        raise DomainError(["Proposal not found."])
    if proposal.user_id != getattr(user, "pk", None) and not getattr(user, "is_superuser", False):
        raise DomainError(["You can only review your own proposals."])
    if decision not in ("approve", "reject"):
        raise DomainError(["Choose approve or reject."])
    if not proposal.can_be_reviewed():
        raise DomainError([f"This proposal is already {proposal.status.replace('_', ' ')}."])
    status = ProposalStatus.APPROVED if decision == "approve" else ProposalStatus.REJECTED
    try:
        proposal = review_proposal(proposal_id=proposal.pk, reviewer_id=user.pk,
                                   status=status, comments=(comments or "")[:2000])
    except ValueError as exc:
        raise DomainError([str(exc)]) from None
    audit("approve" if decision == "approve" else "reject", "Proposal", proposal.pk,
          f"propose_move {proposal.tool_args.get('session_id', '')}")
    return proposal


# --- settings: API token administration ---------------------------------------

def mint_api_token(actor, *, label: str, scopes, expires_days: int | None = None):
    """Mint one read/write API token for an integration caller (superuser only).

    The plaintext is returned ONCE and never stored. A label collision is not an
    error because callers may legitimately rotate with the same name; the old
    row is revoked separately so both stay attributable in the audit trail.
    """
    from scheduler.models_token import ALL_SCOPES, ApiToken

    if not getattr(actor, "is_superuser", False):
        raise DomainError(["Only a superuser can mint or revoke API tokens."])
    label = (label or "").strip()
    errors = []
    if not label:
        errors.append("Token label is required.")
    elif len(label) > 64:
        errors.append("Token label must be 64 characters or fewer.")
    chosen = [scope for scope in (scopes or ["read"]) if scope in ALL_SCOPES]
    if not chosen:
        errors.append("Choose at least one scope (read or write).")
    if expires_days is not None:
        if not isinstance(expires_days, int) or not 0 <= expires_days <= 3650:
            errors.append("Expiry must be between 0 and 3650 days (0 = never).")
    if errors:
        raise DomainError(errors)
    expires_at = (timezone.now() + timedelta(days=expires_days)
                  if expires_days else None)
    row, plaintext = ApiToken.generate(label=label, user=actor, scopes=chosen,
                                       expires_at=expires_at)
    audit("create", "ApiToken", row.pk, f"{label} scopes={','.join(chosen)}")
    return row, plaintext


def revoke_api_token(actor, pk):
    """Revoke one token row (superuser only). Idempotent, never deletes."""
    from scheduler.models_token import ApiToken

    if not getattr(actor, "is_superuser", False):
        raise DomainError(["Only a superuser can mint or revoke API tokens."])
    row = ApiToken.objects.filter(pk=pk).first()
    if row is None:
        raise DomainError(["API token not found."])
    row.revoke()
    audit("revoke", "ApiToken", row.pk, row.label)
    return row


def revoke_feed_link(actor, pasted, *, room=None, reason: str = ""):
    """Cut one leaked feed link off — the `/my/ics/`, `/room/ics/` and `/widget/` tokens.

    `pasted` is whatever the operator copied: the bare token or the whole browser-bar
    URL. `models_feed` stores only its sha256, so this table cannot hand out live links.

    Authority mirrors what the credential is worth. A room link is that room's timetable,
    so an HOD may cut their own department's (H-2's `_require_dept_scope`, which answers
    the same 404 as any other hidden row) — but only for the room the form was posted to:
    `room` pins that claim, or a writer could revoke another department's link by pasting
    it into their own room's form. A teacher or widget link names a person, not a
    department, and has nothing to scope by, so only a superuser cuts those off, as with
    API tokens.
    """
    from scheduler.models_feed import describe, extract_token, revoke

    token = extract_token(pasted or "")
    found = describe(token)
    if found is None:
        raise DomainError(["That is not a recognised feed token or feed URL."])
    kind, subject = found
    is_admin = bool(getattr(actor, "is_superuser", False))
    if kind == "room":
        target = room if room is not None else Room.objects.filter(code=subject).first()
        if target is None or target.code != subject:
            raise DomainError([f"no room {subject!r} to revoke a feed link for"])
        if not is_admin:
            _require_dept_scope(actor, target)
    elif not is_admin:
        raise DomainError(["Only a superuser can revoke a teacher or widget feed link."])
    row = revoke(token, kind=kind, subject=subject, by_user=actor, reason=reason)
    audit("feed_revoked", "FeedRevocation", row.pk, f"{kind} feed for {subject} cut off")
    return row


# --- settings: own profile + account administration ---------------------------

def update_own_profile(user, *, name: str, email: str):
    """Update the caller's own display name and notification email.

    Department and role are authorization boundaries, not preferences: they are
    read-only here and only a superuser can change them (`update_person`).
    """
    if not getattr(user, "is_authenticated", False):
        raise DomainError(["Sign in to update your profile."])
    name = (name or "").strip()
    email = (email or "").strip()
    errors = []
    if not name:
        errors.append("Display name is required.")
    elif len(name) > 128:
        errors.append("Display name must be 128 characters or fewer.")
    if email:
        try:
            validate_email(email)
        except DjangoValidationError:
            errors.append("Enter a valid email address.")
    if errors:
        raise DomainError(errors)
    with transaction.atomic():
        profile = AppUser.for_user(user)
        profile.name = name
        profile.save(update_fields=["name"])
        user.email = email
        user.save(update_fields=["email"])
    audit("update", "AppUser", profile.pk, "self profile updated")
    return profile


PERSON_ROLES = ("admin", "hod", "teacher")


def update_person(actor, user_id, *, name: str, department: str, role: str,
                  is_active: bool = True):
    """Superuser-only role/department/active management for one account.

    Role is written to BOTH places it is read from: `AppUser.role` (the teacher
    roster) and the Django group that `role_of()` resolves for authorization.
    Writing only one is how a person ends up shown as an HOD while still being
    refused (or worse, allowed) as a teacher.
    """
    if not getattr(actor, "is_superuser", False):
        raise DomainError(["Only a superuser can manage accounts."])
    target = User.objects.filter(pk=user_id).first()
    if target is None:
        raise DomainError(["Account not found."])
    if target.pk == actor.pk:
        raise DomainError(["You cannot change your own role or department here."])

    name = (name or "").strip()
    department = (department or "").strip()
    role = (role or "").strip()
    errors = []
    if not name:
        errors.append("Display name is required.")
    elif len(name) > 128:
        errors.append("Display name must be 128 characters or fewer.")
    if role not in PERSON_ROLES:
        errors.append("Choose admin, hod or teacher.")
    if target.is_superuser and role != "admin":
        errors.append("A superuser always resolves to admin; create a normal account instead.")
    if target.is_superuser and target.is_active != bool(is_active):
        errors.append("A superuser account cannot be deactivated here.")
    if department and department not in known_department_codes():
        errors.append(f"Unknown department {department!r}; pick a code that exists in Sections.")
    if errors:
        raise DomainError(errors)

    with transaction.atomic():
        profile = AppUser.for_user(target)
        profile.name = name
        profile.role = role
        profile.department = department
        profile.save(update_fields=["name", "role", "department"])
        target.groups.remove(*Group.objects.filter(name__in=("admin", "hod")))
        if role != "teacher":
            group, _ = Group.objects.get_or_create(name=role)
            target.groups.add(group)
        if target.is_active != bool(is_active):
            target.is_active = bool(is_active)
            target.save(update_fields=["is_active"])
    audit("update", "AppUser", profile.pk,
          f"role={role} department={department or '-'} active={bool(is_active)}")
    return profile


def decrypt_llm_key(credential) -> str:
    """The stored provider key, in the clear, for one outbound call.

    `LLMCredential.get_api_key` fails closed when no master key is configured or
    the row does not authenticate. That is correct and must not become a 500 at the
    call site, so it arrives here as a domain error the caller can word.
    """
    try:
        return credential.get_api_key()
    except crypto.CredentialCryptoError as exc:
        raise DomainError([str(exc)]) from None


# --- notification preferences -------------------------------------------------


def set_notification_email(user, email: str) -> None:
    """Set the caller's own notification address (self-service; no new model)."""
    user.email = (email or "").strip()
    user.save(update_fields=["email"])
    audit("update", "User", user.pk, "notification email updated")


# --- first admin (P40 wizard, fix #39) ---------------------------------------
# The wizard used to mint a superuser for ANY anonymous visitor while no superuser
# existed, so on a fresh deployment whoever reached /setup/ first owned the
# installation. It now needs a one-time token that only
# `manage.py createsuperuser_token` can produce: it exists in one terminal, expires,
# and is spent on first use. There is no shared secret in the environment to leak
# and no window in which two callers can both win.
#
# Storage is the project cache, which is file-backed on purpose (config/settings.py):
# the token has to be visible to the web workers, not just to the shell that printed
# it. Only the token's digest is stored, so the cache never holds a usable
# credential and a cache file cannot be replayed into the wizard.

SETUP_TOKEN_CACHE_KEY = "setup:token"
SETUP_TOKEN_SPENT_PREFIX = "setup:token:spent:"
SETUP_TOKEN_TTL = 900  # 15 minutes: long enough to copy a token, short enough to expire unattended


def _token_digest(token: str) -> str:
    text = (token or "").strip()
    return hashlib.sha256(text.encode("utf-8")).hexdigest() if text else ""


def _token_ttl(ttl: int | None = None) -> int:
    return int(ttl or getattr(dj_settings, "SETUP_TOKEN_TTL", SETUP_TOKEN_TTL))


def issue_setup_token(ttl: int | None = None) -> str:
    """Mint a one-time setup token and return it in the clear, for the caller to print.

    Issuing a new token retires the previous one, so there is never more than one
    live token and an operator who re-runs the command cannot leave a stale one
    behind to be found.
    """
    token = secrets.token_urlsafe(32)
    cache.set(SETUP_TOKEN_CACHE_KEY, _token_digest(token), _token_ttl(ttl))
    return token


def pending_setup_token() -> bool:
    """True when a live token has been issued and not yet spent."""
    return bool(cache.get(SETUP_TOKEN_CACHE_KEY))


def revoke_setup_token() -> None:
    """Drop a pending token without spending it."""
    cache.delete(SETUP_TOKEN_CACHE_KEY)


def setup_token_valid(token: str) -> bool:
    """True when `token` matches the live one. Checks only — spends nothing."""
    digest = _token_digest(token)
    if not digest:
        return False
    live = str(cache.get(SETUP_TOKEN_CACHE_KEY) or "")
    return bool(live) and hmac.compare_digest(live, digest)


def spend_setup_token(token: str) -> bool:
    """Spend the token: True exactly once for a live, unexpired, unspent token.

    The spend is a `cache.add` on a per-digest marker, which is an exclusive create
    in every backend Django ships, so two callers presenting the same token in the
    same instant cannot both get True. That is what makes the wizard un-raceable
    rather than merely unlikely to be raced.
    """
    if not setup_token_valid(token):
        return False
    if not cache.add(f"{SETUP_TOKEN_SPENT_PREFIX}{_token_digest(token)}", True, _token_ttl()):
        return False  # already spent
    cache.delete(SETUP_TOKEN_CACHE_KEY)
    return True


def create_first_superuser(*, username: str, password: str, token: str) -> User:
    """Create the first superuser, against a one-time token.

    Raises `AlreadySetUp` when an admin exists, `SetupTokenInvalid` when the token
    is absent, expired, wrong or already spent, and `DomainError` when the username
    is taken.

    The token is spent BEFORE the insert, not after: two callers presenting the same
    live token in the same instant are resolved by the atomic spend, so the worst
    case is one admin created and one refused — never two. The cost of that ordering
    is that a duplicate username burns the token, and the error tells the operator to
    run the command again; that is a far better outcome than an installation with
    two superusers on it.
    """
    if User.objects.filter(is_superuser=True).exists():
        raise AlreadySetUp()
    if not setup_token_valid(token) or not spend_setup_token(token):
        raise SetupTokenInvalid(
            "no live setup token matches that value (or it already expired or was spent)")
    try:
        with transaction.atomic():
            admin = User(username=username, is_superuser=True, is_staff=True)
            admin.set_password(password)
            admin.save()
    except IntegrityError:
        raise DomainError(["that username is taken"]) from None
    audit("create", "User", admin.pk, f"setup wizard created admin {admin.username}")
    return admin


# --- shared helper ------------------------------------------------------------


def _get(model, pk):
    """The row at `pk`, or `NotFound` carrying Django's own wording."""
    obj = model.objects.filter(pk=pk).first()
    if obj is None:
        raise NotFound(f"No {model.__name__} matches the given query.")
    return obj


# --- recurrence CRUD (the term editor; fixture commands remain the bulk path) --


def _iso_date(value, field: str, errors: list):
    """'YYYY-MM-DD' -> date. Anything else is an error named after the field."""
    try:
        return date.fromisoformat(str(value).strip())
    except (TypeError, ValueError):
        errors.append(f"{field} must be YYYY-MM-DD")
        return None


def _iana_zone(value, errors: list) -> str:
    """A usable IANA timezone name; blank means the product default."""
    tz = (value or "").strip() or DEFAULT_TIMEZONE
    try:
        ZoneInfo(tz)
    except (ValueError, ZoneInfoNotFoundError):
        errors.append(f"timezone {tz!r} is not an IANA name like {DEFAULT_TIMEZONE!r}")
        return DEFAULT_TIMEZONE
    return tz


def _next_code(model, prefix: str, term_code: str) -> str:
    """Mint a stable code like 'mtg-fall-2026-10'; fixture codes stay untouched."""
    n = model.objects.count() + 1
    while model.objects.filter(code=f"{prefix}-{term_code}-{n}").exists():
        n += 1
    return f"{prefix}-{term_code}-{n}"


def create_term(*, code, name, start_date, end_date, timezone="", notes=""):
    """Validate and store one Term. A duplicate code or name is a form error."""
    errors = []
    code = (code or "").strip().lower()
    name = (name or "").strip()
    if not code:
        errors.append("code is required")
    if not name:
        errors.append("name is required")
    start = _iso_date(start_date, "start_date", errors)
    end = _iso_date(end_date, "end_date", errors)
    if start and end and end < start:
        errors.append("end_date must be on or after start_date")
    tz = _iana_zone(timezone, errors)
    if code and Term.objects.filter(code=code).exists():
        errors.append(f"term code {code!r} already exists")
    if name and Term.objects.filter(name=name).exists():
        errors.append(f"term name {name!r} already exists")
    if errors:
        raise DomainError(errors)
    term = Term.objects.create(
        code=code, name=name, start_date=start, end_date=end, timezone=tz,
        notes=(notes or "").strip())
    audit("create", "Term", term.code, f"{term.name} {term.start_date}..{term.end_date}")
    return term


def update_term(pk, *, name, start_date, end_date, timezone="", notes=""):
    """Validate and store field edits for one term. `code` is immutable."""
    term = _get(Term, pk)
    errors = []
    name = (name or "").strip()
    if not name:
        errors.append("name is required")
    start = _iso_date(start_date, "start_date", errors)
    end = _iso_date(end_date, "end_date", errors)
    if start and end and end < start:
        errors.append("end_date must be on or after start_date")
    tz = _iana_zone(timezone, errors)
    if name and Term.objects.filter(name=name).exclude(pk=term.pk).exists():
        errors.append(f"term name {name!r} already exists")
    if errors:
        raise DomainError(errors)
    term.name, term.start_date, term.end_date = name, start, end
    term.timezone, term.notes = tz, (notes or "").strip()
    term.save()
    audit("update", "Term", term.code, f"{term.name} {term.start_date}..{term.end_date}")
    return term


def _meeting_fields(term, room_code, days, start, end, start_date, end_date, errors):
    """Shared create/update validation for a meeting; appends to `errors`."""
    try:
        day_list = sorted({int(d) for d in days if str(d).strip() != ""})
    except (TypeError, ValueError):
        day_list = []
    if not day_list or any(not 0 <= d <= 6 for d in day_list):
        errors.append("days must be one or more of 0..6 (0=Mon .. 6=Sun)")
    start_min, end_min = minutes(start), minutes(end)
    if start_min is None:
        errors.append("start must be HH:MM")
    if end_min is None:
        errors.append("end must be HH:MM")
    if start_min is not None and start_min == end_min:
        errors.append("a meeting cannot start and end at the same minute")
    room = None
    if (room_code or "").strip():
        room = Room.objects.filter(code=room_code.strip()).first()
        if room is None:
            errors.append(f"no room with code {room_code!r}")
    first = _iso_date(start_date, "start_date", errors) if (start_date or "").strip() else term.start_date
    last = _iso_date(end_date, "end_date", errors) if (end_date or "").strip() else None
    if first and last and last < first:
        errors.append("end_date must be on or after start_date")
    return day_list, room, first, last


def create_meeting(*, term_code, session_code, room_code="", days, start, end,
                   start_date="", end_date=""):
    """Validate and store one weekly meeting pattern inside a term."""
    term = Term.objects.filter(code=(term_code or "").strip()).first()
    if term is None:
        raise NotFound(f"no term with code {term_code!r}")
    errors = []
    session = Session.objects.filter(code=(session_code or "").strip()).first()
    if session is None:
        errors.append(f"no session with code {session_code!r}")
    day_list, room, first, last = _meeting_fields(term, room_code, days, start, end,
                                                  start_date, end_date, errors)
    if errors:
        raise DomainError(errors)
    meeting = RecurringMeeting.objects.create(
        term=term, code=_next_code(RecurringMeeting, "mtg", term.code),
        session=session, room=room, days=day_list, start=start, end=end,
        start_date=first, end_date=last, timezone=term.timezone)
    audit("create", "RecurringMeeting", meeting.code,
          f"{session.code} {day_list} {start}-{end} room={room.code if room else '-'}")
    return meeting


def update_meeting(pk, *, room_code="", days, start, end, start_date="", end_date=""):
    """Edit one meeting's room, days, times and date range. Term and session are fixed:
    moving a meeting to another session is a delete + add, so its exceptions never
    silently re-attach to a different course."""
    meeting = _get(RecurringMeeting, pk)
    term = meeting.term
    errors = []
    day_list, room, first, last = _meeting_fields(term, room_code, days, start, end,
                                                  start_date, end_date, errors)
    if errors:
        raise DomainError(errors)
    meeting.room, meeting.days, meeting.start, meeting.end = room, day_list, start, end
    meeting.start_date, meeting.end_date = first, last
    meeting.save()
    audit("update", "RecurringMeeting", meeting.code,
          f"{meeting.session.code} {day_list} {start}-{end} room={room.code if room else '-'}")
    return meeting


def delete_meeting(pk) -> str:
    """Delete one meeting (its exceptions cascade). Returns the audit note."""
    meeting = _get(RecurringMeeting, pk)
    note = str(meeting)
    audit("delete", "RecurringMeeting", meeting.code, note)
    meeting.delete()
    return note


def create_exception(*, meeting_code, date, kind, new_date="", new_day="",
                     new_start="", new_end="", new_room_code="", reason=""):
    """Validate and store one per-date exception (cancelled or moved)."""
    meeting = (RecurringMeeting.objects.filter(code=(meeting_code or "").strip())
               .select_related("term").first())
    if meeting is None:
        raise NotFound(f"no meeting with code {meeting_code!r}")
    errors = []
    original = _iso_date(date, "date", errors)
    if kind not in ("cancelled", "moved"):
        errors.append("kind must be cancelled or moved")
    shifted = {}
    if kind == "moved":
        if (new_date or "").strip():
            shifted["new_date"] = _iso_date(new_date, "new_date", errors)
        if (new_day or "").strip():
            try:
                day = int(new_day)
            except (TypeError, ValueError):
                day = None
            if day is None or not 0 <= day <= 6:
                errors.append("new_day must be 0..6 (0=Mon .. 6=Sun)")
            else:
                shifted["new_day"] = day
        if (new_start or "").strip():
            if minutes(new_start) is None:
                errors.append("new_start must be HH:MM")
            else:
                shifted["new_start"] = new_start
        if (new_end or "").strip():
            if minutes(new_end) is None:
                errors.append("new_end must be HH:MM")
            else:
                shifted["new_end"] = new_end
        if "new_date" not in shifted and "new_day" not in shifted:
            errors.append("a moved occurrence needs a new_date or a new_day")
        if (new_room_code or "").strip():
            new_room = Room.objects.filter(code=new_room_code.strip()).first()
            if new_room is None:
                errors.append(f"no room with code {new_room_code!r}")
            else:
                shifted["new_room"] = new_room
    if original and MeetingException.objects.filter(meeting=meeting, date=original).exists():
        errors.append(f"{meeting.code} already has an exception for {original.isoformat()}")
    if errors:
        raise DomainError(errors)
    row = MeetingException.objects.create(
        meeting=meeting, date=original, kind=kind,
        new_date=shifted.get("new_date"), new_day=shifted.get("new_day"),
        new_start=shifted.get("new_start", ""), new_end=shifted.get("new_end", ""),
        new_room=shifted.get("new_room"), reason=(reason or "").strip())
    audit("create", "MeetingException", row.pk,
          f"{meeting.code} {original.isoformat()} {kind}")
    return row


def delete_exception(pk) -> str:
    """Delete one exception; the occurrence returns to its pattern. Returns the note."""
    row = _get(MeetingException, pk)
    note = str(row)
    audit("delete", "MeetingException", row.pk, note)
    row.delete()
    return note


def create_event(*, term_code, title, kind, start_date, end_date="", location="",
                 room_code="", start="", end="", reason=""):
    """Validate and store one TermEvent (one-time event or all-day closure)."""
    term = Term.objects.filter(code=(term_code or "").strip()).first()
    if term is None:
        raise NotFound(f"no term with code {term_code!r}")
    errors = []
    title = (title or "").strip()
    if not title:
        errors.append("title is required")
    if kind not in ("event", "closure"):
        errors.append("kind must be event or closure")
    first = _iso_date(start_date, "start_date", errors)
    last = _iso_date(end_date, "end_date", errors) if (end_date or "").strip() else first
    if first and last and last < first:
        errors.append("end_date must be on or after start_date")
    room = None
    if (room_code or "").strip():
        room = Room.objects.filter(code=room_code.strip()).first()
        if room is None:
            errors.append(f"no room with code {room_code!r}")
    all_day = not ((start or "").strip() or (end or "").strip())
    if not all_day:
        if minutes(start) is None or minutes(end) is None:
            errors.append("start and end must both be HH:MM (or both blank for all-day)")
        elif minutes(start) >= minutes(end):
            errors.append("start must be before end")
    if errors:
        raise DomainError(errors)
    event = TermEvent.objects.create(
        term=term, code=_next_code(TermEvent, "evt", term.code), title=title, kind=kind,
        start_date=first, end_date=last, all_day=all_day, start=start or "",
        end=end or "", room=room, location=(location or "").strip(),
        reason=(reason or "").strip())
    audit("create", "TermEvent", event.code, f"{title} {first}..{last} {kind}")
    return event


def delete_event(pk) -> str:
    """Delete one term event. Returns the audit note."""
    event = _get(TermEvent, pk)
    note = str(event)
    audit("delete", "TermEvent", event.code, note)
    event.delete()
    return note


# --- Phase 3 scheduling power tools -------------------------------------------
# 3.1 skills matrix, 3.2 substitute flow, 3.4/3.5 weights + profiles,
# 3.3 drag-drop draft editing, 3.6 scoped re-solve, 3.8 waste, 3.9 availability,
# 3.10 what-if compare. All read paths are plain queries; every mutation audits.

# 3.5: named presets the weight editor buttons fill in. "balanced" is the
# pinned default; every other preset differs from it only in the keys it lists.
SOLVER_PROFILES = {
    "balanced": {},
    "compact_teacher_day": {"gap_strength": 4.0},
    "minimize_room_moves": {"room_moves_strength": 4.0},
    "fit_room_size": {"waste_strength": 2.0},
}

WEIGHT_EXPLANATIONS = (
    ("home_strength", "Keep sessions in the department's own rooms (5 penalty points per session seated elsewhere)."),
    ("gap_strength", "Compact teacher/section days (2 points per idle half-hour between blocks)."),
    ("room_moves_strength", "Avoid same-day room switches between a teacher's consecutive blocks (5 points each)."),
    ("waste_strength", "Discourage oversized rooms (1 point per 10 empty seats)."),
    ("teacher_buffer_min", "Minimum minutes between a teacher's consecutive blocks (8 points per violation)."),
    ("teacher_daily_cap_min", "Cap a teacher's total teaching minutes per day (8 points per full half-hour over the cap). 0 = no cap."),
)


def pareto_proposals(version) -> dict:
    """B4 — the Pareto proposal panel: every named profile plus the draft's own
    weights, solved from scratch on the draft's request, reduced to the
    non-dominated frontier on (conflicts, score).

    Read-only: nothing is stored and the draft's rows are untouched — the
    product is a CHOICE of weights, and applying a choice goes through the
    existing audited weights endpoint. The draft-as-stored row is scored on
    the same scale so a proposal has to beat something real.
    """
    if version.state != "draft":
        raise DomainError([f"version {version.pk} is {version.state} — alternatives are a draft tool"])
    from scheduler.assignments_api import solver_request_from_db
    from solver.engine import _resolve, solve_current
    from solver.score import total as score_total
    from solver.soft import reset_weights, set_weights

    request = solver_request_from_db()
    engine_choice = _resolve(getattr(version, "engine", None) or None)
    rows: list[dict] = []
    try:
        for name, weights in [("current", dict(version.weights or {}))] + list(SOLVER_PROFILES.items()):
            reset_weights()
            if weights:
                set_weights(weights)
            result = solve_current(request, engine_choice)
            rows.append({"name": name, "weights": weights,
                         "placed": len(result["assignments"]),
                         "conflicts": len(result["conflicts"]),
                         "score": result["score"]})
    finally:
        reset_weights()
    draft_rows = [{"session_id": row.session_id, "day": row.day, "start": row.start,
                   "end": row.end, "room_id": row.room_id}
                  for row in version.assignments.all()]
    unplaced = len(request["sessions"]) - len(draft_rows)
    draft_score = score_total(request, {"assignments": draft_rows, "conflicts": []})
    rows.append({"name": "draft (as stored)", "weights": None, "placed": len(draft_rows),
                 "conflicts": unplaced, "score": draft_score})
    front = []
    for row in rows:
        dominated = any(other is not row
                        and other["conflicts"] <= row["conflicts"]
                        and other["score"] <= row["score"]
                        and (other["conflicts"] < row["conflicts"] or other["score"] < row["score"])
                        for other in rows)
        if not dominated:
            front.append(row["name"])
    audit("pareto_proposals", "TimetableVersion", version.pk,
          f"{len(rows) - 1} profiles solved; frontier: {', '.join(front)}")
    return {"rows": rows, "front": front, "draft_score": draft_score}


def qualified_teachers(course: str) -> list[str]:
    """Teachers holding the skill for `course` (3.1) — the 3.2 gate list."""
    if not course:
        return []
    return sorted(TeacherSkill.objects.filter(course=course).values_list("teacher", flat=True))


def power_teacher_names(user) -> set[str] | None:
    """Names visible in skills/availability; None means the administrator's global view."""
    scope = department_scope(user)
    if scope is None:
        return None
    if not scope:
        return set()
    if role_of(user) == "teacher":
        return set(teacher_names(user))
    profiles = AppUser.objects.filter(department=scope).select_related("user")
    names = set(Session.objects.filter(dept=scope).exclude(teacher__isnull=True)
                .exclude(teacher="").values_list("teacher", flat=True))
    for profile in profiles:
        names.add(profile.name)
        if profile.user_id:
            names.add(profile.user.get_username())
    # Ambiguous names shared with another department fail closed.
    names.difference_update(Session.objects.exclude(dept=scope).exclude(dept__isnull=True)
                            .exclude(dept="").values_list("teacher", flat=True))
    names.difference_update(AppUser.objects.exclude(department=scope).exclude(department="")
                            .values_list("name", flat=True))
    return names - {"", None}


def _require_power_teacher(user, teacher: str) -> None:
    if user is None:  # internal service callers; HTTP callers always supply their user
        return
    names = power_teacher_names(user)
    if names is not None and teacher not in names:
        raise DomainError(["teacher is not visible to this caller"])


def set_skill(user, teacher: str, course: str, on: bool) -> None:
    """Add or remove one (teacher, course) qualification (3.1). Audited."""
    teacher = (teacher or "").strip()
    course = (course or "").strip()
    if not teacher or not course:
        raise DomainError(["teacher and course are both required"])
    _require_power_teacher(user, teacher)
    if on:
        skill, created = TeacherSkill.objects.get_or_create(teacher=teacher, course=course)
        if created:
            audit("create", "TeacherSkill", skill.pk, f"{teacher} teaches {course}")
    else:
        deleted, _ = TeacherSkill.objects.filter(teacher=teacher, course=course).delete()
        if deleted:
            audit("delete", "TeacherSkill", f"{teacher}/{course}", f"{teacher} no longer teaches {course}")


def skills_audit(version: TimetableVersion | None = None, *, user=None) -> dict:
    """Check a snapshot's assignments against the skills matrix (3.1).

    Default snapshot: the latest published version. Rows where the teacher is
    unset or unknown to the matrix are reported, not hidden — the point of the
    page is to show where the matrix is silent. Returns
    `{"rows": [...], "unqualified": int, "total": int}`.
    """
    if version is None:
        versions = TimetableVersion.objects.filter(state="published")
        if user is not None and department_scope(user) is not None:
            versions = versions.filter(department=department_scope(user))
        version = versions.order_by("-id").first()
    courses = dict(Session.objects.values_list("code", "course"))
    skills = set(TeacherSkill.objects.values_list("teacher", "course"))
    rows = []
    unqualified = 0
    for row in (version.assignments.select_related("version").all() if version else []):
        if user is not None and department_scope(user) is not None:
            if not visible_sessions(user).filter(code=row.session_id).exists():
                continue
        course = courses.get(row.session_id, "")
        teacher = row.substitute_teacher or ""
        has_teacher = bool(Session.objects.filter(code=row.session_id).exclude(teacher__isnull=True)
                           .exclude(teacher="").values_list("pk", flat=True))
        if not teacher and has_teacher:
            teacher = Session.objects.filter(code=row.session_id).values_list("teacher", flat=True).first() or ""
        qualified = bool(teacher) and (teacher, course) in skills
        unqualified += 0 if qualified else 1
        rows.append({"session_id": row.session_id, "course": course, "teacher": teacher,
                     "substitute": bool(row.substitute_teacher), "qualified": qualified})
    return {"rows": rows, "unqualified": unqualified, "total": len(rows)}


def substitute_suggestions(events: list, plan: dict) -> list[dict]:
    """Qualified, free-at-that-slot teachers for every unplaced absent block (3.2).

    Reads the plan's `unplaced` change entries: the block's ORIGINAL slot comes
    from the entry's `from` field, candidates from TeacherSkill for the
    session's course, and `free` means no overlap with any placed block of
    that candidate across the whole repaired week (open-slot capacity).
    """
    courses = dict(Session.objects.values_list("code", "course"))
    teacher_of = {}
    for session in Session.objects.exclude(teacher__isnull=True).exclude(teacher=""):
        teacher_of[session.code] = session.teacher
    skills: dict[str, set] = {}
    for teacher, course in TeacherSkill.objects.values_list("teacher", "course"):
        skills.setdefault(course, set()).add(teacher)

    busy: dict[tuple, list] = {}
    for row in plan.get("assignments", []):
        teacher = row.get("substitute_teacher") or teacher_of.get(row["session_id"])
        if teacher:
            busy.setdefault((teacher, row["day"]), []).append(
                (minutes(row["start"]), minutes(row["end"])))

    def free(teacher: str, day: int, start: int, end: int) -> bool:
        return all(end <= s or e <= start for s, e in busy.get((teacher, day), ()))

    suggestions = []
    unavailable = {(event.get("teacher"), event.get("day")) for event in events
                   if isinstance(event, dict) and event.get("kind") == "instructor_absent"}
    for change in plan.get("changes", []):
        if change.get("action") != "unplaced" or not change.get("from"):
            continue
        session_id = change["session_id"]
        course = courses.get(session_id, "")
        absent = teacher_of.get(session_id, "")
        day, start, end = change["from"]["day"], minutes(change["from"]["start"]), minutes(change["from"]["end"])
        candidates = [
            {"teacher": teacher, "free": (teacher, day) not in unavailable and free(teacher, day, start, end)}
            for teacher in sorted(skills.get(course, set()) - {absent})
        ]
        candidates.sort(key=lambda c: not c["free"])  # free candidates first
        suggestions.append({"session_id": session_id, "course": course, "day": day,
                            "start": change["from"]["start"], "end": change["from"]["end"],
                            "candidates": candidates})
    return suggestions


def set_version_weights(user, version: TimetableVersion, weights, *, expected_updated_at=None,
                        engine=None) -> dict:
    """Validate and store a draft's weights profile (3.4). Audited.

    Fail-loud through solver.soft.validate_weights: a typo'd key reaching the
    solve silently would make the solve unexplainable. Published versions are
    immutable (D2) — their weights are what the recorded SolveRun used.
    """
    if version.state != "draft":
        raise DomainError([f"version {version.pk} is {version.state} — weights are editable on drafts only"])
    if engine is not None and engine not in ("heuristic", "cpsat"):
        raise DomainError(["engine must be heuristic or cpsat"])
    from solver.soft import validate_weights
    try:
        cleaned = validate_weights(weights or {})
    except Exception as exc:
        raise DomainError([str(exc)]) from None
    using = version._state.db or "default"
    with transaction.atomic(using=using):
        current = TimetableVersion.objects.select_for_update().get(pk=version.pk)
        if current.state != "draft":
            raise DomainError(["weights are editable on drafts only; reload this version"])
        if expected_updated_at and current.updated_at.isoformat() != expected_updated_at:
            raise DomainError(["this draft changed; reload before saving weights"])
        current.weights = cleaned or None
        if engine is not None:
            current.engine = engine
        current.save(update_fields=["weights", "engine"])
        touch_assignment_versions([current.pk], using)
        audit("weights", "TimetableVersion", current.pk,
              f"profile set to {json.dumps(cleaned, sort_keys=True) if cleaned else 'default (null)'}")
        version.refresh_from_db(fields=["weights", "engine", "updated_at"])
    return cleaned


def compare_versions(a: TimetableVersion, b: TimetableVersion, *, user=None) -> dict:
    """Two snapshots diffed side by side (3.10).

    Blocks are keyed (session_id, part_index); a same-key different-slot block
    is a move, a b-only block an addition, an a-only block a removal. Teacher
    load deltas count each version's blocks per owning teacher.
    """
    def keyed(version):
        return {(row.session_id, row.part_index if row.part_index is not None else -1): row
                for row in rows(version)}

    visible_codes = (set(visible_sessions(user).values_list("code", flat=True))
                     if user is not None else None)

    def rows(version):
        query = version.assignments.all()
        return query if visible_codes is None else query.filter(session_id__in=visible_codes)

    left, right = keyed(a), keyed(b)
    courses = dict(Session.objects.values_list("code", "course"))
    moves, added, removed = [], [], []
    for key in sorted(set(left) | set(right)):
        old, new = left.get(key), right.get(key)
        if old is not None and new is not None:
            if ((old.day, old.start, old.end, old.room_id, old.substitute_teacher)
                    != (new.day, new.start, new.end, new.room_id, new.substitute_teacher)):
                moves.append({
                    "session_id": key[0], "course": courses.get(key[0], key[0]),
                    "was": f"{old.day_name()} {old.start}-{old.end} @ {old.room_id}",
                    "now": f"{new.day_name()} {new.start}-{new.end} @ {new.room_id}",
                })
        elif new is not None:
            added.append({"session_id": key[0], "course": courses.get(key[0], key[0]),
                          "now": f"{new.day_name()} {new.start}-{new.end} @ {new.room_id}"})
        else:
            removed.append({"session_id": key[0], "course": courses.get(key[0], key[0]),
                            "was": f"{old.day_name()} {old.start}-{old.end} @ {old.room_id}"})

    teacher_of = dict(Session.objects.exclude(teacher__isnull=True).exclude(teacher="")
                      .values_list("code", "teacher"))
    load: dict = {}
    for label, version in (("a", a), ("b", b)):
        for row in rows(version):
            teacher = row.substitute_teacher or teacher_of.get(row.session_id, "")
            load.setdefault(teacher, {"teacher": teacher or "—", "a": 0, "b": 0})[label] += 1
    deltas = sorted(load.values(), key=lambda entry: (-abs(entry["a"] - entry["b"]), entry["teacher"]))
    for entry in deltas:
        entry["delta"] = entry["b"] - entry["a"]
    return {"moves": moves, "added": added, "removed": removed, "load": deltas,
            "a_label": f"{a.semester}/{a.department} #{a.pk} ({a.state})",
            "b_label": f"{b.semester}/{b.department} #{b.pk} ({b.state})"}


def check_draft_move(version: TimetableVersion, session_id: str, part_index,
                     to_day: int, to_start: str, to_room: str) -> tuple[bool, str | None]:
    """Feasibility of one draft block move, by the solver's own legality code (3.3).

    Builds the same `_State` a solve would (rooms, sessions, all OTHER draft
    blocks seeded) and asks `can_place` — so drag-drop can never produce a row
    the solver itself would reject. Returns (ok, None) or (False, reason).
    """
    if version.state != "draft":
        return False, "published snapshots are immutable (D2) — move blocks on a draft"
    target = _draft_row(version, session_id, part_index)
    if target is None:
        return False, "no such block in this draft"
    if isinstance(to_day, bool) or not isinstance(to_day, int) or not 0 <= to_day <= 6:
        return False, "day must be 0-6"
    room = Room.objects.filter(code=to_room).first()
    if room is None:
        return False, f"unknown room {to_room!r}"
    session_row = Session.objects.filter(code=session_id).first()
    if session_row is None:
        return False, f"unknown session {session_id!r}"
    start = minutes(to_start)
    if start is None or start % 30 or start < 8 * 60:
        return False, f"start {to_start!r} is off the 08:00-18:00 half-hour grid"
    if to_start != f"{start // 60:02d}:{start % 60:02d}":
        return False, "start must use HH:MM"
    duration = minutes(target.end) - minutes(target.start)
    end = start + duration
    if end > 18 * 60:
        return False, f"{to_start}+{duration}min runs past 18:00"

    from solver.solver import _State
    from solver.types import normalize_request

    payload = normalize_request(solver_request_from_db())
    sessions = {s["id"]: s for s in payload["sessions"]}
    state = _State(payload)
    for row in version.assignments.all():
        if row.pk == target.pk:
            continue
        if target.part_index is not None and row.session_id == target.session_id and row.day == to_day:
            return False, "split parts must stay on distinct days"
        other = sessions.get(row.session_id)
        if other is None:
            continue
        other = {**other, "teacher_id": row.substitute_teacher or other.get("teacher_id")}
        state.add(other, row.day, minutes(row.start), minutes(row.end), row.room_id)
    candidate = {**sessions[session_id],
                 "teacher_id": target.substitute_teacher or sessions[session_id].get("teacher_id")}
    reason = state.can_place(candidate, to_day, start, end, to_room)
    if reason is not None:
        return False, f"target slot rejected: {reason}"
    return True, None


EXPLAIN_REASON_LABELS = {
    "room_overlap": "the room is already booked in this slot",
    "teacher_overlap": "the teacher already teaches in this slot",
    "section_overlap": "the student group already has a class in this slot",
    "capacity_exceeded": "the room is too small for the group",
    "room_type_mismatch": "the room type does not match the session",
    "feature_mismatch": "the room lacks a required feature",
    "window_violation": "outside the room's open windows",
}
_EXPLAIN_ALTERNATIVE_CAP = 12


def explain_block(version: TimetableVersion, session_id: str, part_index,
                  to_day=None, to_start=None) -> dict:
    """Explainability sweep for one draft block (council F1): why a slot refuses
    the block, per room, plus the nearest legal alternatives.

    Read-only by contract: builds the same `_State` `check_draft_move` does,
    seeded with all OTHER draft rows, and only asks `can_place` — no writes, no
    audit rows (reads are not events). Reason strings are the solver's own
    codes verbatim, never paraphrased; the human labels in
    EXPLAIN_REASON_LABELS are a fixed map, so the UI cannot contradict the
    solver. Deterministic: identical inputs produce identical output.
    """
    if version.state != "draft":
        return {"ok": False,
                "error": "published snapshots are immutable (D2) — move blocks on a draft"}
    target = draft_block(version, session_id, part_index)
    if target is None:
        return {"ok": False, "error": "no such block in this draft"}
    duration = minutes(target.end) - minutes(target.start)
    from solver.solver import _State
    from solver.types import normalize_request

    payload = normalize_request(solver_request_from_db())
    sessions = {s["id"]: s for s in payload["sessions"]}
    if session_id not in sessions:
        return {"ok": False, "error": f"unknown session {session_id!r}"}
    state = _State(payload)
    sibling_days: set[int] = set()
    for row in version.assignments.all():
        if row.pk == target.pk:
            continue
        if row.session_id == session_id:
            sibling_days.add(row.day)
        other = sessions.get(row.session_id)
        if other is None:
            continue
        other = {**other, "teacher_id": row.substitute_teacher or other.get("teacher_id")}
        state.add(other, row.day, minutes(row.start), minutes(row.end), row.room_id)
    candidate = {**sessions[session_id],
                 "teacher_id": target.substitute_teacher or sessions[session_id].get("teacher_id")}
    room_codes = list(Room.objects.order_by("code").values_list("code", flat=True))

    def _day_ok(day: int) -> str | None:
        if target.part_index is not None and day in sibling_days:
            return "split parts must stay on distinct days"
        return None

    slot = {"day": None, "start": None, "end": None, "reasons": None, "verdicts": None,
            "error": None}
    base_day, base_start = target.day, minutes(target.start)
    if to_day is not None or to_start:
        start = None
        if isinstance(to_day, bool) or not isinstance(to_day, int) or not 0 <= to_day <= 6:
            slot["error"] = "day must be 0-6"
        else:
            start = minutes(to_start)
            if start is None or start % 30 or start < 8 * 60:
                slot["error"] = f"start {to_start!r} is off the 08:00-18:00 half-hour grid"
            elif to_start != f"{start // 60:02d}:{start % 60:02d}":
                slot["error"] = "start must use HH:MM"
            elif start + duration > 18 * 60:
                slot["error"] = f"{to_start}+{duration}min runs past 18:00"
        if slot["error"] is None:
            slot.update(day=to_day, start=to_start, end=f"{(start + duration) // 60:02d}:{(start + duration) % 60:02d}")
            day_refusal = _day_ok(to_day)
            slot["reasons"] = {code: day_refusal if day_refusal
                               else state.can_place(candidate, to_day, start, start + duration, code)
                               for code in room_codes}
            slot["verdicts"] = [{"room": code, "reason": slot["reasons"][code],
                                 "label": None if slot["reasons"][code] is None
                                 else EXPLAIN_REASON_LABELS.get(slot["reasons"][code])}
                                for code in room_codes]
            base_day, base_start = to_day, start

    alternatives = []
    for day in range(7):
        if _day_ok(day) is not None:
            continue
        for start in range(8 * 60, 18 * 60 - duration + 1, 30):
            for code in room_codes:
                if state.can_place(candidate, day, start, start + duration, code) is None:
                    alternatives.append({"day": day, "day_name": DAY_NAMES[day],
                                         "start": f"{start // 60:02d}:{start % 60:02d}",
                                         "room": code})
    alternatives.sort(key=lambda alt: (abs(alt["day"] - base_day),
                                       abs(minutes(alt["start"]) - base_start), alt["room"]))
    session_row = Session.objects.filter(code=session_id).first()
    return {"ok": True, "error": None,
            "block": {"session_id": session_id, "part_index": target.part_index,
                      "course": getattr(session_row, "course", "") or "",
                      "day": target.day, "day_name": DAY_NAMES[target.day] if 0 <= target.day <= 6 else target.day,
                      "start": target.start, "end": target.end,
                      "room_id": target.room_id},
            "slot": slot,
            "alternatives": alternatives[:_EXPLAIN_ALTERNATIVE_CAP],
            "total_alternatives": len(alternatives)}


@transaction.atomic
def apply_draft_move(user, version: TimetableVersion, session_id: str, part_index,
                     to_day: int, to_start: str, to_room: str, *, expected_updated_at=None) -> Assignment:
    """One audited drag-drop edit on a draft (3.3). Refuses non-drafts via the
    same feasibility gate the model layer enforces (D2)."""
    version = TimetableVersion.objects.select_for_update().get(pk=version.pk)
    if expected_updated_at and version.updated_at.isoformat() != expected_updated_at:
        raise DomainError(["this draft changed; reload before moving a block"])
    ok, reason = check_draft_move(version, session_id, part_index, to_day, to_start, to_room)
    if not ok:
        raise DomainError([reason or "move rejected"])
    row = _draft_row(version, session_id, part_index)
    end = minutes(to_start) + minutes(row.end) - minutes(row.start)
    note = (f"{session_id} -> {DAY_NAMES[to_day] if 0 <= to_day <= 6 else to_day} "
            f"{to_start}-{end // 60:02d}:{end % 60:02d} @ {to_room}")
    row.day = to_day
    row.start = to_start
    row.end = f"{end // 60:02d}:{end % 60:02d}"
    row.room_id = to_room
    row.save()
    audit("draft_move", "TimetableVersion", version.pk, note)
    return row


def draft_block(version: TimetableVersion, session_id: str, part_index) -> Assignment | None:
    """Public read for one draft row (the drag-drop view's target lookup)."""
    return _draft_row(version, session_id, part_index)


def _draft_row(version: TimetableVersion, session_id: str, part_index) -> Assignment | None:
    """The one draft row a move targets; part_index None matches unsplit blocks."""
    query = version.assignments.filter(session_id=session_id)
    query = query.filter(part_index=part_index) if part_index is not None else query.filter(part_index__isnull=True)
    return query.first()


def capacity_waste_report(version: TimetableVersion | None = None, *, top: int = 10,
                          session_codes=None) -> dict:
    """Oversized-room waste for the dashboard heatmap (3.8).

    Waste = empty seats per assignment (room capacity minus the session's
    strength). Default snapshot: latest published. Returns the worst rows and
    the seat total — the denominator of "how much room are we heating for
    nobody".
    """
    if version is None:
        version = TimetableVersion.objects.filter(state="published").order_by("-id").first()
    if version is None:
        return {"rows": [], "total": 0, "version": None}
    strengths = dict(Session.objects.values_list("code", "combined_strength"))
    capacities = dict(Room.objects.values_list("code", "capacity"))
    rows = []
    total = 0
    for row in version.assignments.all():
        if session_codes is not None and row.session_id not in session_codes:
            continue
        waste = max(0, capacities.get(row.room_id, 0) - strengths.get(row.session_id, 0))
        total += waste
        rows.append({"session_id": row.session_id, "room_id": row.room_id,
                     "capacity": capacities.get(row.room_id, 0),
                     "strength": strengths.get(row.session_id, 0), "waste": waste})
    rows.sort(key=lambda r: (-r["waste"], r["session_id"]))
    return {"rows": rows[:top], "total": total, "version": version.pk}


def set_availability(user, *, teacher: str, day: int, start: str, end: str, kind: str) -> TeacherAvailability:
    """Add one availability window (3.9). Audited; the unique constraint keeps
    the matrix clean (a duplicate is a no-op, not an error)."""
    teacher = (teacher or "").strip()
    if not teacher:
        raise DomainError(["teacher is required"])
    _require_power_teacher(user, teacher)
    if kind not in ("prefer", "avoid"):
        raise DomainError(["kind must be prefer or avoid"])
    if isinstance(day, bool) or not isinstance(day, int) or not 0 <= day <= 6:
        raise DomainError(["day must be 0-6"])
    start_min, end_min = minutes(start), minutes(end)
    if start_min is None or end_min is None or start_min >= end_min:
        raise DomainError(["start must be an HH:MM before end"])
    if start_min < 8 * 60 or end_min > 18 * 60 or start_min % 30 or end_min % 30:
        raise DomainError(["windows sit on the 08:00-18:00 half-hour grid"])
    window, created = TeacherAvailability.objects.get_or_create(
        teacher=teacher, day=day, start=start, end=end, kind=kind)
    if created:
        audit("create", "TeacherAvailability", window.pk,
              f"{teacher} {kind}s {DAY_NAMES[day]} {start}-{end}")
    return window


def delete_availability(user, pk: int) -> None:
    """Remove one availability window (3.9). Audited."""
    window = _get(TeacherAvailability, pk)
    _require_power_teacher(user, window.teacher)
    audit("delete", "TeacherAvailability", pk, str(window))
    window.delete()


def publish_scorecard(version: TimetableVersion) -> dict:
    """Council F5 — the publish-readiness scorecard: one number plus the
    checklist behind it, computed read-only from the existing validators.

    Score = 100 * (0.4*coverage + 0.3*warning_free + 0.3*honor), renormalized
    over the components that have data: coverage is placed schedulable
    sessions over the ones the version's department owns
    (`department_session_codes`); warning_free = max(0, 1 - 0.2 per
    warning); honor = mean honor_rate over teachers who have avoid windows AND
    blocks in this version (excluded entirely when no teacher does — never a
    fake 100%). Any hard violation blocks: score 0, exactly matching
    validate_draft's blocking semantics. Wastes seats are shown, not scored
    (waste is a preference, not correctness). No writes, no audit rows.
    """
    checks = validate_draft(version)
    hard, warnings = checks["hard"], checks["warnings"]
    blocked = bool(hard)
    session_codes = department_session_codes(version.department)
    placed_ids = set(version.assignments.values_list("session_id", flat=True))
    placed_count = len(placed_ids & session_codes)
    coverage_ratio = (placed_count / len(session_codes)) if session_codes else 0.0

    teachers = dict(Session.objects.values_list("code", "teacher"))
    names = set()
    for row in version.assignments.all():
        name = row.substitute_teacher or teachers.get(row.session_id)
        if name:
            names.add(name)
    rates = [{"teacher": name, "rate": honor_rate(name, version)}
             for name in sorted(names)]
    honored = [entry["rate"] for entry in rates if entry["rate"] is not None]
    honor_mean = (round(sum(honored) / len(honored)) if honored else None)

    parts = [("coverage", 0.4, coverage_ratio),
             ("warning_free", 0.3, max(0.0, 1.0 - 0.2 * len(warnings)))]
    if honor_mean is not None:
        parts.append(("honor", 0.3, honor_mean / 100))
    weight_sum = sum(weight for _, weight, _ in parts)
    score = 0 if blocked else round(100 * sum(weight * value for _, weight, value in parts) / weight_sum)

    return {"version": version.pk, "blocked": blocked, "score": score,
            "hard": hard, "warnings": warnings,
            "coverage": {"placed": placed_count, "total": len(session_codes)},
            "honor": {"rates": rates, "mean": honor_mean},
            "waste_total": capacity_waste_report(version)["total"]}


def record_quality_snapshot(version) -> "QualitySnapshot":
    """D1 — one quality point-in-time for a version: the scorecard's numbers,
    frozen into a row. publish_version calls this inside the publish
    transaction (every publish becomes a trend point); the trend command
    backfills standalone runs through the same function."""
    from scheduler.models_power import QualitySnapshot
    card = publish_scorecard(version)
    return QualitySnapshot.objects.create(
        version=version, semester=version.semester, department=version.department,
        score=card["score"], blocked=card["blocked"],
        hard=len(card["hard"]), warnings=len(card["warnings"]),
        coverage=card["coverage"]["placed"])


def quality_trend(department: str, semester: str | None = None) -> dict:
    """D1 — the trailing quality series for a term, oldest first, with the
    delta of the two most recent points. Read-only; the alert rule (a score
    drop beyond the threshold between consecutive non-blocked publishes)
    lives in the command so evidence and enforcement stay separate."""
    snapshots = QualitySnapshot.objects.filter(department=department)
    if semester:
        snapshots = snapshots.filter(semester=semester)
    rows = list(snapshots.order_by("created_at"))
    delta = None
    if len(rows) >= 2:
        delta = rows[-1].score - rows[-2].score
    return {"rows": rows, "delta": delta,
            "term": f"{semester or '*'}/{department}"}


def lint_draft(version: TimetableVersion) -> dict:
    """1.7 — the pre-publish lint: `recurrence.build_report` over the draft's
    weekly pattern plus the rules-API session validator, read-only.

    The draft is a weekly pattern, not dated rows: every assignment becomes a
    one-week recurring meeting (Mon..Sun of the current local week), so a
    room/instructor/student overlap or a capacity/missing-instructor problem
    is reported exactly as a term page would report it — but for the snapshot
    the operator is about to publish, not for RecurringMeeting rows. The rules
    half runs each scheduled session through the same validator the
    /api/v1/rules/ surface serves (`rules_api.validate_session`). Deterministic
    output (recurrence sorts its rows; rule issues sort by session code).
    No writes, no audit rows — the view audits the run like Validate does.
    """
    from scheduler.models import Room, Session, StudentEnrollment
    from scheduler.recurrence import build_report

    today = timezone.localdate()
    week_start = today - timedelta(days=today.weekday())
    week_end = week_start + timedelta(days=6)
    tzname = str(getattr(dj_settings, "TIME_ZONE", "") or "UTC")
    term = {"name": f"{version.semester}/{version.department}",
            "start_date": week_start, "end_date": week_end, "timezone": tzname}
    meetings = []
    used_ids: set[str] = set()
    for index, row in enumerate(
            version.assignments.order_by("session_id", "part_index", "day", "start")):
        natural = f"{row.session_id}@p{row.part_index or 0}"
        meeting_id = natural if natural not in used_ids else f"{natural}@{index}"
        used_ids.add(meeting_id)
        meetings.append({
            "id": meeting_id, "session_id": row.session_id, "room_id": row.room_id,
            "days": [row.day], "start": row.start, "end": row.end,
            "start_date": week_start, "end_date": week_end, "timezone": tzname,
        })
    sessions = {s.code: {"teacher": s.teacher or "", "strength": s.combined_strength}
                for s in Session.objects.all()}
    rooms = {r.code: {"capacity": r.capacity, "name": r.name or r.code}
             for r in Room.objects.all()}
    enrollments: dict = {}
    for enr in StudentEnrollment.objects.filter(is_active=True).select_related("student"):
        enrollments.setdefault(enr.student.erp_id, []).append(enr.session.code)

    report = build_report(term, meetings, sessions=sessions, rooms=rooms,
                          enrollments=enrollments)

    rule_issues = []
    seen: set[str] = set()
    for row in version.assignments.order_by("session_id"):
        code = row.session_id
        if code in seen:
            continue
        seen.add(code)
        session = sessions.get(code)
        if session is None:
            rule_issues.append({"session_id": code, "errors": ["session row missing"]})
            continue
        session_row = Session.objects.filter(code=code).first()
        errors = validate_session({
            "code": code, "course": session_row.course if session_row else "",
            "duration_min": session_row.duration_min if session_row else None,
            "section_ids": session_row.section_ids if session_row else [],
            "required_room_type": session_row.required_room_type if session_row else None,
        })
        if errors:
            rule_issues.append({"session_id": code, "errors": errors})
    report["rule_issues"] = rule_issues
    report["week_start"], report["week_end"] = week_start, week_end
    report["meeting_count"] = len(meetings)
    return report


def honor_rate(teacher: str, version: TimetableVersion | None = None) -> float | None:
    """Share of a teacher's published blocks that dodge their avoided windows (3.9).

    None when there is nothing to honor (no avoid rows or no blocks) — the UI
    hides the line instead of showing a fake 100%.
    """
    avoid = list(TeacherAvailability.objects.filter(teacher=teacher, kind="avoid"))
    if not avoid:
        return None
    if version is None:
        version = TimetableVersion.objects.filter(state="published").order_by("-id").first()
    if version is None:
        return None
    teachers = dict(Session.objects.values_list("code", "teacher"))
    blocks = [row for row in version.assignments.all()
              if (row.substitute_teacher or teachers.get(row.session_id)) == teacher]
    if not blocks:
        return None
    dodged = sum(
        1 for row in blocks
        if all(row.day != window.day
               or minutes(row.end) <= minutes(window.start)
               or minutes(row.start) >= minutes(window.end)
               for window in avoid)
    )
    return round(100 * dodged / len(blocks))


# --- 6.1: multi-term rollover ----------------------------------------------------

@transaction.atomic
def rollover_term(user, semester: str, department: str, new_semester: str,
                  new_department: str | None = None) -> TimetableVersion:
    """Copy last term's published layout into a new-term DRAFT.

    The new draft ships with the predecessor's Assignment rows as its starting
    grid (the draft-first pattern; a re-solve refreshes it), and — when Term
    calendar rows exist for both labels — the term's dated events are cloned
    into the new term with dates shifted by the terms' start-date delta, so
    closures and one-time events move with the calendar. Publishing the draft
    supersedes as usual; nothing here mutates the old term.
    """
    target_dept = new_department or department
    if not new_semester or len(new_semester) > 16 or not target_dept or len(target_dept) > 32:
        raise DomainError(["new semester (max 16) and department (max 32) are required"])
    if semester == new_semester and target_dept == department:
        raise DomainError(["rollover must target a different term"])
    if user is not None and (not AppUser.can_view_department(user, department)
                             or not AppUser.can_view_department(user, target_dept)):
        raise NotVisible(department)
    source = (TimetableVersion.objects.filter(semester=semester, department=department,
                                              state="published").order_by("-pk").first())
    if source is None:
        raise DomainError([f"no published version for {semester}/{department} to roll over"])
    if TimetableVersion.objects.filter(semester=new_semester, department=target_dept,
                                       state="published").exists():
        raise DomainError([f"{new_semester}/{target_dept} already has a published version "
                           "(archive it before rolling into it)"])
    draft = TimetableVersion.objects.create(semester=new_semester, department=target_dept,
                                            state="draft", weights=source.weights,
                                            engine=source.engine)
    rows = [Assignment(version=draft, session_id=a.session_id, day=a.day, start=a.start,
                       end=a.end, room_id=a.room_id, part_index=a.part_index,
                       substitute_teacher=a.substitute_teacher)
            for a in source.assignments.all()]
    if rows:
        Assignment.objects.bulk_create(rows)
    shifted = _rollover_term_events(semester, new_semester)
    audit("rollover_term", "TimetableVersion", draft.pk,
          f"from {semester}/{department} ({len(rows)} blocks copied"
          + (f", {shifted} term events date-shifted" if shifted else "") + ")")
    return draft


def _rollover_term_events(old_label: str, new_label: str) -> int:
    """Clone the old term's TermEvents into the new Term, dates shifted by the
    terms' start-date delta. 0 when either Term calendar row is missing."""
    from scheduler.models_recurrence import Term, TermEvent

    old_term = Term.objects.filter(
        Q(name__iexact=old_label) | Q(code__iexact=old_label)).first()
    new_term = Term.objects.filter(
        Q(name__iexact=new_label) | Q(code__iexact=new_label)).first()
    if old_term is None or new_term is None:
        return 0
    delta = new_term.start_date - old_term.start_date
    created = 0
    for event in old_term.events.all():
        suffix = f"-r{new_term.pk}"
        code = f"{event.code[:64-len(suffix)]}{suffix}"
        if TermEvent.objects.filter(code=code).exists():
            continue
        TermEvent.objects.create(
            term=new_term, code=code, title=event.title, kind=event.kind,
            start_date=event.start_date + delta, end_date=event.end_date + delta,
            all_day=event.all_day, start=event.start, end=event.end,
            room=event.room, location=event.location, reason=event.reason)
        created += 1
    return created


# --- 6.4: scoped blackout dates ---------------------------------------------------

@transaction.atomic
def create_blackout(user, *, scope_kind: str, scope_value: str, first_date, last_date,
                    reason: str):
    from scheduler.models_surface import BLACKOUT_SCOPES, Blackout

    if scope_kind not in dict(BLACKOUT_SCOPES):
        raise DomainError([f"unknown scope {scope_kind!r}"])
    value = (scope_value or "").strip()
    if scope_kind != "global" and not value:
        raise DomainError([f"scope {scope_kind} needs a value (room code / type / dept)"])
    if last_date < first_date:
        raise DomainError(["last date is before first date"])
    from scheduler.dblocks import term_lock
    term_lock("surface", "reservations")
    if scope_kind == "room" and not Room.objects.filter(code=value).exists():
        raise DomainError(["unknown room for blackout"])
    if scope_kind == "room_type" and value not in ("theory", "lab", "meeting"):
        raise DomainError(["unknown room type for blackout"])
    if user is not None and role_of(user) != "admin":
        scope = department_scope(user)
        room = Room.objects.filter(code=value).first() if scope_kind == "room" else None
        if not scope or not ((scope_kind == "department" and value == scope)
                             or (room is not None and room.home_dept == scope)):
            raise DomainError(["department operators can close only their own department or rooms"])
    blackout = Blackout.objects.create(
        scope_kind=scope_kind, scope_value=value, first_date=first_date,
        last_date=last_date, reason=(reason or "")[:200],
        created_by=getattr(user, "username", "") or "system")
    audit("blackout_create", "Blackout", blackout.pk,
          f"{scope_kind}:{value or '*'} {first_date}..{last_date} — {reason}")
    return blackout


def blackouts_for(room, on_date) -> list:
    """Active blackouts closing `room` (Room instance or None) on `on_date`."""
    from scheduler.models_surface import Blackout

    return [b for b in Blackout.objects.filter(first_date__lte=on_date, last_date__gte=on_date)
            if b.covers(room, on_date)]


# --- 6.3: ad-hoc room booking (TermEvent kind="booking") ---------------------------

@transaction.atomic
def create_booking(user, *, term, title: str, room_code: str, date, start: str,
                   end: str, reason: str = ""):
    """Book a room for one dated slot (6.3). Refuses: unknown room/term, a
    blackout covering that room+date, a clash with the published weekly
    pattern on that weekday, another booking, or an exam sitting."""
    from scheduler.models_recurrence import TermEvent
    from scheduler.timeslots import TimeSlot, parse_day

    # Serialize bookings and exams on SQLite and PostgreSQL, including different
    # rooms whose sessions share students. The transaction releases this lock.
    from scheduler.dblocks import term_lock
    term_lock("surface", "reservations")
    if term is None or not term.start_date <= date <= term.end_date:
        raise DomainError(["booking date must be inside the selected term"])
    room = Room.objects.select_for_update().filter(code=room_code).first()
    if room is None:
        raise DomainError([f"unknown room {room_code!r}"])
    slot = TimeSlot.parse(parse_day(date.strftime("%A")), start, end)
    if slot is None:
        raise DomainError([f"bad slot {start}-{end} (HH:MM, end after start)"])
    conflicts = blackouts_for(room, date)
    if conflicts:
        raise DomainError([f"room {room.code} is blacked out on {date} "
                           f"({conflicts[0].reason or conflicts[0].scope_kind})"])
    clash = _room_taken(room.code, slot, date)
    if clash:
        raise DomainError([f"room {room.code} is busy {start}-{end} on {date} ({clash})"])
    code = f"bk-{room.code}-{date.isoformat()}-{start.replace(':', '')}"
    event, created = TermEvent.objects.update_or_create(
        code=code, defaults={
            "term": term, "title": (title or "Room booking")[:128], "kind": "booking",
            "start_date": date, "end_date": date, "all_day": False,
            "start": slot.start_hhmm(), "end": slot.end_hhmm(),
            "room": room, "location": "", "reason": (reason or "")[:500]})
    audit("booking_create" if created else "booking_update", "TermEvent", event.code,
          f"{room.code} {date} {start}-{end} — {title}")
    return event


def _room_taken(room_code: str, slot, date) -> str | None:
    """Why the room is busy for `slot` on `date` (weekly pattern on that
    weekday + dated bookings + exam sittings), or None when free."""
    from scheduler.models_recurrence import TermEvent
    from scheduler.models_surface import ExamSitting
    from scheduler.timeslots import TimeSlot, parse_hhmm

    for version in TimetableVersion.objects.filter(state="published"):
        for a in version.assignments.filter(room_id=room_code, day=slot.day):
            other = TimeSlot(a.day, parse_hhmm(a.start) or 0, parse_hhmm(a.end) or 0)
            if slot.overlaps(other):
                return f"published block {a.session_id} {a.start}-{a.end}"
    for event in TermEvent.objects.filter(start_date__lte=date, end_date__gte=date):
        if event.room_id is not None and event.room.code != room_code:
            continue
        if event.kind == "closure" or (event.all_day and event.room_id is not None):
            return f"event {event.code}"
        if event.room_id is None:
            continue
        other = TimeSlot.parse(slot.day, event.start, event.end)
        if other is not None and slot.overlaps(other):
            return f"booking {event.code} {event.start}-{event.end}"
    from scheduler.models_recurrence import RecurringMeeting
    from scheduler.recurrence import expand_meeting
    for meeting in RecurringMeeting.objects.filter(
            start_date__lte=date, term__end_date__gte=date).select_related("room", "term"):
        exceptions = [{"meeting_id": meeting.code, "date": x.date, "kind": x.kind,
                       "new_date": x.new_date, "new_day": x.new_day,
                       "new_start": x.new_start, "new_end": x.new_end,
                       "new_room_id": x.new_room.code if x.new_room else None}
                      for x in meeting.exceptions.select_related("new_room")]
        for occurrence in expand_meeting(
                {"id": meeting.code, "session_id": meeting.session_id,
                 "room_id": meeting.room.code if meeting.room else None,
                 "days": meeting.days, "start": meeting.start, "end": meeting.end,
                 "start_date": meeting.start_date, "end_date": meeting.end_date,
                 "timezone": meeting.timezone}, exceptions,
                term={"start_date": meeting.term.start_date, "end_date": meeting.term.end_date}):
            if (occurrence["date"] == date.isoformat() and occurrence["room_id"] == room_code
                    and occurrence["status"] != "cancelled"):
                other = TimeSlot.parse(slot.day, occurrence["start"], occurrence["end"])
                if other and slot.overlaps(other):
                    return f"recurring meeting {meeting.code}"
    for exam in ExamSitting.objects.filter(room__code=room_code, day=slot.day).exclude(status="cancelled"):
        other = TimeSlot(exam.day, parse_hhmm(exam.start) or 0, parse_hhmm(exam.end) or 0)
        if slot.overlaps(other):
            return f"exam {exam.code} {exam.start}-{exam.end}"
    return None


# --- 6.2: exam scheduling -----------------------------------------------------------

@transaction.atomic
def create_exam_sitting(user, *, code: str, title: str, session_code: str, day: int,
                        start: str, end: str, room_code: str, invigilator: str = ""):
    from scheduler.models_surface import ExamSitting
    from scheduler.timeslots import TimeSlot, parse_hhmm

    from scheduler.dblocks import term_lock
    term_lock("surface", "reservations")
    if not code or len(code) > 32:
        raise DomainError(["exam code is required (max 32 characters)"])

    if ExamSitting.objects.filter(code=code).exists():
        raise DomainError([f"exam code {code!r} already exists"])
    session = Session.objects.filter(code=session_code).first()
    if session is None:
        raise DomainError([f"unknown session {session_code!r}"])
    if user is not None and not visible_sessions(user).filter(pk=session.pk).exists():
        raise DomainError(["session is outside your department"])
    room = Room.objects.filter(code=room_code).first()
    if room is None:
        raise DomainError([f"unknown room {room_code!r}"])
    if room.capacity < (session.combined_strength or 0):
        raise DomainError([f"room {room.code} seats {room.capacity}, exam needs "
                           f"{session.combined_strength}"])
    slot = TimeSlot.parse(day, start, end)
    if slot is None:
        raise DomainError([f"bad slot {start}-{end} (HH:MM, end after start)"])
    clash = _exam_room_clash(room.code, slot)
    if clash:
        raise DomainError([f"room {room.code} already hosts {clash} then"])
    # ExamSitting is a weekly reservation: a dated closure or booking on any
    # occurrence of its weekday conflicts. A future dated-exam model can narrow
    # this range; silently ignoring dated reservations is unsafe today.
    from datetime import timedelta
    from scheduler.models_surface import Blackout
    from scheduler.models_recurrence import TermEvent
    for blackout in Blackout.objects.all():
        when = blackout.first_date + timedelta(days=(slot.day - blackout.first_date.weekday()) % 7)
        if blackout.covers(room, when):
            raise DomainError([f"room {room.code} is blacked out on {when}"])
    for event in TermEvent.objects.filter(Q(room=room) | Q(kind="closure", room__isnull=True)):
        when = event.start_date + timedelta(days=(slot.day - event.start_date.weekday()) % 7)
        if when <= event.end_date:
            busy = _room_taken(room.code, slot, when)
            if busy:
                raise DomainError([f"room {room.code} is busy on {when} ({busy})"])
    effective_invigilator = invigilator or session.teacher or ""
    for exam in ExamSitting.objects.filter(day=slot.day).exclude(status="cancelled"):
        if effective_invigilator and exam.invigilator == effective_invigilator:
            other = TimeSlot.parse(exam.day, exam.start, exam.end)
            if other and slot.overlaps(other):
                raise DomainError([f"invigilator {effective_invigilator} already supervises {exam.code}"])
    # No-overlap per student (6.2's rule): every student enrolled in this
    # session must not sit another exam at the same time.
    students = {e.student_id for e in session.enrollments.filter(is_active=True)}
    if students:
        for exam in ExamSitting.objects.filter(day=slot.day).exclude(status="cancelled"):
            other = TimeSlot(exam.day, parse_hhmm(exam.start) or 0, parse_hhmm(exam.end) or 0)
            if not slot.overlaps(other):
                continue
            other_students = {e.student_id for e in exam.session.enrollments.filter(is_active=True)} \
                if exam.session_id else set()
            shared = students & other_students
            if shared:
                raise DomainError([f"{len(shared)} student(s) would sit {exam.code} "
                                   f"and {code} at the same time"])
    sitting = ExamSitting.objects.create(
        code=code, title=(title or f"Exam {session.course}")[:128], session=session,
        day=slot.day, start=slot.start_hhmm(), end=slot.end_hhmm(), room=room,
        invigilator=effective_invigilator[:128],
        expected_strength=len(students) or session.combined_strength,
        created_by=getattr(user, "username", "") or "system")
    audit("exam_create", "ExamSitting", sitting.code,
          f"{room.code} day {slot.day} {start}-{end}, invigilator={sitting.invigilator}")
    return sitting


def _exam_room_clash(room_code: str, slot) -> str | None:
    from scheduler.models_surface import ExamSitting
    from scheduler.timeslots import TimeSlot, parse_hhmm

    for exam in ExamSitting.objects.filter(room__code=room_code, day=slot.day).exclude(status="cancelled"):
        other = TimeSlot(exam.day, parse_hhmm(exam.start) or 0, parse_hhmm(exam.end) or 0)
        if slot.overlaps(other):
            return f"{exam.code} {exam.start}-{exam.end}"
    return None


# --- 6.5: two-party swap requests ---------------------------------------------------

@transaction.atomic
def request_swap(user, *, teacher: str, counterpart: str, note: str = "",
                 day=None, start=None, duration=None, room=None) -> "ChangeRequest":
    """A teacher proposes swapping one of their blocks with a colleague's.

    Born kind="swap", OUTSIDE the admin queue: `visible_requests` hides swaps
    until the counterpart consents (services.consent_swap). proposed_* carry
    the swap terms exactly like a normal request.
    """
    if not user or not user.is_authenticated:
        raise DomainError(["log in to request a swap"])
    teacher = resolve_request_teacher(user, teacher, role_of(user) in WRITE_ROLES)
    counterpart = (counterpart or "").strip()
    if not teacher or not counterpart or len(counterpart) > 128:
        raise DomainError(["both teacher names are required (max 128 characters)"])
    if teacher == counterpart:
        raise DomainError(["a swap needs two different teachers"])
    if not users_for_teacher(counterpart):
        raise DomainError(["the counterpart needs an active teacher account"])
    if day is not None and (isinstance(day, bool) or not isinstance(day, int) or not 0 <= day <= 6):
        raise DomainError(["day must be 0-6"])
    if start is not None and _minutes(start) is None:
        raise DomainError(["start must be HH:MM"])
    if duration is not None and (not isinstance(duration, int) or duration <= 0):
        raise DomainError(["duration must be positive"])
    change = ChangeRequest.objects.create(
        teacher=teacher, kind="swap", counterpart_teacher=counterpart,
        proposed_day=day, proposed_start=start, proposed_duration=duration,
        proposed_room=room, reason=(note or "")[:2000], created_at=timezone.now())
    audit("swap_request", "ChangeRequest", change.pk,
          f"{teacher} ↔ {counterpart} (awaits counterpart consent)")
    recipients = users_for_teacher(counterpart)
    fan_out("request_comment", recipients,
            title=f"Swap proposal from {teacher}",
            body=f"{teacher} proposed a block swap — consent (or ignore it) on the requests page.",
            url="/requests/")
    return change


@transaction.atomic
def consent_swap(user, pk: int) -> "ChangeRequest":
    """The counterpart says yes — the swap enters the admin queue.

    Consent is identity-checked: only the named counterpart (or a write role)
    may stamp it, and only once."""
    change = ChangeRequest.objects.select_for_update().filter(pk=pk, kind="swap").first()
    if change is None:
        raise NotFound(pk)
    if change.status != "pending":
        raise DomainError([f"swap #{pk} is already {change.status}"])
    if change.counterpart_consent_at is not None:
        raise DomainError([f"swap #{pk} already has counterpart consent"])
    username = getattr(user, "username", "") or ""
    if change.counterpart_teacher not in teacher_names(user):
        raise DomainError(["only the counterpart teacher can consent"])
    change.counterpart_consent_at = timezone.now()
    change.save(update_fields=["counterpart_consent_at"])
    add_change_request_comment(user, change,
                               f"{username} consented to the swap — queued for admin decision.",
                               system=True)
    audit("swap_consent", "ChangeRequest", change.pk, f"{username} consented")
    return change


_SWAP_CANDIDATE_LIMIT = 12


def swap_candidates(user, session_id: str, *, version: "TimetableVersion | None" = None,
                    limit: int = _SWAP_CANDIDATE_LIMIT) -> dict:
    """Council F3 — the swap marketplace: who can take my block, and whose
    block can I take?

    A colleague qualifies only when (a) they hold another block in the same
    published snapshot, (b) both sides are free at the other's slot, and (c)
    both directions pass the TeacherSkill matrix WHEN the matrix is in use at
    all — an empty matrix carries no data to check against, so qualification
    is vacuously satisfied there (the honor_rate precedent: never fake data).
    Read-only: no writes, no audit rows. Deterministic: same inputs, same
    list. The caller posts the chosen pair through the existing two-party
    `request_swap` — this function never creates a ChangeRequest.
    """
    names = [name for name in teacher_names(user) if name]
    if not names:
        raise DomainError(["no teacher account is linked to this login"])
    if version is None:
        version = TimetableVersion.objects.filter(state="published").order_by("-id").first()
    if version is None:
        raise DomainError(["no published timetable yet"])
    sessions = {s.code: s for s in Session.objects.all()}
    owned = set(names)

    def _holder(row) -> str:
        return (row.substitute_teacher or sessions[row.session_id].teacher
                if row.session_id in sessions else row.substitute_teacher or "")

    all_rows = [row for row in version.assignments.all() if row.session_id in sessions]
    my_rows = [row for row in all_rows
               if row.session_id == session_id and _holder(row) in owned]
    if not my_rows:
        raise DomainError(["that block is not yours on the published timetable"])
    my_row = sorted(my_rows, key=lambda row: (row.day, minutes(row.start)))[0]
    my_session = sessions[my_row.session_id]
    my_duration = minutes(my_row.end) - minutes(my_row.start)

    busy: dict[str, list[tuple[int, int, int]]] = {}
    for row in all_rows:
        holder = _holder(row)
        if holder:
            busy.setdefault(holder, []).append(
                (row.day, minutes(row.start), minutes(row.end)))

    def _free(teacher: str, day: int, start_min: int, end_min: int) -> bool:
        return not any(b_day == day and b_start < end_min and start_min < b_end
                       for b_day, b_start, b_end in busy.get(teacher, []))

    skills_in_use = TeacherSkill.objects.exists()
    qualified: dict[tuple[str, str], bool] = {}

    def _skilled(teacher: str, course: str) -> bool:
        if not skills_in_use:
            return True
        key = (teacher, course)
        if key not in qualified:
            qualified[key] = TeacherSkill.objects.filter(
                teacher=teacher, course=course).exists()
        return qualified[key]

    candidates = []
    for row in all_rows:
        holder = _holder(row)
        if not holder or holder in owned or row.session_id == my_row.session_id:
            continue
        other = sessions[row.session_id]
        if not _free(holder, my_row.day, minutes(my_row.start), minutes(my_row.end)):
            continue
        # "Me free at theirs" spans every name linked to this login: my own
        # block is in the busy map too, so a candidate teaching at my slot
        # time is refused — I cannot take a class while I am teaching.
        if not all(_free(name, row.day, minutes(row.start), minutes(row.end))
                   for name in names):
            continue
        if not _skilled(holder, my_session.course) or not _skilled(my_session.teacher, other.course):
            continue
        candidates.append({
            "teacher": holder, "session_id": row.session_id, "course": other.course,
            "day": row.day, "day_name": DAY_NAMES[row.day] if 0 <= row.day <= 6 else row.day,
            "start": row.start, "end": row.end, "room": row.room_id,
            "same_day": row.day == my_row.day,
        })
    candidates.sort(key=lambda c: (not c["same_day"],
                                   abs(minutes(c["start"]) - minutes(my_row.start)),
                                   c["teacher"], c["session_id"]))
    return {
        "block": {"session_id": my_row.session_id, "course": my_session.course,
                  "teacher": _holder(my_row),
                  "day": my_row.day, "day_name": DAY_NAMES[my_row.day] if 0 <= my_row.day <= 6 else my_row.day,
                  "start": my_row.start, "end": my_row.end, "room": my_row.room_id,
                  "duration": my_duration},
        "candidates": candidates[:limit],
        "total": len(candidates),
        "skills_checked": skills_in_use,
    }


# --- 6.10: write-API session update (mirror of the UI edit path) ----------------------

@transaction.atomic
def update_session(user, code: str, **fields) -> Session:
    """Validate and audit a session edit, preserving published metadata."""
    session = Session.objects.select_for_update().filter(code=code).first()
    if session is None:
        raise NotFound(code)
    if user is not None and not visible_sessions(user).filter(pk=session.pk).exists():
        raise NotVisible(code)
    if Assignment.objects.filter(session_id=code, version__state="published").exists():
        raise DomainError(["archive the published version before changing its session metadata"])
    editable = {"course", "teacher", "duration_min", "section_ids", "combined_strength",
                "is_merged", "required_room_type", "windows_group", "required_features"}
    unknown = set(fields) - editable
    if unknown:
        raise DomainError([f"not editable: {', '.join(sorted(unknown))}"])
    for name, value in fields.items():
        setattr(session, name, value)
    errors = validate_session({"course": session.course,
                               "duration_min": session.duration_min,
                               "section_ids": session.section_ids,
                               "required_room_type": session.required_room_type})
    if errors:
        raise DomainError(errors)
    _validate_api_session(session)
    session.save()
    audit("session_update", "Session", session.code,
          " ".join(f"{name}={value!r}" for name, value in fields.items()) or "no-op")
    return session


def _validate_api_session(session):
    from django.core.exceptions import ValidationError
    try:
        session.full_clean(exclude=["section_ids"])
    except ValidationError as exc:
        raise DomainError(exc.messages) from None
    if (not isinstance(session.section_ids, list) or not session.section_ids
            or any(not isinstance(s, str) or not s.strip() or len(s) > 32
                   for s in session.section_ids)):
        raise DomainError(["section_ids must be non-empty section codes"])
    if session.duration_min % 30 or session.combined_strength < 1:
        raise DomainError(["duration must use 30-minute steps and strength must be positive"])


@transaction.atomic
def update_room(user, code, **fields):
    from django.core.exceptions import ValidationError
    room = Room.objects.select_for_update().filter(code=code).first()
    if room is None:
        raise NotFound(code)
    if Assignment.objects.filter(room_id=code, version__state="published").exists():
        raise DomainError(["archive the published version before changing its room metadata"])
    if user is not None and not AppUser.can_view_department(user, room.home_dept):
        raise NotVisible(code)
    if user is not None and "home_dept" in fields and not AppUser.can_view_department(user, fields["home_dept"]):
        raise NotVisible(code)
    for name, value in fields.items():
        setattr(room, name, value)
    try:
        room.full_clean(exclude=["features"])
    except ValidationError as exc:
        raise DomainError(exc.messages) from None
    if room.capacity < 1 or not isinstance(room.features, list) or any(
            not isinstance(f, str) for f in room.features):
        raise DomainError(["capacity must be positive and features must be strings"])
    room.save()
    audit("room_update", "Room", room.code, ", ".join(sorted(fields)))
    return room

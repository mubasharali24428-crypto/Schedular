"""Server-owned scope for advanced AI tool calls.

The advanced-tools page renders department/semester selectors, but the request
body used to be forwarded verbatim: a HOD could ask ``plan_semester`` for another
department, or ``detect_scheduling_patterns(full)`` and receive a whole-institution
analysis. A write-role gate proves the caller may mutate; it does not prove which
department they may read. This module is that second answer, derived from the
caller (never from the POST).

Rules (fail closed):
* admin -> unrestricted, arguments unchanged.
* HOD/teacher -> exactly their own department. A missing department refuses.
* ``plan_semester`` is pinned to the caller's department; asking for another one
  is a refusal, not a silent narrowing.
* ``detect_scheduling_patterns`` only supports department scope for non-admins.
* ``predict_resource_usage`` is filtered to the caller's department.
* Any referenced session id must be visible to the caller.
"""
from __future__ import annotations

import copy

from scheduler import services


class AiScopeError(services.DomainError):
    """A tool call crossed the caller's department boundary."""


def _department(user) -> str:
    department = services.department_scope(user)
    if department is None:
        return ""  # admin: handled before this is used
    if not department:
        raise AiScopeError(["No department is assigned to your account; ask an administrator."])
    return department


def _visible_codes(user) -> set:
    return set(services.visible_sessions(user).values_list("code", flat=True))


def _referenced_sessions(value, found: set, depth: int = 0) -> None:
    """Collect session ids from ``session_id`` / ``session`` keys, bounded depth."""
    if depth > 3:
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ("session_id", "session") and isinstance(item, (str, int)):
                found.add(str(item))
            elif isinstance(item, (dict, list)):
                _referenced_sessions(item, found, depth + 1)
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, (dict, list)):
                _referenced_sessions(item, found, depth + 1)


#: Tools that only transform caller-provided data (no DB read). Scope still
#: checks any session ids they mention, so a proposal cannot be built from
#: another department's rows.
_PURE_TOOLS = {"resolve_conflicts", "optimize_schedule", "auto_assign_rooms"}
#: Tools that read the database and therefore need an explicit filter.
_DB_TOOLS = {"plan_semester", "detect_scheduling_patterns", "predict_resource_usage",
             "find_optimal_slots"}


def ensure_visible_sessions(user, args) -> None:
    """Refuse args that reference sessions outside the caller's department.

    Used by the legacy assistant tool endpoint (``check_clash`` and friends),
    whose payload is otherwise forwarded to the tool executor.
    """
    if services.department_scope(user) is None:
        return
    referenced: set = set()
    _referenced_sessions(args, referenced)
    if not referenced:
        return
    foreign = sorted(referenced - _visible_codes(user))
    if foreign:
        raise AiScopeError([
            f"Tool arguments reference sessions outside your department: {', '.join(foreign[:5])}."
        ])


def scope_advanced_call(user, tool_name: str, args) -> dict:
    """Return a copy of ``args`` narrowed to the caller's scope, or raise.

    The input is never mutated. Admins get an ordinary copy; every other role
    gets a department-pinned call or a refusal.
    """
    if not isinstance(args, dict):
        raise AiScopeError(["Tool arguments must be an object."])
    scoped = copy.deepcopy(args)
    if services.department_scope(user) is None:
        return scoped  # admin

    department = _department(user)
    if tool_name not in (_DB_TOOLS | _PURE_TOOLS):
        return scoped  # unknown tools are rejected by the validator, not here

    if tool_name == "plan_semester":
        requested = scoped.get("departments")
        if requested is None:
            requested = []
        if not isinstance(requested, list) or any(not isinstance(code, str) for code in requested):
            raise AiScopeError(["departments must be a list of department codes."])
        foreign = sorted({code for code in requested if code != department})
        if foreign:
            raise AiScopeError([
                f"You can only plan {department!r}; requested {', '.join(foreign)}."
            ])
        scoped["departments"] = [department]

    elif tool_name == "detect_scheduling_patterns":
        requested_scope = (scoped.get("scope") or "department").strip()
        if requested_scope != "department":
            raise AiScopeError(["Only department-scoped pattern analysis is available."])
        filter_id = (scoped.get("filter_id") or "").strip()
        if filter_id and filter_id not in _visible_codes(user):
            from scheduler.models import Room
            if not Room.objects.filter(code=filter_id).exists():
                raise AiScopeError(["That session or room is not available to you."])
        scoped["scope"] = "department"
        scoped["department"] = department

    elif tool_name == "predict_resource_usage":
        scoped["department"] = department

    elif tool_name == "find_optimal_slots":
        session_id = str(scoped.get("session_id") or "")
        if session_id not in _visible_codes(user):
            raise AiScopeError(["That session is not available to you."])

    referenced: set = set()
    _referenced_sessions(scoped, referenced)
    if referenced:
        allowed = _visible_codes(user)
        foreign = sorted(referenced - allowed)
        if foreign:
            raise AiScopeError([
                f"Tool arguments reference sessions outside your department: {', '.join(foreign[:5])}."
            ])
    return scoped

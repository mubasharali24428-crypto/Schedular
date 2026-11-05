"""A2 W31 — neutral resource-allocation contract (pure dicts, no Django, no I/O).

The timetable contract in `solver.types` models classes in rooms on a week grid:
60-180 minute sessions, one session per room at a time, no dependencies and no
deadlines. This module is the general shape a run orchestrator needs: tasks of
any duration, resources that can run `capacity` tasks concurrently, capability
tags, dependency DAGs and deadlines.

Frozen shape (v1 — additive-optional changes need an A0 stamp):

    AllocationRequest {
        "slot_minutes": int > 0,
        "horizon_slots": int > 0,
        "tasks": [{
            "id": non-empty str, unique,
            "duration_slots": int > 0,
            "requires": [non-empty str],        # capability tags, default []
            "depends_on": [task id],            # default []
            "deadline_slot": int | null,        # end <= deadline, default None
            "priority": int,                    # default 0, objective tie-break only
        }],
        "resources": [{
            "id": non-empty str, unique,
            "capacity": int > 0,
            "capabilities": [non-empty str],    # default []
            "availability": [{"start_slot": int, "end_slot": int}],  # default full horizon
        }],
    }

Authority: this contract proposes assignments only. It does not queue, dispatch,
approve, or widen permissions; the Harness run queue remains authoritative.
"""

from __future__ import annotations

from typing import Any

from solver.types import ContractError

DEFAULT_SLOT_MINUTES = 30
MAX_HORIZON_SLOTS = 10_000
MAX_DURATION_SLOTS = 10_000

_REQUEST_KEYS = ("slot_minutes", "horizon_slots", "tasks", "resources")


def _as_int(value: Any) -> int | None:
    """Accept ints only; bool is not an int for contract purposes."""
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int) else None


def _fail(what: str, problems: list[str]) -> None:
    if problems:
        raise ContractError(what, problems)


def _string_list(raw: Any, what: str, problems: list[str]) -> list[str]:
    value = [] if raw is None else raw
    if not isinstance(value, (list, tuple)):
        problems.append(f"{what} must be a list")
        return []
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            problems.append(f"{what} entries must be non-empty strings")
            return []
        cleaned.append(item)
    return cleaned


def _window(raw: Any, horizon: int, index: int, problems: list[str]) -> dict | None:
    if not isinstance(raw, dict):
        problems.append(f"availability[{index}] must be a dict")
        return None
    start = _as_int(raw.get("start_slot"))
    end = _as_int(raw.get("end_slot"))
    if start is None or end is None:
        problems.append(f"availability[{index}] start_slot/end_slot must be ints")
        return None
    if not 0 <= start < end <= horizon:
        problems.append(f"availability[{index}] must satisfy 0 <= start_slot < end_slot <= horizon_slots")
        return None
    return {"start_slot": start, "end_slot": end}


def _merge_windows(windows: list[dict]) -> list[dict]:
    """Union of windows, sorted; touching windows merge so start scans stay linear."""
    if not windows:
        return []
    ordered = sorted(windows, key=lambda w: (w["start_slot"], w["end_slot"]))
    merged = [dict(ordered[0])]
    for window in ordered[1:]:
        last = merged[-1]
        if window["start_slot"] <= last["end_slot"]:
            last["end_slot"] = max(last["end_slot"], window["end_slot"])
        else:
            merged.append(dict(window))
    return merged


def _normalize_task(raw: Any, index: int, problems: list[str]) -> dict | None:
    if not isinstance(raw, dict):
        problems.append(f"tasks[{index}] must be a dict")
        return None
    task_id = raw.get("id")
    if not isinstance(task_id, str) or not task_id.strip():
        problems.append(f"tasks[{index}].id is required and must be a non-empty string")
        return None
    duration = _as_int(raw.get("duration_slots"))
    if duration is None or not 1 <= duration <= MAX_DURATION_SLOTS:
        problems.append(f"task {task_id!r} duration_slots must be 1-{MAX_DURATION_SLOTS}")
    requires = _string_list(raw.get("requires"), f"task {task_id!r} requires", problems)
    depends_on = _string_list(raw.get("depends_on"), f"task {task_id!r} depends_on", problems)
    deadline = raw.get("deadline_slot")
    if deadline is not None:
        deadline = _as_int(deadline)
        if deadline is None or deadline < 0:
            problems.append(f"task {task_id!r} deadline_slot must be a non-negative int or null")
    priority = raw.get("priority", 0)
    priority = _as_int(priority)
    if priority is None:
        problems.append(f"task {task_id!r} priority must be an int")
    return {
        "id": task_id,
        "duration_slots": duration,
        "requires": requires,
        "depends_on": depends_on,
        "deadline_slot": deadline,
        "priority": priority,
    }


def _normalize_resource(raw: Any, index: int, horizon: int, problems: list[str]) -> dict | None:
    if not isinstance(raw, dict):
        problems.append(f"resources[{index}] must be a dict")
        return None
    resource_id = raw.get("id")
    if not isinstance(resource_id, str) or not resource_id.strip():
        problems.append(f"resources[{index}].id is required and must be a non-empty string")
        return None
    capacity = _as_int(raw.get("capacity", 1))
    if capacity is None or capacity <= 0:
        problems.append(f"resource {resource_id!r} capacity must be a positive int")
    capabilities = _string_list(raw.get("capabilities"), f"resource {resource_id!r} capabilities", problems)
    raw_windows = raw.get("availability", [])
    if not isinstance(raw_windows, (list, tuple)):
        problems.append(f"resource {resource_id!r} availability must be a list")
        raw_windows = []
    windows = []
    for window_index, item in enumerate(raw_windows):
        window = _window(item, horizon, window_index, problems)
        if window is not None:
            windows.append(window)
    if not windows:
        # Absent/empty availability means "open for the whole horizon", never "closed".
        windows = [{"start_slot": 0, "end_slot": horizon}]
    return {
        "id": resource_id,
        "capacity": capacity,
        "capabilities": capabilities,
        "availability": _merge_windows(windows),
    }


def _reject_cycles(tasks: list[dict], problems: list[str]) -> None:
    """A dependency cycle is a contract error, not a capacity problem."""
    by_id = {task["id"]: task for task in tasks}
    state: dict[str, int] = {}  # 1 = visiting, 2 = done

    def visit(task_id: str, trail: list[str]) -> None:
        if state.get(task_id) == 2:
            return
        if state.get(task_id) == 1:
            cycle = trail[trail.index(task_id):] + [task_id]
            problems.append("dependency cycle: " + " -> ".join(cycle))
            return
        state[task_id] = 1
        for dependency in by_id[task_id]["depends_on"]:
            if dependency not in by_id:
                continue  # already reported as "depends on unknown task"
            visit(dependency, trail + [task_id])
        state[task_id] = 2

    for task in tasks:
        visit(task["id"], [])


def normalize_allocation(request: dict) -> dict:
    """Validate an AllocationRequest and return the normalized payload.

    Raises ContractError on shape drift. A structurally valid request that cannot
    be satisfied is the solver's business (status "infeasible"), not an error.
    """
    problems: list[str] = []
    if not isinstance(request, dict):
        raise ContractError("AllocationRequest", ["request must be a dict"])
    unknown = sorted(set(request) - set(_REQUEST_KEYS))
    if unknown:
        problems.append(f"unknown keys: {unknown}")
    slot_minutes = _as_int(request.get("slot_minutes", DEFAULT_SLOT_MINUTES))
    if slot_minutes is None or slot_minutes <= 0:
        problems.append("slot_minutes must be a positive int")
    horizon = _as_int(request.get("horizon_slots"))
    if horizon is None or not 1 <= horizon <= MAX_HORIZON_SLOTS:
        problems.append(f"horizon_slots must be 1-{MAX_HORIZON_SLOTS}")
    raw_tasks = request.get("tasks")
    if not isinstance(raw_tasks, (list, tuple)) or not raw_tasks:
        problems.append("tasks must be a non-empty list")
        raw_tasks = []
    raw_resources = request.get("resources")
    if not isinstance(raw_resources, (list, tuple)) or not raw_resources:
        problems.append("resources must be a non-empty list")
        raw_resources = []
    if problems:
        _fail("AllocationRequest", problems)

    tasks = []
    for index, raw in enumerate(raw_tasks):
        task = _normalize_task(raw, index, problems)
        if task is not None:
            tasks.append(task)
    if problems:
        _fail("AllocationRequest", problems)
    task_ids = [task["id"] for task in tasks]
    if len(task_ids) != len(set(task_ids)):
        problems.append("task ids must be unique")
    known = set(task_ids)
    for task in tasks:
        for dependency in task["depends_on"]:
            if dependency not in known:
                problems.append(f"task {task['id']!r} depends on unknown task {dependency!r}")
            elif dependency == task["id"]:
                problems.append(f"task {task['id']!r} depends on itself")

    resources = []
    for index, raw in enumerate(raw_resources):
        resource = _normalize_resource(raw, index, horizon, problems)
        if resource is not None:
            resources.append(resource)
    resource_ids = [resource["id"] for resource in resources]
    if len(resource_ids) != len(set(resource_ids)):
        problems.append("resource ids must be unique")
    _reject_cycles(tasks, problems)
    _fail("AllocationRequest", problems)

    return {
        "slot_minutes": slot_minutes,
        "horizon_slots": horizon,
        "tasks": tasks,
        "resources": resources,
    }


def task_can_run(task: dict, resource: dict) -> bool:
    return set(task["requires"]).issubset(set(resource["capabilities"]))


def allowed_starts(task: dict, resource: dict) -> list[int]:
    """Every start slot where the whole task fits inside one availability window."""
    if not task_can_run(task, resource):
        return []
    duration = task["duration_slots"]
    windows = resource["availability"]
    starts: list[int] = []
    for window in windows:
        latest = window["end_slot"] - duration
        if latest < window["start_slot"]:
            continue
        starts.extend(range(window["start_slot"], latest + 1))
    return starts

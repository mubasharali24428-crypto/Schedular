"""A2 W31 — CP-SAT resource allocation over the neutral contract.

Pure dicts, no Django, no I/O. Proposes assignments only: it does not queue,
dispatch, approve, or widen permissions. This is the general-purpose model the
timetable solver cannot be: any task duration, concurrent capacity, capability
tags, dependency DAG and deadlines.

    from solver.allocation import solve_allocation
    result = solve_allocation(request, time_limit_s=5.0)
"""

from __future__ import annotations

import time

from ortools.sat.python import cp_model

from solver.allocation_types import (
    allowed_starts,
    normalize_allocation,
    task_can_run,
)

DEFAULT_TIME_LIMIT_S = 5.0
WORKERS = 1  # one worker + fixed seed + sorted input => deterministic output
RANDOM_SEED = 20261104

_STATUS = {
    cp_model.OPTIMAL: "optimal",
    cp_model.FEASIBLE: "feasible",
    cp_model.INFEASIBLE: "infeasible",
    cp_model.UNKNOWN: "unknown",
    cp_model.MODEL_INVALID: "model_invalid",
}


def _result(payload: dict, status: str, *, assignments=None, makespan=None,
            completion=None, elapsed_ms=0, reason=None, solver_status=None,
            optimized=True) -> dict:
    return {
        "status": status,
        "slot_minutes": payload["slot_minutes"],
        "horizon_slots": payload["horizon_slots"],
        "assignments": assignments or [],
        "objective": {"makespan_slots": makespan, "weighted_completion": completion},
        "engine": "cpsat-allocation",
        "elapsed_ms": elapsed_ms,
        "reason": reason,
        "solver_status": solver_status or status,
        "optimized": optimized,
    }


def solve_allocation(
    request: dict,
    time_limit_s: float | None = None,
    workers: int | None = None,
    seed: int | None = None,
    optimize: bool = True,
) -> dict:
    """Place every task, or report honestly that it cannot be done.

    status is one of optimal | feasible | infeasible | unknown | model_invalid.
    An infeasible request returns assignments [] and a stable reason string; it
    never raises for a capacity/deadline problem (only ContractError for drift).

    optimize=False stops at the first feasible assignment. Use it to measure how
    long finding a plan takes, separately from proving it good.
    """
    started = time.perf_counter()
    payload = normalize_allocation(request)
    tasks = sorted(payload["tasks"], key=lambda task: task["id"])
    resources = sorted(payload["resources"], key=lambda resource: resource["id"])
    horizon = payload["horizon_slots"]

    def elapsed() -> int:
        return int((time.perf_counter() - started) * 1000)

    for task in tasks:
        capable = [resource for resource in resources if task_can_run(task, resource)]
        if not capable:
            return _result(
                payload, "infeasible", elapsed_ms=elapsed(), optimized=optimize,
                reason=f"task {task['id']!r} requires capabilities no resource provides",
            )
        if task["duration_slots"] > horizon:
            return _result(
                payload, "infeasible", elapsed_ms=elapsed(), optimized=optimize,
                reason=f"task {task['id']!r} is longer than the horizon",
            )
        if not any(allowed_starts(task, resource) for resource in capable):
            return _result(
                payload, "infeasible", elapsed_ms=elapsed(), optimized=optimize,
                reason=f"task {task['id']!r} fits in no availability window",
            )

    model = cp_model.CpModel()
    starts: dict[str, cp_model.IntVar] = {}
    ends: dict[str, cp_model.IntVar] = {}
    presence: dict[tuple[str, str], cp_model.BoolVar] = {}
    intervals: dict[str, list] = {resource["id"]: [] for resource in resources}

    for task in tasks:
        task_id = task["id"]
        duration = task["duration_slots"]
        start = model.NewIntVar(0, horizon - duration, f"start_{task_id}")
        end = model.NewIntVar(duration, horizon, f"end_{task_id}")
        model.Add(end == start + duration)
        starts[task_id] = start
        ends[task_id] = end
        choices = []
        for resource in resources:
            if not task_can_run(task, resource):
                continue
            window_starts = allowed_starts(task, resource)
            if not window_starts:
                continue
            resource_start = model.NewIntVarFromDomain(
                cp_model.Domain.FromValues(window_starts), f"start_{task_id}_{resource['id']}"
            )
            resource_end = model.NewIntVar(0, horizon, f"end_{task_id}_{resource['id']}")
            chosen = model.NewBoolVar(f"pick_{task_id}_{resource['id']}")
            model.Add(resource_start == start).OnlyEnforceIf(chosen)
            interval = model.NewOptionalIntervalVar(
                resource_start, duration, resource_end, chosen,
                f"iv_{task_id}_{resource['id']}",
            )
            intervals[resource["id"]].append(interval)
            presence[(task_id, resource["id"])] = chosen
            choices.append(chosen)
        model.AddExactlyOne(choices)

    for task in tasks:
        for dependency in task["depends_on"]:
            model.Add(starts[task["id"]] >= ends[dependency])
        if task["deadline_slot"] is not None:
            model.Add(ends[task["id"]] <= task["deadline_slot"])

    for resource in resources:
        if intervals[resource["id"]]:
            model.AddCumulative(
                intervals[resource["id"]],
                [1] * len(intervals[resource["id"]]),
                resource["capacity"],
            )

    makespan = model.NewIntVar(0, horizon, "makespan")
    for end in ends.values():
        model.Add(makespan >= end)
    weights = {task["id"]: 1 + max(task["priority"], 0) for task in tasks}
    # Makespan dominates; completion time only breaks ties. scale exceeds the
    # largest possible completion sum, so the two levels never trade against
    # each other.
    scale = len(tasks) * max(weights.values()) * horizon + 1
    if optimize:
        model.Minimize(
            makespan * scale + sum(weights[task_id] * ends[task_id] for task_id in ends)
        )

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = (
        DEFAULT_TIME_LIMIT_S if time_limit_s is None else float(time_limit_s)
    )
    solver.parameters.num_search_workers = WORKERS if workers is None else int(workers)
    solver.parameters.random_seed = RANDOM_SEED if seed is None else int(seed)

    status = solver.Solve(model)
    label = _STATUS.get(status, "unknown")

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return _result(
            payload, label, elapsed_ms=elapsed(), solver_status=label, optimized=optimize,
            reason="no schedule satisfies every constraint within the limit"
            if status == cp_model.INFEASIBLE else "solver returned no usable schedule",
        )

    assignments = []
    for task in tasks:
        task_id = task["id"]
        resource_id = None
        for resource in resources:
            chosen = presence.get((task_id, resource["id"]))
            if chosen is not None and solver.Value(chosen):
                resource_id = resource["id"]
                break
        start_slot = solver.Value(starts[task_id])
        assignments.append(
            {
                "task_id": task_id,
                "resource_id": resource_id,
                "start_slot": start_slot,
                "end_slot": start_slot + task["duration_slots"],
            }
        )

    completion = sum(
        weights[assignment["task_id"]] * assignment["end_slot"] for assignment in assignments
    )
    makespan_value = max(assignment["end_slot"] for assignment in assignments)
    return _result(
        payload, label,
        assignments=assignments,
        makespan=makespan_value,
        completion=completion,
        elapsed_ms=elapsed(),
        solver_status=label,
        optimized=optimize,
    )

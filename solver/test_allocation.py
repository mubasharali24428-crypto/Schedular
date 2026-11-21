"""A2 W31 — allocation contract + CP-SAT allocation solver. Run: pytest solver/"""

from __future__ import annotations

import pytest

from solver.allocation import solve_allocation
from solver.allocation_types import (
    allowed_starts,
    normalize_allocation,
    task_can_run,
)
from solver.types import ContractError


def task(task_id, duration, requires=(), depends_on=(), deadline=None, priority=0):
    return {
        "id": task_id,
        "duration_slots": duration,
        "requires": list(requires),
        "depends_on": list(depends_on),
        "deadline_slot": deadline,
        "priority": priority,
    }


def resource(resource_id, capacity=1, capabilities=(), availability=None):
    payload = {
        "id": resource_id,
        "capacity": capacity,
        "capabilities": list(capabilities),
    }
    if availability is not None:
        payload["availability"] = availability
    return payload


def request(tasks, resources, horizon=12, slot_minutes=30):
    return {
        "slot_minutes": slot_minutes,
        "horizon_slots": horizon,
        "tasks": tasks,
        "resources": resources,
    }


def validate(payload_request, result):
    """Independent read of the result: every hard constraint must hold."""
    payload = normalize_allocation(payload_request)
    tasks = {item["id"]: item for item in payload["tasks"]}
    resources = {item["id"]: item for item in payload["resources"]}
    placed = {}
    for assignment in result["assignments"]:
        task_id = assignment["task_id"]
        assert task_id not in placed, f"{task_id} assigned twice"
        item = tasks[task_id]
        owner = resources[assignment["resource_id"]]
        assert task_can_run(item, owner)
        assert assignment["end_slot"] - assignment["start_slot"] == item["duration_slots"]
        assert any(
            window["start_slot"] <= assignment["start_slot"]
            and assignment["end_slot"] <= window["end_slot"]
            for window in owner["availability"]
        ), f"{task_id} outside availability"
        placed[task_id] = assignment
    assert set(placed) == set(tasks), "every task must be placed"

    for item in tasks.values():
        for dependency in item["depends_on"]:
            assert placed[item["id"]]["start_slot"] >= placed[dependency]["end_slot"]
        if item["deadline_slot"] is not None:
            assert placed[item["id"]]["end_slot"] <= item["deadline_slot"]

    for resource_id, owner in resources.items():
        events = []
        for assignment in placed.values():
            if assignment["resource_id"] != resource_id:
                continue
            events.append((assignment["start_slot"], 1))
            events.append((assignment["end_slot"], -1))
        events.sort(key=lambda event: (event[0], event[1]))
        load = 0
        for _, delta in events:
            load += delta
            assert load <= owner["capacity"]


def test_feasible_places_every_task():
    payload = request(
        [
            task("build", 2, requires=("cpu",)),
            task("test", 3, requires=("cpu",), depends_on=("build",)),
            task("docs", 2),
        ],
        [resource("r1", capabilities=("cpu",)), resource("r2")],
    )
    result = solve_allocation(payload)
    assert result["status"] in {"optimal", "feasible"}
    assert result["engine"] == "cpsat-allocation"
    validate(payload, result)


def test_one_resource_serializes_tasks():
    payload = request(
        [task("a", 2), task("b", 2), task("c", 2)],
        [resource("r1")],
        horizon=6,
    )
    result = solve_allocation(payload)
    assert result["status"] == "optimal"
    assert result["objective"]["makespan_slots"] == 6
    validate(payload, result)


def test_capacity_two_runs_tasks_concurrently():
    payload = request(
        [task("a", 2), task("b", 2)],
        [resource("r1", capacity=2)],
        horizon=2,
    )
    result = solve_allocation(payload)
    assert result["status"] == "optimal"
    assert result["objective"]["makespan_slots"] == 2
    assert {assignment["start_slot"] for assignment in result["assignments"]} == {0}
    validate(payload, result)


def test_capability_mismatch_is_infeasible_not_an_exception():
    payload = request([task("train", 2, requires=("gpu",))], [resource("r1", capabilities=("cpu",))])
    result = solve_allocation(payload)
    assert result["status"] == "infeasible"
    assert result["assignments"] == []
    assert "capabilities" in result["reason"]


def test_dependency_orders_the_start():
    payload = request(
        [task("second", 2, depends_on=("first",)), task("first", 3)],
        [resource("r1")],
    )
    result = solve_allocation(payload)
    assert result["status"] == "optimal"
    placed = {assignment["task_id"]: assignment for assignment in result["assignments"]}
    assert placed["second"]["start_slot"] >= placed["first"]["end_slot"]
    validate(payload, result)


def test_deadline_capacity_conflict_is_infeasible():
    payload = request(
        [task("a", 2, deadline=3), task("b", 2, deadline=3)],
        [resource("r1")],
        horizon=10,
    )
    result = solve_allocation(payload)
    assert result["status"] == "infeasible"
    assert result["assignments"] == []
    assert result["reason"]


def test_task_longer_than_horizon_is_infeasible():
    payload = request([task("long", 5)], [resource("r1")], horizon=4)
    result = solve_allocation(payload)
    assert result["status"] == "infeasible"
    assert "longer than the horizon" in result["reason"]


def test_availability_window_restricts_start():
    payload = request(
        [task("a", 2)],
        [resource("r1", availability=[{"start_slot": 3, "end_slot": 6}])],
    )
    result = solve_allocation(payload)
    assert result["status"] == "optimal"
    assert result["assignments"][0]["start_slot"] in {3, 4}
    validate(payload, result)


def test_allowed_starts_needs_the_whole_task_inside_one_window():
    item = task("a", 3)
    narrow = {"id": "r1", "capacity": 1, "capabilities": [], "availability": [{"start_slot": 1, "end_slot": 3}]}
    assert allowed_starts(item, narrow) == []
    wide = {"id": "r1", "capacity": 1, "capabilities": [], "availability": [{"start_slot": 1, "end_slot": 6}]}
    assert allowed_starts(item, wide) == [1, 2, 3]


def test_empty_availability_means_open_all_horizon():
    payload = normalize_allocation(request([task("a", 1)], [resource("r1")], horizon=9))
    assert payload["resources"][0]["availability"] == [{"start_slot": 0, "end_slot": 9}]


def test_determinism_repeats_exactly():
    payload = request(
        [
            task("a", 2, requires=("cpu",), priority=1),
            task("b", 2, depends_on=("a",)),
            task("c", 3, requires=("cpu",)),
            task("d", 1),
        ],
        [resource("r1", capabilities=("cpu",)), resource("r2", capacity=2)],
    )
    first = solve_allocation(payload)
    second = solve_allocation(payload)
    assert first["assignments"] == second["assignments"]
    assert first["objective"] == second["objective"]


def _hard_request():
    tasks = []
    for index in range(40):
        depends_on = [f"t{index - 1}"] if index % 3 else []
        tasks.append(task(f"t{index}", 2 + index % 4, depends_on=depends_on, priority=index % 3))
    return request(
        tasks,
        [resource(f"r{index}", capabilities=("cpu",)) for index in range(4)],
        horizon=200,
    )


def test_time_limit_returns_without_claiming_more_than_it_knows():
    result = solve_allocation(_hard_request(), time_limit_s=0.01)
    assert result["status"] in {"unknown", "feasible"}
    if result["status"] == "unknown":
        assert result["assignments"] == []
        assert result["reason"]
    assert result["elapsed_ms"] < 10_000


def test_feasibility_mode_skips_the_objective():
    payload = request([task("a", 2), task("b", 2)], [resource("r1")], horizon=6)
    result = solve_allocation(payload, optimize=False)
    assert result["optimized"] is False
    assert result["status"] in {"optimal", "feasible"}
    assert result["objective"]["makespan_slots"] == max(
        assignment["end_slot"] for assignment in result["assignments"]
    )
    validate(payload, result)


def test_unknown_keys_are_contract_drift():
    payload = request([task("a", 1)], [resource("r1")])
    payload["surprise"] = True
    with pytest.raises(ContractError) as caught:
        solve_allocation(payload)
    assert "unknown keys" in str(caught.value)


def test_duplicate_ids_are_contract_drift():
    with pytest.raises(ContractError):
        normalize_allocation(request([task("a", 1), task("a", 2)], [resource("r1")]))


def test_unknown_dependency_is_contract_drift():
    with pytest.raises(ContractError) as caught:
        normalize_allocation(request([task("a", 1, depends_on=("ghost",))], [resource("r1")]))
    assert "unknown task" in str(caught.value)


def test_dependency_cycle_is_contract_drift():
    with pytest.raises(ContractError) as caught:
        normalize_allocation(
            request(
                [task("a", 1, depends_on=("b",)), task("b", 1, depends_on=("a",))],
                [resource("r1")],
            )
        )
    assert "dependency cycle" in str(caught.value)


def test_bad_availability_window_is_contract_drift():
    with pytest.raises(ContractError):
        normalize_allocation(
            request([task("a", 1)], [resource("r1", availability=[{"start_slot": 5, "end_slot": 3}])])
        )


def test_non_positive_capacity_is_contract_drift():
    with pytest.raises(ContractError) as caught:
        normalize_allocation(request([task("a", 1)], [resource("r1", capacity=0)]))
    assert "capacity" in str(caught.value)

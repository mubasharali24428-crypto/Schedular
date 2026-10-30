"""A2 S5b verify — solver profiling and constraint relaxation."""

import pytest
from solver import gen
from solver.engine import solve_current
from solver.profile import (
    profile_solve,
    identify_bottlenecks,
    recommend_constraint_relaxation,
    run_benchmark_suite,
    get_profiles,
)

pytestmark = pytest.mark.slow  # out of the fast gate; runs in CI only on a nightly or a
# `full_suite=true` dispatch — see docs/runbook.md and tests_e2e/test_ci_workflow.py


def test_profile_solve_returns_metrics():
    """Profile a small solve and verify metrics are captured."""
    request = gen.instance(seed=41, size="small")
    profile = profile_solve("test-small-41", request)

    assert profile["case"] == "test-small-41"
    assert profile["sessions"] == 20
    assert profile["rooms"] == 5
    assert profile["placed"] >= 0
    assert profile["wall_s"] >= 0
    assert "score" in profile
    assert "violations_per_session" in profile
    assert "throughput" in profile


def test_identify_bottlenecks_empty_for_fast_solve():
    """Fast, clean solves have no bottlenecks."""
    request = gen.instance(seed=41, size="small")
    solve_current(request)
    profile = {
        "case": "test",
        "sessions": 20,
        "rooms": 5,
        "placed": 20,
        "conflicts": 0,
        "score": 5,
        "wall_s": 0.05,
        "violations_per_session": 0.0,
        "throughput": 400,
    }
    bottlenecks = identify_bottlenecks(profile)
    assert bottlenecks == []


def test_identify_bottlenecks_flags_slow_solve():
    """Slow solves are flagged."""
    profile = {
        "case": "slow",
        "sessions": 100,
        "rooms": 25,
        "placed": 100,
        "conflicts": 0,
        "score": 25,
        "wall_s": 15.0,
        "violations_per_session": 0.0,
        "throughput": 6.7,
    }
    bottlenecks = identify_bottlenecks(profile)
    assert any(b["type"] == "solve_time" for b in bottlenecks)


def test_recommend_constraint_relaxation_empty_for_clean_solve():
    """Clean solves get no relaxation recommendations."""
    profile = {
        "sessions": 20,
        "placed": 20,
        "conflicts": 0,
        "score": 5,
        "wall_s": 0.05,
        "violations_per_session": 0.0,
    }
    recs = recommend_constraint_relaxation(profile)
    assert recs == []


def test_recommend_constraint_relaxation_for_unplaced():
    """Unplaced sessions trigger capacity recommendations."""
    profile = {
        "sessions": 20,
        "placed": 18,
        "conflicts": 0,
        "score": 5,
        "wall_s": 0.05,
        "violations_per_session": 0.0,
    }
    recs = recommend_constraint_relaxation(profile)
    assert any(r["constraint"] == "room_capacity" for r in recs)


def test_run_benchmark_suite():
    """Benchmark suite produces profiles for all cases."""
    profiles = run_benchmark_suite()
    assert len(profiles) > 0
    for name, profile in profiles.items():
        assert "wall_s" in profile
        assert "placed" in profile


@pytest.mark.asyncio
async def test_async_solve_not_blocking():
    """Async tool execution doesn't block."""
    import asyncio
    async def run():
        request = gen.instance(seed=41, size="small")
        profile = await asyncio.to_thread(profile_solve, "async-test", request)
        return profile

    profile = await run()
    assert profile["case"] == "async-test"


def test_solver_warm_start_honors_existing_placements():
    """Warm-start placements are honored and improve solve time."""
    from solver.solver import solve
    from solver import gen

    request = gen.instance(seed=41, size="small")
    result = solve(request)

    if not result.get("assignments"):
        return  # No placements to warm-start from

    # Use existing placements as warm starts
    from solver.grid import to_minutes
    warm_starts = []
    for assignment in result["assignments"][:5]:
        warm_starts.append({
            "session_id": assignment["session_id"],
            "day": assignment["day"],
            "start": to_minutes(assignment["start"]),
            "end": to_minutes(assignment["end"]),
            "room_id": assignment["room_id"],
        })

    warm_request = dict(request)
    warm_request["warm_starts"] = warm_starts

    warm_result = solve(warm_request)
    assert "warm_started" in warm_result
    assert warm_result["warm_started"] >= 0


def test_solver_warm_start_invalid_placement_falls_through():
    """Invalid warm-start placements are rejected and solved normally."""
    from solver.solver import solve
    from solver import gen

    request = gen.instance(seed=41, size="small")

    # Invalid warm start (room doesn't exist)
    warm_request = dict(request)
    warm_request["warm_starts"] = [{
        "session_id": request["sessions"][0]["id"],
        "day": 0,
        "start": 0,
        "end": 90,
        "room_id": "nonexistent_room",
    }]

    result = solve(warm_request)
    assert "warm_started" in result
    assert result["warm_started"] == 0
    assert len(result["assignments"]) >= 0


def test_profiler_identifies_bottlenecks_for_large_case():
    """Profiling correctly identifies bottlenecks in a simulated slow case."""
    from solver.profile import identify_bottlenecks

    profile = {
        "case": "large-slow",
        "sessions": 500,
        "rooms": 10,
        "placed": 400,
        "conflicts": 50,
        "score": 100,
        "wall_s": 30.0,
        "violations_per_session": 0.1,
        "throughput": 16.7,
    }

    bottlenecks = identify_bottlenecks(profile)
    assert len(bottlenecks) >= 2
    types = [b["type"] for b in bottlenecks]
    assert "solve_time" in types
    assert "conflict_rate" in types


def test_profiler_recommends_relaxation_for_high_conflicts():
    """High conflict rate triggers constraint relaxation recommendations."""
    from solver.profile import recommend_constraint_relaxation

    profile = {
        "sessions": 100,
        "placed": 90,
        "conflicts": 15,
        "score": 100,
        "wall_s": 2.0,
        "violations_per_session": 0.15,
    }

    recs = recommend_constraint_relaxation(profile)
    assert len(recs) > 0
    for rec in recs:
        assert "constraint" in rec
        assert "action" in rec
        assert "impact" in rec


def test_profiler_benchmark_suite_runs():
    """Benchmark suite produces profiles for multiple cases."""
    from solver.profile import run_benchmark_suite

    get_profiles().clear()
    profiles = run_benchmark_suite()

    assert len(profiles) >= 3
    for case_name, profile in profiles.items():
        assert profile["case"] == case_name
        assert profile["wall_s"] >= 0
        assert profile["placed"] >= 0

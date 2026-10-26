"""A2 S5b — Solver performance profiling tools.

Profiles solve time, constraint checks, and result quality for diagnostics
and optimization. Provides bottleneck detection and constraint relaxation
recommendations.
"""

from __future__ import annotations

import time
from typing import Dict, List
from collections import defaultdict


_PROFILES: Dict[str, Dict] = {}


def profile_solve(case_name: str, request: dict, solver_func=None) -> Dict:
    """Run a solve with profiling, returning timing and result metrics."""
    from solver.engine import solve_current

    if solver_func is None:
        solver_func = solve_current

    start = time.time()
    result = solver_func(request)
    elapsed = time.time() - start

    # Extract metrics
    profile = {
        "case": case_name,
        "sessions": len(request.get("sessions", [])),
        "rooms": len(request.get("rooms", [])),
        "placed": len(result.get("assignments", [])),
        "conflicts": len(result.get("conflicts", [])),
        "score": result.get("score", 0),
        "wall_s": round(elapsed, 3),
    }

    profile["violations_per_session"] = (
        profile["conflicts"] / profile["sessions"] if profile["sessions"] else 0
    )
    profile["throughput"] = (
        round(profile["sessions"] / elapsed, 1) if elapsed > 0 else float("inf")
    )

    _PROFILES[case_name] = profile
    return profile


def identify_bottlenecks(profile: Dict) -> List[Dict]:
    """Analyze a profile and return list of bottleneck flags."""
    bottlenecks = []

    if profile["wall_s"] > 10:
        bottlenecks.append({
            "type": "solve_time",
            "severity": "high",
            "message": f"Solve time {profile['wall_s']}s exceeds 10s threshold",
        })

    if profile["violations_per_session"] > 0:
        bottlenecks.append({
            "type": "conflict_rate",
            "severity": "high",
            "message": f"{profile['violations_per_session']:.2f} conflicts per session",
        })

    if profile["placed"] < profile["sessions"] * 0.95:
        bottlenecks.append({
            "type": "placement_rate",
            "severity": "medium",
            "message": f"Only {profile['placed']}/{profile['sessions']} sessions placed",
        })

    return bottlenecks


def recommend_constraint_relaxation(profile: Dict) -> List[Dict]:
    """Recommend which constraints to relax based on profile diagnostics."""
    recommendations = []

    # Check if room capacity is the blocker
    unplaced = profile["sessions"] - profile["placed"]
    if unplaced > 0 and profile["wall_s"] < 5:
        recommendations.append({
            "constraint": "room_capacity",
            "action": "Consider adding more rooms or enabling room sharing",
            "impact": "high",
            "confidence": 0.8,
        })

    # Check if windows_group is the blocker
    if profile["conflicts"] > profile["sessions"] * 0.1:
        recommendations.append({
            "constraint": "day_parity",
            "action": "Relax day constraints for sections with flexible schedules",
            "impact": "medium",
            "confidence": 0.6,
        })

    # Check if soft constraints dominate
    if profile["score"] > profile["sessions"] * 10 and profile["violations_per_session"] == 0:
        recommendations.append({
            "constraint": "soft_weight_distribution",
            "action": "Rebalance soft weights: reduce gap penalty or home_dept bias",
            "impact": "medium",
            "confidence": 0.7,
        })

    return recommendations


def get_profiles() -> Dict[str, Dict]:
    """Return all stored profiles."""
    return dict(_PROFILES)


def run_benchmark_suite() -> Dict:
    """Run the full benchmark suite and return combined profiles."""
    from solver import gen

    seeds = [41, 99, 1234, 555]
    sizes = ["small", "medium"]

    for seed in seeds:
        for size in sizes:
            case_name = f"gen-{size}-{seed}"
            request = gen.instance(seed=seed, size=size)
            profile_solve(case_name, request)

    # Also run sample cases
    from solver.samples import SAMPLES
    for name in SAMPLES:
        try:
            from solver.samples import load_request
            request = load_request(name)
            profile_solve(f"sample-{name}", request)
        except Exception:
            pass

    return get_profiles()


def get_constraint_analysis(solver_state) -> Dict:
    """Per-constraint diagnostics for one solve result.

    ``solver_state`` accepts either ``{"request": <request>, "result": <result>}``
    or a bare result dict. The counts are derived from the PUBLIC result and the
    same ``solver.score`` weights publication uses, so a number reported here can
    always be re-derived from what was stored — no hidden solver internals.

    Returns ``available: False`` with a note when no solve result was supplied;
    it never fabricates empty-but-authoritative diagnostics.
    """
    from solver.score import WEIGHTS, breakdown

    analysis = {
        "available": False,
        "hard_violations_by_type": {},
        "soft_cost_by_type": {},
        "constraint_evaluation_counts": {},
        "notes": [],
    }
    state = solver_state if isinstance(solver_state, dict) else {}
    result = state.get("result") if isinstance(state.get("result"), dict) else None
    request = state.get("request") if isinstance(state.get("request"), dict) else None
    if result is None and isinstance(state.get("conflicts"), list):
        result = state  # bare result
    if result is None:
        analysis["notes"].append("no solve result supplied; diagnostics unavailable")
        return analysis

    hard = defaultdict(int)
    for conflict in result.get("conflicts") or []:
        code = str(conflict.get("code") or "unknown")
        hard[code] += 1
    analysis["hard_violations_by_type"] = dict(sorted(hard.items()))

    assignments = result.get("assignments") or []
    counts = {
        "assignments": len(assignments),
        "conflicts": sum(hard.values()),
        "sessions": len(request.get("sessions", [])) if request else None,
        "rooms": len(request.get("rooms", [])) if request else None,
    }
    analysis["constraint_evaluation_counts"] = {
        key: value for key, value in counts.items() if value is not None
    }

    if request is None:
        analysis["notes"].append(
            "no request supplied; soft costs cannot be derived from the result alone"
        )
        analysis["available"] = True
        return analysis

    try:
        components = breakdown(request, result)
    except Exception as exc:  # noqa: BLE001 — diagnostics must not fail the solve
        analysis["notes"].append(f"soft cost unavailable: {type(exc).__name__}")
        analysis["available"] = True
        return analysis

    analysis["soft_cost_by_type"] = {
        name: components.get(name, 0) * weight
        for name, weight in WEIGHTS.items()
        if name != "unplaced_session"
    }
    analysis["hard_cost_by_type"] = {
        "unplaced_session": components.get("unplaced_session", 0)
        * WEIGHTS["unplaced_session"],
    }
    analysis["score"] = components.get("penalty", 0)
    analysis["available"] = True
    return analysis

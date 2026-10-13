"""A2 S5c verify — multi-objective Pareto frontier."""

import pytest
from solver import gen, solver


def test_solve_pareto_runs_multiple_profiles():
    from solver import soft
    original = soft.home_weight()
    try:
        request = gen.instance(seed=41, size="small")
        profiles = [{"home_strength": 0.0}, {"home_strength": 4.0}]
        result = solver.solve_pareto(request, weight_profiles=profiles)

        assert len(result["solutions"]) == 2
        assert len(result["pareto_front"]) >= 1
        assert len(result["pareto_front"]) + len(result["dominated"]) == 2
    finally:
        soft.set_home_strength(original)


def test_solve_pareto_default_profiles():
    request = gen.instance(seed=42, size="small")
    result = solver.solve_pareto(request)

    assert len(result["solutions"]) == 5
    for sol in result["solutions"]:
        assert "weights" in sol
        assert "score" in sol
        assert "conflicts" in sol
        assert "placed" in sol


def test_solve_pareto_dominance():
    from solver import soft
    original = soft.home_weight()
    try:
        request = gen.instance(seed=43, size="small")
        # Use identical profiles to get identical results, then all are non-dominated
        profiles = [{"home_strength": 1.0}, {"home_strength": 1.0}]
        result = solver.solve_pareto(request, weight_profiles=profiles)

        assert len(result["solutions"]) == 2
        # Identical solutions: neither dominates the other
        assert len(result["dominated"]) == 0
        assert len(result["pareto_front"]) == 2
    finally:
        soft.set_home_strength(original)


def test_solve_pareto_restores_weights():
    from solver import soft
    original = soft.home_weight()
    request = gen.instance(seed=44, size="small")
    solver.solve_pareto(request, weight_profiles=[{"home_strength": 3.9}])
    assert soft.home_weight() == original


def test_solve_pareto_empty_profiles():
    request = gen.instance(seed=45, size="small")
    result = solver.solve_pareto(request, weight_profiles=[])

    assert result["solutions"] == []
    assert result["pareto_front"] == []
    assert result["dominated"] == []

"""A2 P25 — home-preference strength knob: sharing without hard blocks."""

from __future__ import annotations

import pytest

from solver.fixtures import assignments_of, room, run, session
from solver.soft import HOME_MISMATCH, home_cost, home_weight, set_home_strength
from solver.solver import solve

@pytest.fixture(autouse=True)
def _restore_home_strength():
    before = home_weight()
    try:
        yield
    finally:
        set_home_strength(before)

def _req():
    return {
        "sessions": [session("s1", dept="CSE", combined_strength=60)],
        "rooms": [
            room("tiny-home", capacity=20, home_dept="CSE"),  # capacity-forced out, any strength
            room("foreign", home_dept="MECH"),
            room("home", home_dept="CSE"),
        ],
        "change_requests": [],
    }

def test_default_one_and_byte_identical():
    assert home_weight() == 1.0
    baseline = solve(_req())
    set_home_strength(1.0)
    assert solve(_req()) == baseline

def test_zero_shares_capacity_forced_room_stays_empty():
    req = _req()
    assert home_cost(req["sessions"][0], req["rooms"][1]) == HOME_MISMATCH
    assert solve(req)["assignments"][0]["room_id"] == "home"  # 1.0 prefers home
    set_home_strength(0.0)
    result = solve(req)
    assert result["assignments"][0]["room_id"] == "foreign"  # shared: order decides
    assert result["conflicts"] == []

def test_invalid_strength_raises_and_never_mutates():
    for bad in (-1.0, 4.1, "1.0", None, True):
        with pytest.raises(ValueError):
            set_home_strength(bad)
    assert home_weight() == 1.0

def test_strong_bias_scales_but_never_blocks():
    set_home_strength(4.0)
    assert home_cost({"dept": "CSE"}, {"home_dept": "MECH"}) == 4 * HOME_MISMATCH
    result, _ = run([session("lonely", dept="MECH")], [room("foreign", home_dept="ECE")])
    assert result["conflicts"] == [] and assignments_of(result)["lonely"]["room_id"] == "foreign"

def test_cpsat_mirror_sees_same_factor():
    from solver.cpsat_engine import solve_feasibility
    assert solve_feasibility(_req())["assignments"][0]["room_id"] == "home"
    set_home_strength(0.0)
    zero = solve_feasibility(_req())
    assert zero["assignments"][0]["room_id"] == "foreign" and zero["conflicts"] == []

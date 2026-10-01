"""P26 — versioned runtime soft weights: profile -> solve seam."""
from __future__ import annotations

import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.management import call_command  # noqa: E402

import solver.engine as engine_mod  # noqa: E402
from scheduler.assignments_api import (  # noqa: E402
    resolve_home_strength,
    solve_and_store,
    solver_request_from_db,
)
from scheduler.models_assignments import Assignment  # noqa: E402
from scheduler.models_version import DEFAULT_WEIGHTS, TimetableVersion  # noqa: E402
from solver.engine import solve_current  # noqa: E402
from solver.fixtures import room, session  # noqa: E402
from solver.soft import home_weight, set_home_strength  # noqa: E402

SEM = "P26-TEST"


@pytest.fixture(scope="module")
def seeded():
    call_command("migrate", verbosity=0)
    call_command("seed_mock")
    yield
    TimetableVersion.objects.filter(semester=SEM).delete()


@pytest.fixture(autouse=True)
def _pinned_strength():
    assert home_weight() == 1.0  # no leak from the previous test
    try:
        yield
    finally:
        set_home_strength(1.0)


def _mk(weights):
    return TimetableVersion.objects.create(semester=SEM, department="CSE", state="draft", weights=weights)


def _rows(version):
    return sorted((a.session_id, a.day, a.start, a.end, a.room_id)
                  for a in Assignment.objects.filter(version=version))


def _public_key(rows):
    return sorted((r["session_id"], r["day"], r["start"], r["end"], r["room_id"]) for r in rows)


def _pooled_req():
    # P25 shape where strengths genuinely differ: 1.0 prefers home, 0.0 pools.
    return {"sessions": [session("s1", dept="CSE", combined_strength=60)],
            "rooms": [room("tiny-home", capacity=20, home_dept="CSE"),
                      room("foreign", home_dept="MECH"), room("home", home_dept="CSE")],
            "change_requests": []}


def test_none_weights_solve_as_today(seeded):
    assert DEFAULT_WEIGHTS == {"home_strength": 1.0} and home_weight() == 1.0
    version = _mk(None)
    placed, conflicts = solve_and_store(version)
    expected = solve_current(solver_request_from_db())
    assert _rows(version) == _public_key(expected["assignments"])
    assert (placed, conflicts) == (len(expected["assignments"]), len(expected["conflicts"]))


def test_zero_strength_solves_pooled(seeded):
    seen = {}
    real_solve = engine_mod.solve

    def spy(request):
        seen["strength"] = home_weight()
        return real_solve(request)

    engine_mod.solve = spy
    try:
        version = _mk({"home_strength": 0.0})
        assert resolve_home_strength(version) == 0.0
        solve_and_store(version)
    finally:
        engine_mod.solve = real_solve
    assert seen["strength"] == 0.0  # profile reached the single solve call
    assert home_weight() == 1.0  # no leak from solve_and_store
    assert solve_current(_pooled_req())["assignments"][0]["room_id"] == "home"  # default prefers home
    set_home_strength(resolve_home_strength(version))
    assert engine_mod.solve(_pooled_req())["assignments"][0]["room_id"] == "foreign"  # 0.0 pools


@pytest.mark.parametrize("bad", [{"home_strength": b} for b in (-1.0, 4.1, "1.0", True, None)]
                         + ["junk", [1.0], {}, {"other": 2.0}])
def test_invalid_profile_falls_back_without_raising(seeded, bad):
    assert resolve_home_strength(TimetableVersion(semester=SEM, department="CSE", weights=bad)) == 1.0
    solve_and_store(_mk(bad))  # stored rows == default solve, global untouched (autouse fixture)

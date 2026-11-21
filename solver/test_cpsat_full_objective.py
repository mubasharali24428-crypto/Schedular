"""Phase 8.2 — the CP-SAT objective mirrors every soft term, not only home_cost.

Default posture unchanged: without SCHED_CPSAT_FULL_OBJECTIVE the model is the
frozen E2 home-only objective. Each test below constructs a scenario where the
home-only tiebreaks pick one placement and the mirrored soft term picks the
other, so the flip is deterministic proof that the term is live.
"""
from __future__ import annotations

import os

import pytest

from solver import soft
from solver.cpsat_engine import solve_feasibility
from solver.samples import SAMPLES, load_request

DAY = 0


def _session(sid, *, teacher=None, strength=10, duration=60, sections=None, dept="d1", **extra):
    session = {"id": sid, "course": f"c-{sid}", "duration_min": duration, "is_merged": False,
               "section_ids": sections if sections is not None else [f"sec-{sid}"],
               "combined_strength": strength, "dept": dept}
    if teacher:
        session["teacher_id"] = teacher
    session.update(extra)
    return session


def _room(rid, *, capacity=40, home="d1", windows=None):
    return {"id": rid, "capacity": capacity, "type": "theory", "home_dept": home,
            "windows": windows or []}


@pytest.fixture(autouse=True)
def _clean_weights():
    yield
    soft.reset_weights()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv("SCHED_CPSAT_FULL_OBJECTIVE", raising=False)
    yield


def _room_of(result, session_id):
    return next(row["room_id"] for row in result["assignments"] if row["session_id"] == session_id)


def _start_of(result, session_id):
    return next(row["start"] for row in result["assignments"] if row["session_id"] == session_id)


def _day_of(result, session_id):
    return next(row["day"] for row in result["assignments"] if row["session_id"] == session_id)


def test_flag_off_keeps_the_frozen_objective():
    """Without the env var the E2 path runs — and it is deterministic."""
    request = {"sessions": [_session("s1", teacher="t1")], "rooms": [_room("r1")]}
    first = solve_feasibility(request)
    second = solve_feasibility(request)
    assert first["assignments"] == second["assignments"]
    assert len(first["assignments"]) == 1


def test_waste_pulls_toward_the_right_sized_room(monkeypatch):
    """Big home room (home 0, waste 9 units) vs small foreign room (home 5,
    waste 1): home-only picks the big room; waste at 4.0 (36 vs 9) flips it."""
    request = {"sessions": [_session("s1", teacher="t1")],
               "rooms": [_room("r_big", capacity=100, home="d1"),
                         _room("r_small", capacity=20, home="d2")]}
    home_only = solve_feasibility(request)
    assert _room_of(home_only, "s1") == "r_big"

    soft.set_weights({"waste_strength": 4.0})
    monkeypatch.setenv("SCHED_CPSAT_FULL_OBJECTIVE", "1")
    full = solve_feasibility(request)
    assert _room_of(full, "s1") == "r_small"


def test_avoided_window_pulls_the_start_later(monkeypatch):
    """Avoid 08:00-10:00: home-only takes the earlier start (tiebreak), the
    full objective pays AVOID_SLOT for two slots and moves to 10:00."""
    request = {"sessions": [_session("s1", teacher="t1",
                                     avoid=[{"day": DAY, "start": 8 * 60, "end": 10 * 60}])],
               "rooms": [_room("r1")]}
    home_only = solve_feasibility(request)
    assert _start_of(home_only, "s1") == "08:00"

    monkeypatch.setenv("SCHED_CPSAT_FULL_OBJECTIVE", "1")
    full = solve_feasibility(request)
    assert _start_of(full, "s1") == "10:00"


def test_daily_cap_spreads_the_teacher_across_days(monkeypatch):
    """Two 120-minute blocks for one teacher: home-only stacks them on Monday
    (day tiebreak); a 120-minute cap makes the stack cost 4 overrun slots."""
    request = {"sessions": [_session("s1", teacher="t1", duration=120),
                            _session("s2", teacher="t1", duration=120)],
               "rooms": [_room("r1")]}
    home_only = solve_feasibility(request)
    assert {_day_of(home_only, "s1"), _day_of(home_only, "s2")} == {DAY}

    soft.set_weights({"teacher_daily_cap_min": 120})
    monkeypatch.setenv("SCHED_CPSAT_FULL_OBJECTIVE", "1")
    full = solve_feasibility(request)
    assert {_day_of(full, "s1"), _day_of(full, "s2")} == {DAY, DAY + 1}


def test_gap_pulls_the_block_next_to_its_neighbour(monkeypatch):
    """Teacher has a fixed 08:00-09:00 block in r1. B fits r1 only at 14:00
    (home room) and r2 from 10:00. Home-only takes the home room and eats a
    10-slot gap; the gap term (2/slot) makes the adjacent foreign room cheaper."""
    request = {
        "sessions": [_session("s1", teacher="t1", dept="d1")],
        "rooms": [_room("r1", home="d1",
                        windows=[{"days": [DAY], "start": "08:00", "end": "09:00", "applies_to": "g"},
                                 {"days": [DAY], "start": "14:00", "end": "15:00", "applies_to": "g"}]),
                  _room("r2", home="d2",
                        windows=[{"days": [DAY], "start": "10:00", "end": "18:00", "applies_to": "g"}])],
        "fixed_assignments": [{"day": DAY, "start": 8 * 60, "end": 9 * 60, "room_id": "r1",
                               "teacher_id": "t1", "section_ids": ["sec-fixed"]}],
    }
    home_only = solve_feasibility(request)
    assert _room_of(home_only, "s1") == "r1"

    monkeypatch.setenv("SCHED_CPSAT_FULL_OBJECTIVE", "1")
    full = solve_feasibility(request)
    assert _room_of(full, "s1") == "r2"
    assert _start_of(full, "s1") == "10:00"


def test_room_change_keeps_the_teacher_in_one_room(monkeypatch):
    """Fixed 08:00-09:00 in r1; B at 09:00 fits r1 (foreign, home 5) and r2
    (home room). Home-only picks r2; room-moves at 4.0 (5*4=20 > 5) keeps r1."""
    request = {
        "sessions": [_session("s1", teacher="t1", dept="d1")],
        "rooms": [_room("r1", home="d2", windows=[{"days": [DAY], "start": "08:00", "end": "10:00", "applies_to": "g"}]),
                  _room("r2", home="d1", windows=[{"days": [DAY], "start": "08:00", "end": "10:00", "applies_to": "g"}])],
        "fixed_assignments": [{"day": DAY, "start": 8 * 60, "end": 9 * 60, "room_id": "r1",
                               "teacher_id": "t1", "section_ids": ["sec-fixed"]}],
    }
    home_only = solve_feasibility(request)
    assert _room_of(home_only, "s1") == "r2"

    soft.set_weights({"room_moves_strength": 4.0})
    monkeypatch.setenv("SCHED_CPSAT_FULL_OBJECTIVE", "1")
    full = solve_feasibility(request)
    assert _room_of(full, "s1") == "r1"


def test_buffer_pushes_the_start_past_the_gap(monkeypatch):
    """Fixed 08:00-09:00; B can start 09:00 (gap 0) or 09:30 (gap 30). A 30
    -minute buffer makes the touching start cost BUFFER_PENALTY; the start
    tiebreak loses to it."""
    request = {
        "sessions": [_session("s1", teacher="t1", dept="d1")],
        "rooms": [_room("r1", home="d1",
                        windows=[{"days": [DAY], "start": "08:00", "end": "18:00", "applies_to": "g"}])],
        "fixed_assignments": [{"day": DAY, "start": 8 * 60, "end": 9 * 60, "room_id": "r1",
                               "teacher_id": "t1", "section_ids": ["sec-fixed"]}],
    }
    home_only = solve_feasibility(request)
    assert _start_of(home_only, "s1") == "09:00"

    soft.set_weights({"teacher_buffer_min": 30})
    monkeypatch.setenv("SCHED_CPSAT_FULL_OBJECTIVE", "1")
    full = solve_feasibility(request)
    assert _start_of(full, "s1") == "09:30"


def test_full_objective_is_deterministic_and_hard_parity_holds():
    """The bigger objective must not weaken the hard model: on every small
    sample, placed/conflicts match the home-only run, and two full runs are
    byte-identical (1 worker + seed)."""
    small = [name for name in SAMPLES if name != "cse-dept"]
    for name in small:
        request = load_request(name)
        home_only = solve_feasibility(request)
        monkey = os.environ
        monkey["SCHED_CPSAT_FULL_OBJECTIVE"] = "1"
        try:
            first = solve_feasibility(request)
            second = solve_feasibility(request)
        finally:
            monkey.pop("SCHED_CPSAT_FULL_OBJECTIVE", None)
        assert len(first["assignments"]) == len(home_only["assignments"]), name
        assert len(first["conflicts"]) == len(home_only["conflicts"]), name
        assert first["assignments"] == second["assignments"], name

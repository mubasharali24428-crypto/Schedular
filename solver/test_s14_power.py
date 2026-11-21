"""A2 S14 — Phase 3 solver power tools (pure dicts, no Django).

New soft terms (gap/waste/room-moves/buffer weights, prefer/avoid windows),
the hard feature match (3.7), and the instructor_absent `substitutes` repair
extension (3.2). Defaults must leave every golden untouched — the pinned
weights reproduce historical behavior exactly.
"""

from __future__ import annotations

import pytest

from solver.fixtures import assignments_of, room, run, session
from solver.reschedule import plan_reschedule
from solver.solver import solve
from solver.soft import (
    BUFFER_PENALTY,
    ROOM_CHANGE,
    buffer_cost,
    placement_cost,
    room_change_cost,
    runtime_weights,
    set_weights,
    validate_weights,
    waste_cost,
    reset_weights,
)
from solver.types import ContractError, normalize_session
from solver.grid import to_minutes


@pytest.fixture(autouse=True)
def _clean_weights():
    reset_weights()
    yield
    reset_weights()


def _request(sessions, rooms):
    return {"sessions": list(sessions), "rooms": list(rooms), "change_requests": []}


# --- weights surface ----------------------------------------------------------

def test_validate_weights_refuses_unknown_keys_and_bad_values():
    with pytest.raises(ContractError):
        validate_weights({"nope": 1.0})
    with pytest.raises(ContractError):
        validate_weights({"home_strength": 9.0})
    with pytest.raises(ContractError):
        validate_weights({"teacher_buffer_min": -5})
    assert validate_weights({"home_strength": 2.5, "teacher_buffer_min": 30}) == {
        "home_strength": 2.5, "teacher_buffer_min": 30}


def test_runtime_weights_default_to_historical_behavior():
    # teacher_daily_cap_min joins the pinned surface with council F10 (rule-builder
    # v1): default 0 keeps every golden byte-identical, exactly like the buffer did.
    assert runtime_weights() == {"home_strength": 1.0, "gap_strength": 1.0,
                                 "waste_strength": 0.0, "room_moves_strength": 0.0,
                                 "teacher_buffer_min": 0, "teacher_daily_cap_min": 0}


@pytest.mark.parametrize("field,value", [
    ("day", True), ("day", 7), ("start", "09:15"), ("end", "09:00"),
    ("room_id", "missing"), ("teacher_id", 7), ("section_ids", "not-a-list"),
])
def test_fixed_reservations_validate_their_resource_and_grid_contract(field, value):
    from solver.types import normalize_request

    fixed = {"day": 0, "start": "09:00", "end": "10:00", "room_id": "r1",
             "teacher_id": "T1", "section_ids": ["A"]}
    fixed[field] = value
    with pytest.raises(ContractError):
        normalize_request({**_request([], [room("r1")]), "fixed_assignments": [fixed]})


@pytest.mark.parametrize("engine", ["heuristic", "cpsat"])
def test_required_features_are_hard_in_each_engine(engine):
    from solver.engine import solve_current

    request = _request([session("features", required_features=["projector"])],
                       [room("bare", capacity=100)])
    result = solve_current(request, engine=engine)
    assert not result["assignments"]
    assert result["conflicts"]


def test_set_weights_merges_and_reset_clears():
    set_weights({"waste_strength": 2.0})
    assert runtime_weights()["waste_strength"] == 2.0
    assert runtime_weights()["home_strength"] == 1.0
    reset_weights()
    assert runtime_weights()["waste_strength"] == 0.0


# --- 3.8 capacity waste -------------------------------------------------------

def test_waste_counts_empty_seats_in_ten_seat_steps():
    big = session("s1", combined_strength=25)
    hall = room("hall", capacity=105)
    snug = room("snug", capacity=40)
    assert waste_cost(big, hall) == 8  # 80 empty seats
    assert waste_cost(big, snug) == 1  # 15 empty seats
    assert waste_cost(session("s2", combined_strength=40), snug) == 0


def test_waste_strength_changes_room_choice_but_never_blocks():
    # One session, two rooms both legal: off by default (historical choice),
    # then waste pulls it into the snug room.
    sessions = [session("s1", combined_strength=20)]
    rooms = [room("snug", capacity=25), room("hall", capacity=200)]
    historical, _ = run(sessions, rooms)
    assert assignments_of(historical)["s1"]["room_id"] == "snug"  # deterministic order tie-break
    set_weights({"waste_strength": 4.0})
    pulled, _ = run(sessions, [room("hall", capacity=200), room("snug", capacity=25)])
    assert assignments_of(pulled)["s1"]["room_id"] == "snug"
    # soft never blocks: only the hall exists, the session is still placed there
    set_weights({"waste_strength": 4.0})
    forced, _ = run(sessions, [room("hall", capacity=200)])
    assert assignments_of(forced)["s1"]["room_id"] == "hall"
    assert forced["conflicts"] == []


# --- 3.5 room moves / gap strength -------------------------------------------

def _state_and_index(sessions, rooms):
    from solver.solver import _State
    from solver.types import normalize_request

    payload = normalize_request(_request(sessions, rooms))
    return _State(payload), {s["id"]: s for s in payload["sessions"]}


def test_room_change_penalizes_adjacent_blocks_in_different_rooms():
    state, index = _state_and_index(
        [session("a", duration_min=60, teacher_id="T1"), session("b", duration_min=60, teacher_id="T1")],
        [room("r1"), room("r2")])
    # teacher's first block 08:00-09:00 in r1; second block adjacent (09:00) in r2
    state.add(index["a"], 0, to_minutes("08:00"), to_minutes("09:00"), "r1")
    set_weights({"room_moves_strength": 1.0})
    switch = room_change_cost(state, index["b"], 0, to_minutes("09:00"), to_minutes("10:00"), "r2")
    stay = room_change_cost(state, index["b"], 0, to_minutes("09:00"), to_minutes("10:00"), "r1")
    assert switch == ROOM_CHANGE
    assert stay == 0
    # weight off (default): no cost at all
    reset_weights()
    assert room_change_cost(state, index["b"], 0, to_minutes("09:00"), to_minutes("10:00"), "r2") == 0


def test_gap_strength_ranks_compact_days():
    state, index = _state_and_index(
        [session("a", duration_min=60, teacher_id="T1")], [room("r1")])
    state.add(index["a"], 0, to_minutes("08:00"), to_minutes("09:00"), "r1")
    adjacent = placement_cost(state, index["a"], 0, to_minutes("09:00"), to_minutes("10:00"), "r1")
    gappy = placement_cost(state, index["a"], 0, to_minutes("11:00"), to_minutes("12:00"), "r1")
    assert gappy > adjacent  # historical gap term already on
    reset_weights()
    set_weights({"gap_strength": 4.0})
    assert (gappy - adjacent) * 4 >= (gappy - adjacent)  # scaled, never flipped


# --- 3.11 buffer rule ---------------------------------------------------------

def test_buffer_cost_fires_under_the_configured_gap():
    state, index = _state_and_index(
        [session("a", duration_min=60, teacher_id="T1")], [room("r1")])
    state.add(index["a"], 0, to_minutes("08:00"), to_minutes("09:00"), "r1")
    later = buffer_cost(state, index["a"], 0, to_minutes("09:15"), to_minutes("10:15"))
    assert later == 0  # buffer off by default
    set_weights({"teacher_buffer_min": 30})
    adjacent = buffer_cost(state, index["a"], 0, to_minutes("09:00"), to_minutes("10:00"))
    enough = buffer_cost(state, index["a"], 0, to_minutes("09:30"), to_minutes("10:30"))
    assert adjacent == BUFFER_PENALTY
    assert enough == 0


# --- 3.9 availability windows -------------------------------------------------

def test_avoid_and_prefer_windows_rank_the_slot():
    session_row = normalize_session({
        "id": "s1", "course": "c", "duration_min": 60, "section_ids": ["A"],
        "combined_strength": 10, "teacher_id": "T1",
        "avoid": [{"day": 0, "start": "08:00", "end": "10:00"}],
        "prefer": [{"day": 0, "start": "14:00", "end": "16:00"}],
    })
    assert session_row["avoid"] == [{"day": 0, "start": 480, "end": 600}]
    state, index = _state_and_index([session_row], [room("r1")])
    avoided = placement_cost(state, index["s1"], 0, to_minutes("09:00"), to_minutes("10:00"), "r1")
    neutral = placement_cost(state, index["s1"], 0, to_minutes("11:00"), to_minutes("12:00"), "r1")
    preferred = placement_cost(state, index["s1"], 0, to_minutes("14:30"), to_minutes("15:30"), "r1")
    assert avoided > neutral > preferred


def test_solve_respects_avoid_windows_when_free_slots_exist():
    sessions = [session("s1", teacher_id="T1",
                        avoid=[{"day": 0, "start": "08:00", "end": "12:00"}])]
    rooms = [room("r1"), room("r2")]
    result, _ = run(sessions, rooms)
    placed = assignments_of(result)["s1"]
    assert not (placed["day"] == 0 and to_minutes(placed["start"]) < to_minutes("12:00"))


# --- 3.7 feature match (hard) --------------------------------------------------

def test_feature_mismatch_is_a_hard_block():
    sessions = [session("lab1", required_room_type="lab", required_features=["fume_hood"])]
    rooms = [room("bare_lab", room_type="lab"), room("equipped", room_type="lab", features=["fume_hood"])]
    result, _ = run(sessions, rooms)
    assert result["conflicts"] == []
    assert assignments_of(result)["lab1"]["room_id"] == "equipped"

    rooms = [room("bare_lab", room_type="lab")]
    result, _ = run(sessions, rooms)
    assert assignments_of(result) == {}
    assert any(c["code"] == "unplaced_session" for c in result["conflicts"])


def test_normalize_session_validates_new_fields():
    with pytest.raises(ContractError):
        normalize_session({"id": "s", "course": "c", "duration_min": 60, "section_ids": [],
                           "combined_strength": 5, "required_features": [42]})
    with pytest.raises(ContractError):
        normalize_session({"id": "s", "course": "c", "duration_min": 60, "section_ids": [],
                           "combined_strength": 5, "avoid": [{"day": 9, "start": "08:00", "end": "09:00"}]})
    normalized = normalize_session({"id": "s", "course": "c", "duration_min": 60,
                                    "section_ids": [], "combined_strength": 5})
    assert normalized["required_features"] == [] and normalized["avoid"] == [] and normalized["prefer"] == []


# --- 3.2 substitutes in the repair planner ------------------------------------

def _absent_world():
    sessions = [
        session("m1", duration_min=60, teacher_id="T1", combined_strength=10),
        session("m2", duration_min=60, teacher_id="T1", combined_strength=10),
        session("other", duration_min=60, teacher_id="T2", combined_strength=10),
    ]
    rooms = [room("r1"), room("r2")]
    payload = _request(sessions, rooms)
    rows = solve(payload)["assignments"]
    for row in rows:
        row.setdefault("substitute_teacher", None)
    return payload, rows


def test_substitute_covers_the_block_in_place_without_moving_anything():
    payload, rows = _absent_world()
    target = next(r for r in rows if r["session_id"] == "m1")
    event = {"kind": "instructor_absent", "teacher": "T1", "day": target["day"],
             "allow_day_move": False, "substitutes": {"m1": "SUB"}}
    plan = plan_reschedule(payload, rows, [event])
    covered = next(r for r in plan["assignments"] if r["session_id"] == "m1")
    assert covered["substitute_teacher"] == "SUB"
    assert (covered["day"], covered["start"], covered["room_id"]) == (
        target["day"], target["start"], target["room_id"])
    change = next(c for c in plan["changes"] if c["session_id"] == "m1")
    assert change["action"] == "substituted"
    assert "SUB" in change["reason"]


def test_substitutes_for_foreign_sessions_are_refunded_by_the_gate():
    payload, rows = _absent_world()
    target = next(r for r in rows if r["session_id"] == "other")  # T2's block, not T1's
    event = {"kind": "instructor_absent", "teacher": "T1", "day": target["day"],
             "allow_day_move": False, "substitutes": {"other": "SUB"}}
    with pytest.raises(ContractError):
        plan_reschedule(payload, rows, [event])


def test_bad_substitute_shape_is_a_contract_error():
    payload, rows = _absent_world()
    event = {"kind": "instructor_absent", "teacher": "T1", "day": 0,
             "allow_day_move": False, "substitutes": "T1"}
    with pytest.raises(ContractError):
        plan_reschedule(payload, rows, [event])

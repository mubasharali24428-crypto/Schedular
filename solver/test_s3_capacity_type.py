"""A2 S3 verify — hard capacity + room type. Run: pytest solver/"""

from __future__ import annotations

from solver.fixtures import assignments_of, room, run, session
from solver.types import ContractError

import pytest


def test_capacity_boundary_is_inclusive():
    sessions = [session("s1", combined_strength=80)]
    result, _ = run(sessions, [room("exact", capacity=80), room("small", capacity=79)])
    assert result["conflicts"] == []
    assert assignments_of(result)["s1"]["room_id"] == "exact"


def test_oversized_group_is_never_crammed_into_a_small_room():
    sessions = [session("s1", combined_strength=120)]
    result, _ = run(sessions, [room("small", capacity=80), room("big", capacity=120)])
    assert assignments_of(result)["s1"]["room_id"] == "big"
    result, _ = run(sessions, [room("small", capacity=80)])
    assert result["assignments"] == []
    assert "capacity_exceeded" in result["conflicts"][0]["detail"]


def test_lab_session_needs_a_lab_room():
    sessions = [session("lab1", required_room_type="lab")]
    result, _ = run(sessions, [room("th1", room_type="theory")])
    assert result["assignments"] == []
    assert "room_type_mismatch" in result["conflicts"][0]["detail"]

    result, _ = run(sessions, [room("th1", room_type="theory"), room("lab1", room_type="lab")])
    assert assignments_of(result)["lab1"]["room_id"] == "lab1"


def test_session_without_required_type_takes_any_room():
    result, _ = run([session("s1")], [room("lab9", room_type="lab")])
    assert assignments_of(result)["s1"]["room_id"] == "lab9"


def test_bad_required_room_type_is_contract_drift():
    with pytest.raises(ContractError):
        run([session("s1", required_room_type="studio")], [room("r1")])

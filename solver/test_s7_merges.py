"""A2 S7 verify — merges: opt-in only, +10% buffer, never split. Run: pytest solver/"""

from __future__ import annotations

import pytest

from solver.fixtures import assignments_of, room, run, session
from solver.solver import capacity_needed
from solver.types import CAPACITY_BUFFER, ContractError


def test_merge_buffer_is_applied_only_when_opted_in():
    plain = session("plain", combined_strength=100)
    merged = session("merged", combined_strength=100, is_merged=True)
    assert capacity_needed(plain) == 100 and capacity_needed(merged) == 110
    assert capacity_needed(session("m2", combined_strength=30, is_merged=True)) == 33
    assert capacity_needed(session("m3", combined_strength=101, is_merged=True)) == 112
    assert CAPACITY_BUFFER == 0.10


def test_merged_session_is_not_crammed_into_an_exact_size_room():
    result, _ = run([session("m1", combined_strength=100, is_merged=True)], [room("exact", capacity=100)])
    assert result["assignments"] == []
    assert "capacity_exceeded" in result["conflicts"][0]["detail"]

    result, _ = run(
        [session("m1", combined_strength=100, is_merged=True)],
        [room("exact", capacity=100), room("roomy", capacity=110)],
    )
    assert assignments_of(result)["m1"]["room_id"] == "roomy"


def test_default_is_off_so_plain_sessions_keep_exact_capacity():
    result, _ = run([session("s1", combined_strength=100)], [room("exact", capacity=100)])
    assert assignments_of(result)["s1"]["room_id"] == "exact"


def test_merged_group_gets_first_pick_of_the_week():
    sessions = [
        session("big-plain", combined_strength=120),
        session("small-merge", combined_strength=30, section_ids=("B",), is_merged=True),
    ]
    result, _ = run(sessions, [room("r1", capacity=150)])
    placed = assignments_of(result)
    assert (placed["small-merge"]["day"], placed["small-merge"]["start"]) == (0, "08:00")
    assert placed["big-plain"]["start"] == "09:30"  # packed right after the merged block


def test_merged_session_cannot_be_split():
    with pytest.raises(ContractError):
        run(
            [session("m1", duration_min=180, is_merged=True, parts=[{"duration_min": 120}, {"duration_min": 60}])],
            [room("r1", capacity=200)],
        )

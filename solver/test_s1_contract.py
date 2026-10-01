"""A2 S1 local verify — frozen shapes, defaults and drift rejection. Run: pytest solver/"""

from __future__ import annotations

import pathlib
import re

import pytest

from solver import solve
from solver.types import (
    CAPACITY_BUFFER,
    ContractError,
    MAX_DURATION_MIN,
    MIN_DURATION_MIN,
    normalize_room,
    normalize_session,
)

SESSION = {
    "id": "s1",
    "course": "CS101",
    "duration_min": 90,
    "section_ids": ["A"],
    "combined_strength": 60,
}
ROOM = {"id": "r1", "capacity": 70, "type": "theory", "home_dept": "CSE"}


def test_result_shape_is_frozen_three_keys():
    result = solve({"sessions": [SESSION], "rooms": [ROOM]})
    assert set(result) == {"assignments", "conflicts", "score"}
    assert result["score"] == 0
    # S2 onward really places: one session, one room, one assignment.
    assert len(result["assignments"]) == 1
    assert result["conflicts"] == []


def test_unplaceable_session_is_reported_not_silently_dropped():
    result = solve({"sessions": [SESSION]})
    assert result["assignments"] == []
    assert [c["code"] for c in result["conflicts"]] == ["unplaced_session"]


def test_merge_defaults_off_and_duration_bounds():
    assert normalize_session(SESSION)["is_merged"] is False
    assert normalize_session({**SESSION, "duration_min": MIN_DURATION_MIN})
    assert normalize_session({**SESSION, "duration_min": MAX_DURATION_MIN})
    for bad in (MIN_DURATION_MIN - 1, MAX_DURATION_MIN + 1, "90", None):
        with pytest.raises(ContractError):
            normalize_session({**SESSION, "duration_min": bad})


def test_room_never_prefills_windows():
    room = normalize_room(ROOM)
    assert room["windows"] == [] and room["erp_id"] is None
    with pytest.raises(ContractError):
        normalize_room({**ROOM, "type": "studio"})


def test_window_shape_and_day_encoding():
    room = normalize_room(
        {**ROOM, "type": "lab", "windows": [{"days": ["mon", 4], "start": "11:00", "end": "14:00", "applies_to": "MOCK:freshers"}]}
    )
    assert room["windows"][0]["days"] == [0, 4]
    for bad in (
        {"days": [], "start": "11:00", "end": "14:00", "applies_to": "x"},
        {"days": [0], "start": "14:00", "end": "11:00", "applies_to": "x"},
        {"days": [7], "start": "11:00", "end": "14:00", "applies_to": "x"},
        {"days": [0], "start": "25:00", "end": "14:00", "applies_to": "x"},
    ):
        with pytest.raises(ContractError):
            normalize_room({**ROOM, "windows": [bad]})


def test_request_gate_and_merge_buffer_constant():
    assert CAPACITY_BUFFER == 0.10
    with pytest.raises(ContractError):
        solve({})
    with pytest.raises(ContractError):
        solve({"sessions": [], "rooms": "not-a-list"})


def test_solver_package_has_no_django_imports():
    """Ownership rule: solver/ is pure dicts, no ORM."""
    forbidden = re.compile(r"^\s*(?:import|from)\s+django", re.MULTILINE | re.IGNORECASE)
    for path in pathlib.Path(__file__).parent.glob("*.py"):
        assert not forbidden.search(path.read_text()), path.name

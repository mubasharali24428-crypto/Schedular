"""A2 P28 verify: utilization reporting. Run: pytest solver/test_s11_util.py solver/test_s9_scoring.py -q"""

from __future__ import annotations

import pytest

from solver.fixtures import room, window
from solver.types import ContractError
from solver.util import summary, utilization


def _rooms():
    """R1 open all week (5x600=3000); R2 Mon only (600)."""
    return [room("R1"), room("R2", windows=[window(days=(0,), start="08:00", end="18:00", applies_to="MOCK:x")])]


def _placements():
    return [
        {"session_id": "s1", "day": 0, "start": "08:00", "end": "09:30", "room_id": "R1"},
        {"session_id": "s2", "day": 1, "start": "10:00", "end": "11:30", "room_id": "R1"},
        {"session_id": "s3", "day": 0, "start": "08:00", "end": "09:00", "room_id": "R2"},
    ]


def test_exact_pcts():
    assert utilization(_placements(), _rooms()) == {
        "R1": {"used_min": 180, "avail_min": 3000, "pct": 6.0},
        "R2": {"used_min": 60, "avail_min": 600, "pct": 10.0}}


def test_empty_placements_all_zero():
    assert utilization([], _rooms()) == {
        "R1": {"used_min": 0, "avail_min": 3000, "pct": 0.0},
        "R2": {"used_min": 0, "avail_min": 600, "pct": 0.0}}


def test_overlap_raises():
    bad = _placements() + [{"session_id": "s9", "day": 0, "start": "09:00", "end": "10:00", "room_id": "R1"}]
    with pytest.raises(ContractError):
        utilization(bad, _rooms())


def test_summary_math():
    assert summary(utilization(_placements(), _rooms())) == {"rooms_used": 2, "rooms_empty": 0, "mean_pct": 8.0, "min_room": "R1"}
    assert summary(utilization([], _rooms()))["min_room"] == "R1"  # all-zero tie breaks by room id
    assert summary({}) == {"rooms_used": 0, "rooms_empty": 0, "mean_pct": 0.0, "min_room": None}

"""A1 S4 helpers: the locked merge rule (+10% buffer) and the duration bounds."""
import pytest

from scheduler.models_session import merge_capacity_ok, session_to_contract, validate_duration


@pytest.mark.parametrize("strength,capacity,ok", [
    (90, 99, True),    # 90 * 1.1 = 99 -> fits exactly
    (91, 100, False),  # ceil(100.1) = 101 > 100
    (91, 101, True),
    (0, 0, True),
])
def test_merge_capacity_buffer(strength, capacity, ok):
    assert merge_capacity_ok(strength, capacity) is ok


@pytest.mark.parametrize("minutes,ok", [(59, False), (60, True), (180, True), (181, False)])
def test_duration_bounds(minutes, ok):
    assert validate_duration(minutes) is ok


def test_contract_shape_from_dict_defaults_unmerged():
    row = {"id": "S1", "course": "C", "duration_min": 60, "section_ids": ("A", "B"), "combined_strength": 30}
    assert session_to_contract(row) == {"id": "S1", "course": "C", "duration_min": 60,
                                        "is_merged": False, "section_ids": ["A", "B"], "combined_strength": 30}

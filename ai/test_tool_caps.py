"""A4 P60 verify — caps are pure, bounded, and applied at the ai/ boundary."""

from __future__ import annotations

from ai import limits, tools

ROWS = [{"session_id": f"s{i}", "teacher": "t", "day": 0, "start": "08:00", "end": "09:00", "room_id": "r1"}
        for i in range(250)]
ROOMS = [{"id": "r1", "type": "theory"}, {"id": "r2", "type": "theory"}]


def test_free_slot_cap_returns_the_first_50_and_leaves_input_alone():
    many = tools.find_free_slot([], ROOMS, 60)
    assert len(many) > limits.MAX_FREE_SLOTS == 50
    capped = limits.cap_free_slots(many)
    assert capped == many[:50] and len(many) > 50, "pure slice, input untouched"


def test_cap_rows_defaults_to_100_and_accepts_narrower_n():
    assert limits.cap_rows(ROWS) == ROWS[:100]
    assert limits.cap_rows(ROWS, n=10) == ROWS[:10] and len(ROWS) == 250
    assert limits.cap_rows([]) == []


def test_caps_applied_at_the_tool_boundary_bound_model_input():
    assert len(limits.cap_rows(tools.query_timetable(ROWS))) <= 100
    assert len(limits.cap_free_slots(tools.find_free_slot([], ROOMS, 60))) <= 50


def test_budget_predicate_is_a_pure_state_free_guard():
    assert limits.check_budget(0) and limits.check_budget(19)
    assert not limits.check_budget(20) and not limits.check_budget(21)
    assert limits.check_budget(2, max_calls=3) and not limits.check_budget(3, max_calls=3)

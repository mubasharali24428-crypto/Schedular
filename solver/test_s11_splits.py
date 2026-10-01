"""A2 P29 local verify — split-template vocabulary. Run: pytest solver/test_s11_splits.py"""

from __future__ import annotations

import pytest

from solver.splits import SPLIT_TEMPLATES, apply_template, templates_for
from solver.types import ContractError, normalize_session

SESSION = {"id": "s1", "course": "CS101", "duration_min": 180, "section_ids": ["A"], "combined_strength": 60}


def test_none_returns_frozen_session_unchanged():
    session = normalize_session(SESSION)
    result = apply_template(session, "none")
    assert result == session and result is not session
    assert result["parts"] is None  # mirror normalize_session: absent stays None


def test_2_plus_1_on_180_parts_sum_and_shape():
    result = apply_template(normalize_session(SESSION), "2+1")
    assert result["parts"] == [{"duration_min": 120, "day": None}, {"duration_min": 60, "day": None}]
    assert sum(p["duration_min"] for p in result["parts"]) == 180


def test_unknown_template_raises_loudly():
    with pytest.raises(ContractError):
        apply_template(normalize_session(SESSION), "3+2")


def test_non_grid_duration_fails_loud_never_rounds():
    session = normalize_session({**SESSION, "duration_min": 100})
    with pytest.raises(ContractError):
        apply_template(session, "2+1")


def test_apply_is_deterministic():
    session = normalize_session(SESSION)
    assert apply_template(session, "2+1") == apply_template(session, "2+1")


def test_templates_for_returns_vocabulary_department_ignored():
    assert templates_for("CSE") == SPLIT_TEMPLATES and templates_for() == SPLIT_TEMPLATES

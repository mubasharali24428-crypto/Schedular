"""A session may demand only a room the solver can place (theory/lab), never a
registry-only `meeting` room. Guards at the pure validator, the service and the
rule-editor API in one place."""
from __future__ import annotations

import pytest

from scheduler import services
from scheduler.rules_api import validate_session

pytestmark = pytest.mark.django_db


def test_validator_accepts_theory_lab_and_none():
    base = {"course": "CS1", "duration_min": 60, "section_ids": ["A"]}
    assert validate_session({**base, "required_room_type": None}) == []
    assert validate_session({**base, "required_room_type": ""}) == []
    assert validate_session({**base, "required_room_type": "theory"}) == []
    assert validate_session({**base, "required_room_type": "lab"}) == []


def test_validator_rejects_a_meeting_room():
    errors = validate_session({"course": "CS1", "duration_min": 60,
                               "section_ids": ["A"], "required_room_type": "meeting"})
    assert any("required_room_type" in e for e in errors)


def test_create_service_refuses_a_meeting_room():
    with pytest.raises(services.DomainError, match="required_room_type"):
        services.create_session(course="CS9", duration_min=60, section_ids=["A"],
                                combined_strength=10, required_room_type="meeting")


def test_update_service_refuses_switching_to_meeting():
    session = services.create_session(course="CS8", duration_min=60,
                                      section_ids=["A"], combined_strength=10,
                                      required_room_type="lab")
    with pytest.raises(services.DomainError, match="required_room_type"):
        services.update_session(None, session.code, required_room_type="meeting")

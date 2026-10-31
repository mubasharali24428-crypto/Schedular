"""The department-split publish rules, without a database (publish_scope.py)."""
from __future__ import annotations

from scheduler.publish_scope import (
    fixed_rows,
    owned_elsewhere,
    owns,
    session_departments,
)

SECTION_DEPTS = {"CSE-A": "CSE", "CSE-B": "CSE", "ECE-A": "ECE", "MECH-A": "MECH"}


def _session(code, sections, dept=None):
    return {"id": code, "section_ids": sections, "dept": dept, "teacher_id": "T-" + code}


def test_single_department_session_belongs_to_that_department():
    session = _session("S1", ["CSE-A", "CSE-B"])
    assert session_departments(session, SECTION_DEPTS) == {"CSE"}
    assert owns(session, "CSE", SECTION_DEPTS)
    assert not owns(session, "ECE", SECTION_DEPTS)
    assert owned_elsewhere(session, "ECE", SECTION_DEPTS)


def test_merged_session_belongs_to_exactly_one_department():
    """A session spanning two faculties must be placed by one snapshot, or the
    split places it twice - the recorded failure mode."""
    session = _session("M1", ["ECE-A", "CSE-A"])
    assert [dept for dept in ("CSE", "ECE", "MECH") if owns(session, dept, SECTION_DEPTS)] == ["CSE"]
    assert owned_elsewhere(session, "ECE", SECTION_DEPTS)


def test_unmapped_section_code_falls_back_to_the_session_department():
    session = _session("U1", ["GHOST-1"], dept="MECH")
    assert session_departments(session, SECTION_DEPTS) == {"MECH"}
    assert owns(session, "MECH", SECTION_DEPTS)


def test_a_session_with_no_department_at_all_is_owned_by_nobody():
    session = _session("N1", ["GHOST-1"])
    assert session_departments(session, SECTION_DEPTS) == set()
    assert not owns(session, "CSE", SECTION_DEPTS)
    assert not owned_elsewhere(session, "CSE", SECTION_DEPTS)


def test_fixed_rows_carry_exactly_the_frozen_shape():
    row = fixed_rows([{"session_id": "S1", "day": 0, "start": "09:00", "end": "10:00",
                       "room_id": "HALL", "substitute_teacher": None,
                       "teacher_id": "Prof One", "section_ids": ["CSE-A"]}])[0]
    assert row == {"day": 0, "start": "09:00", "end": "10:00", "room_id": "HALL",
                   "teacher_id": "Prof One", "section_ids": ["CSE-A"]}


def test_fixed_rows_prefer_the_recorded_substitute():
    row = fixed_rows([{"session_id": "S1", "day": 1, "start": "11:00", "end": "12:00",
                       "room_id": "HALL", "substitute_teacher": "Prof Sub",
                       "teacher_id": "Prof One", "section_ids": []}])[0]
    assert row["teacher_id"] == "Prof Sub"

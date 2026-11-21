"""Tests for the Fall 2026 realistic (NUST-shaped) MOCK dataset.

These exist because a demo dataset is only useful if it is *importable* and
*solvable*: every assertion here maps to a rule a real pilot sheet has to pass
(importer grammar, capacity-with-buffer, 30-minute grid, unique codes) or to the
determinism the seeder relies on to be re-runnable.
"""
from __future__ import annotations

import pytest

from scheduler import nust_fall2026 as nx
from scheduler.management.commands import import_rooms, import_sessions


@pytest.fixture(scope="module")
def data():
    return nx.build()


def test_deterministic_across_calls():
    first, second = nx.build(), nx.build()
    assert [s["id"] for s in first["sessions"]] == [s["id"] for s in second["sessions"]]
    assert first["rooms"] == second["rooms"]


def test_codes_are_unique(data):
    sessions = [s["id"] for s in data["sessions"]]
    rooms = [r["id"] for r in data["rooms"]]
    sections = [c for c, _ in data["sections"]]
    assert len(sessions) == len(set(sessions))
    assert len(rooms) == len(set(rooms))
    assert len(sections) == len(set(sections))


def test_session_fields_satisfy_the_frozen_contract(data):
    for s in data["sessions"]:
        assert 60 <= s["duration_min"] <= 180, s["id"]
        assert s["duration_min"] % 30 == 0, s["id"]
        assert s["required_room_type"] in ("theory", "lab"), s["id"]
        assert s["section_ids"], s["id"]
        assert s["combined_strength"] >= 1
        assert s["windows_group"] is None or s["windows_group"].startswith("MOCK:")
        # Merged rows carry every section they claim; unmerged rows exactly one.
        if s["is_merged"]:
            assert len(s["section_ids"]) > 1
        else:
            assert len(s["section_ids"]) == 1
            # A lecture holds its whole section; a lab runs as a batch of it.
            expected = nx.LAB_BATCH_SIZE if s["required_room_type"] == "lab" else nx.SECTION_SIZE
            assert s["combined_strength"] == expected


def test_merged_lectures_fit_their_room_with_the_ten_percent_buffer(data):
    """The failure mode this guards: a merged block nobody can seat, which
    imports cleanly and then silently never places."""
    rooms = data["rooms"]
    largest = {kind: max((r["capacity"] for r in rooms if r["type"] == kind), default=0)
               for kind in ("theory", "lab")}
    merged = [s for s in data["sessions"] if s["is_merged"]]
    assert merged, "the dataset should contain shared freshman lectures"
    for s in merged:
        assert largest[s["required_room_type"]] >= s["combined_strength"] * 1.10, (s["id"], largest)


def test_labs_only_reference_a_group_that_has_labs(data):
    """A session with `MOCK:g` can only be placed in a room windowed for `g`."""
    groups_with_labs = {
        w["applies_to"].split(":", 1)[1]
        for room in nx.room_rows() if room["type"] == "lab"
        for w in room["windows"]
    }
    for s in data["sessions"]:
        if s["windows_group"]:
            assert s["windows_group"].split(":", 1)[1] in groups_with_labs, s["id"]


def test_every_room_carries_a_mock_label_or_is_open_all_week(data):
    for room in data["rooms"]:
        for window in room.get("windows", []):
            assert window["applies_to"].startswith("MOCK:"), room["id"]
        if room["type"] == "lab":
            assert room["windows"], f"lab {room['id']} must declare its window"


# --- the exported sheets must survive the real importers ---------------------

def _as_csv_rows(rows):
    """csv.DictReader yields strings; the validators call .strip() on every cell."""
    return [{k: ("" if v is None else str(v)) for k, v in row.items()} for row in rows]


def test_rooms_csv_passes_the_importer_validator():
    for n, row in enumerate(_as_csv_rows(nx.rooms_csv()), start=2):
        parsed, reason = import_rooms.validate_row(row, n)
        assert not reason, reason
        assert parsed["room_id"] == row["room_id"]


def test_sessions_csv_passes_the_importer_validator():
    for n, row in enumerate(_as_csv_rows(nx.sessions_csv()), start=2):
        parsed, reason = import_sessions.validate_row(row, n)
        assert not reason, reason
        assert 60 <= parsed["duration_min"] <= 180


def test_teachers_csv_uses_the_frozen_header():
    rows = nx.teachers_csv()
    assert rows and set(rows[0]) == set(import_teachers_header())
    assert all(r["department"] in nx.DEPARTMENTS for r in rows)


def import_teachers_header():
    from scheduler.management.commands import import_teachers
    return import_teachers.HEADER


def test_windows_cell_grammar_is_the_documented_one():
    """Label once at the cell start, one group per row (repeating it is rejected)."""
    lab = next(r for r in nx.rooms_csv() if r["windows"])
    assert lab["windows"].startswith("MOCK:")
    assert lab["windows"].count("MOCK:") == 1
    assert "|" in lab["windows"]


def test_dataset_is_large_enough_to_be_adversarial(data):
    """A demo set smaller than a real week proves nothing about the solver."""
    assert len(data["sessions"]) >= 250
    assert len(data["rooms"]) >= 30
    assert len({s["teacher"] for s in data["sessions"]}) >= 20
    assert len(data["sections"]) >= 20


def test_every_session_has_a_room_that_can_actually_hold_it(data):
    """Sizing invariant the merged-lecture test did not cover.

    The publish of this dataset came back with 36 `unplaced_session` conflicts,
    every one of them a 45-student lab batch in a room list whose labs seated 30.
    A dataset the solver cannot finish is not a stress test, it is a false
    negative: the pages under test never show a completed week.
    """
    from solver.solver import capacity_needed

    for session in data["sessions"]:
        kind = session["required_room_type"] or "theory"
        need = capacity_needed(session)
        group = session.get("windows_group")
        fits = [
            room for room in data["rooms"]
            if room["type"] == kind and room["capacity"] >= need
            and (not group or any(w["applies_to"] == group for w in room["windows"]))
        ]
        assert fits, (session["id"], kind, need, group)

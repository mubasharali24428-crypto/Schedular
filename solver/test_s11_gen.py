"""A2 S11-G1 — generator determinism + frozen-shape validity (no Django, no I/O)."""

from __future__ import annotations

import json

import pytest

from solver.gen import SIZES, instance
from solver.types import normalize_request


def test_same_seed_is_identical():
    assert json.dumps(instance(7, "small"), sort_keys=True) == json.dumps(instance(7, "small"), sort_keys=True)
    assert instance(11, "medium") == instance(11, "medium")


def test_different_seeds_differ():
    assert instance(1, "small") != instance(2, "small")


@pytest.mark.parametrize("size", sorted(SIZES))
def test_counts_match_the_size_table(size):
    departments, sessions, teachers, rooms = SIZES[size]
    payload = instance(41, size)
    assert len(payload["sessions"]) == sessions
    assert len(payload["rooms"]) == rooms
    assert len({s["teacher_id"] for s in payload["sessions"]}) == teachers
    assert payload["change_requests"] == []


@pytest.mark.parametrize("size", sorted(SIZES))
def test_payload_passes_the_contract_gate(size):
    payload = instance(3, size)
    assert len(normalize_request(payload)["sessions"]) == len(payload["sessions"])


@pytest.mark.parametrize("size", sorted(SIZES))
def test_grid_rules_and_room_shapes(size):
    payload = instance(5, size)
    for session in payload["sessions"]:
        assert session["duration_min"] % 30 == 0
        assert 60 <= session["duration_min"] <= 180
        assert session["section_ids"]
        assert isinstance(session["is_merged"], bool)
    for room in payload["rooms"]:
        assert room["type"] in ("theory", "lab")
        if room["type"] == "lab":
            assert room["windows"][0]["applies_to"].startswith("MOCK:")
        else:
            assert room["windows"] == []


def test_lab_sessions_carry_the_mock_lab_group():
    payload = instance(9, "medium")
    lab_sessions = [s for s in payload["sessions"] if s.get("required_room_type") == "lab"]
    assert lab_sessions
    assert all(s["windows_group"] == "gen-lab" for s in lab_sessions)


def test_merged_sessions_are_opt_in_and_atomic():
    payloads = [instance(seed, size) for seed in (3, 41) for size in sorted(SIZES)]
    merged = [s for payload in payloads for s in payload["sessions"] if s["is_merged"]]
    assert merged, "expected at least one merged session across the probe seeds"
    for session in merged:
        assert len(session["section_ids"]) == 2
        assert "parts" not in session


def test_unknown_size_raises():
    with pytest.raises(ValueError):
        instance(1, "epic")

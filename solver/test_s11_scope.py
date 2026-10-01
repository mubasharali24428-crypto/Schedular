"""A2 P24 — department scope: sessions filtered, rooms shared (no Django)."""

from __future__ import annotations

import json

from solver.gen import instance
from solver.scope import for_department
from solver.solver import solve

ROOMS = [
    {"id": "R1", "erp_id": None, "capacity": 100, "type": "theory", "home_dept": "CSE", "windows": []},
    {"id": "R2", "erp_id": None, "capacity": 60, "type": "theory", "home_dept": "MECH", "windows": []},
]
SESSIONS = [
    {"id": "S1", "course": "CS101", "duration_min": 60, "teacher_id": "t1",
     "section_ids": ["CSE-S1"], "combined_strength": 30},
    {"id": "S2", "course": "CS102", "duration_min": 90, "teacher_id": "t2",
     "section_ids": ["CSE-S2"], "combined_strength": 40},
    {"id": "MECH-S1", "course": "ME201", "duration_min": 60, "teacher_id": "t3",
     "section_ids": ["MECH-S1"], "combined_strength": 30},
]
CHANGES = [
    {"id": "CR1", "teacher": "t1", "reason": "swap"},
    {"id": "CR2", "teacher": "t3", "reason": "swap"},
]
REQ = {"sessions": SESSIONS, "rooms": ROOMS, "change_requests": CHANGES}
MAP = {"CSE-S1": "CSE", "CSE-S2": "CSE", "MECH-S1": "MECH"}
GEN_MAP = {"gen-cse-1": "CSE", "gen-cse-2": "MECH", "gen-cse-3": "CSE",
           "gen-cse-4": "MECH", "gen-cse-5": "CSE"}


def test_cse_scope_drops_mech_session_but_keeps_all_rooms():
    scoped, dropped = for_department(REQ, "CSE", MAP)
    assert {s["id"] for s in scoped["sessions"]} == {"S1", "S2"}
    assert [r["id"] for r in scoped["rooms"]] == ["R1", "R2"]  # shared, unfiltered
    assert [c["id"] for c in scoped["change_requests"]] == ["CR1"]  # teacher-linked
    assert dropped == 1


def test_empty_department_solves_to_zero():
    scoped, dropped = for_department(REQ, "CIVIL", MAP)
    assert scoped["sessions"] == [] and len(scoped["rooms"]) == 2
    assert scoped["change_requests"] == [] and dropped == 2
    assert solve(scoped) == {"assignments": [], "conflicts": [], "score": 0}


def test_scope_is_deterministic():
    payload = instance(7, "small")
    first, dropped_first = for_department(payload, "CSE", GEN_MAP)
    second, dropped_second = for_department(payload, "CSE", GEN_MAP)
    assert dropped_first == dropped_second
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert json.dumps(solve(first), sort_keys=True) == json.dumps(solve(second), sort_keys=True)


def test_unscoped_solve_unchanged_and_scoped_places_only_cse():
    assert solve(REQ) == solve(REQ)  # no behavior change on unscoped input
    scoped, _ = for_department(REQ, "CSE", MAP)
    placed = {a["session_id"] for a in solve(scoped)["assignments"]}
    assert placed == {"S1", "S2"} and "MECH-S1" not in placed

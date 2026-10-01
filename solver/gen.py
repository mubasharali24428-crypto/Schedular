"""A2 S11-G1/G2 — seeded synthetic instance generator + disruption mints (pure dicts; stdlib `random` only).

Test utility only — never imported by the production solve path. Builds frozen solver
payloads at the roadmap's three sizes so test matrices, load checks and the future
CP-SAT dual-run have reproducible workloads, and mints the deterministic disruption
events of spec §2.2 for `plan_reschedule`. Same seed -> identical dict; no module-level
randomness, no clock, no Django import.

Load is deliberately light (the fixed session/room counts leave headroom on purpose):
small/medium fully place with the heuristic, large is the densest one. The value here is
constraint-mechanics coverage — teacher/section/room overlap, MOCK-labelled lab windows,
opt-in merges, capacity and the soft home-department cost.
"""

from __future__ import annotations

import random

from solver.grid import _schedulable_days
from solver.types import normalize_request, normalize_session

SIZES = {  # size -> (departments, sessions, teachers, rooms)
    "small": (1, 20, 10, 5),
    "medium": (3, 100, 40, 25),
    "large": (5, 300, 120, 80),
}

_DEPARTMENTS = ("CSE", "ECE", "MECH", "CIVIL", "EEE")
_DURATIONS = (60, 90, 90, 120, 120, 150, 180)  # 30-min grid, weighted to common blocks
_STRENGTHS = (30, 40, 50, 60, 70, 80)
_THEORY_CAPACITY = (60, 80, 120, 150)
_LAB_CAPACITY = (80, 120)
_LAB_GROUP = "gen-lab"
_MERGED_RATE = 0.125  # merge is opt-in (domain default OFF); a small tested subset
# MOCK only: prefilled lab windows are never official timings (AGENTS.md).
_LAB_WINDOW = {"days": [0, 1, 2, 3, 4], "start": "11:00", "end": "14:00", "applies_to": "MOCK:gen-lab"}


def _rooms(rng: random.Random, count: int, departments: int) -> list[dict]:
    lab_count = max(1, count // 5)  # ~20% labs, at least one per size
    rooms = []
    for index in range(count):
        is_lab = index < lab_count
        rooms.append(
            {
                "id": f"gen-r-{index + 1}",
                "erp_id": None,
                "capacity": rng.choice(_LAB_CAPACITY if is_lab else _THEORY_CAPACITY),
                "type": "lab" if is_lab else "theory",
                # Labs are owned by a non-teaching unit on purpose: the soft home cost
                # must never pull a theory block into the only lab, or the lab session
                # cannot fit its window (found by the G1 placement probe).
                "home_dept": "LABOPS" if is_lab else _DEPARTMENTS[index % departments],
                "windows": [dict(_LAB_WINDOW)] if is_lab else [],
            }
        )
    return rooms


def _session(rng: random.Random, index: int, teachers: int, departments: int, sections: list, is_lab: bool) -> dict:
    dept = _DEPARTMENTS[index % departments]
    row = {
        "id": f"gen-s-{index + 1}",
        "course": f"{dept}{100 + index}",
        "duration_min": rng.choice(_DURATIONS),
        "teacher_id": f"gen-t-{(index % teachers) + 1}",
        "dept": dept,
    }
    if is_lab:
        row.update(
            is_merged=False,
            section_ids=[rng.choice(sections)],
            combined_strength=rng.choice((30, 40, 50, 60)),
            required_room_type="lab",
            windows_group=_LAB_GROUP,
        )
    elif rng.random() < _MERGED_RATE:
        row.update(is_merged=True, section_ids=rng.sample(sections, 2), combined_strength=rng.choice((60, 80)))
    else:
        row.update(is_merged=False, section_ids=[rng.choice(sections)], combined_strength=rng.choice(_STRENGTHS))
    return row


def instance(seed: int, size: str = "small") -> dict:
    """Frozen solver payload `{sessions, rooms, change_requests: []}` for one size.

    Deterministic: the same (seed, size) always yields an equal dict. Raises `ValueError`
    for an unknown size and `ContractError` (via `normalize_request`) if a generated
    payload ever drifts from the frozen shapes.
    """
    if size not in SIZES:
        raise ValueError(f"unknown size {size!r}; expected one of {tuple(SIZES)}")
    departments, session_count, teacher_count, room_count = SIZES[size]
    rng = random.Random(seed)
    lab_sessions = max(1, room_count // 5)
    sections = [
        f"gen-{_DEPARTMENTS[i % departments].lower()}-{i + 1}"
        for i in range(max(4, session_count // 4))
    ]
    payload = {
        "sessions": [
            _session(rng, index, teacher_count, departments, sections, index < lab_sessions)
            for index in range(session_count)
        ],
        "rooms": _rooms(rng, room_count, departments),
        "change_requests": [],
    }
    normalize_request(payload)  # self-gate: generated payloads must match the frozen shapes
    return payload


DISRUPTION_KINDS = ("instructor_absent", "room_unavailable", "equipment_failure", "extra_class")


def disruption(seed: int, request: dict, kind: str) -> dict:
    """One deterministic disruption event payload for `plan_reschedule` (spec §2.2).

    Targets are drawn from the request itself, so the event always references existing
    teachers/rooms/sections. Raises `ValueError` for an unknown kind or when the kind's
    target class does not exist (e.g. `equipment_failure` without a lab room).
    """
    if kind not in DISRUPTION_KINDS:
        raise ValueError(f"unknown disruption kind {kind!r}; expected one of {DISRUPTION_KINDS}")
    rng = random.Random(seed)
    sessions = request["sessions"]
    teacher_ids = sorted({s["teacher_id"] for s in sessions if s.get("teacher_id")})
    section_ids = sorted({section for s in sessions for section in s["section_ids"]})
    day = rng.choice(_schedulable_days({room["id"]: room for room in request["rooms"]}))

    if kind == "instructor_absent":
        if not teacher_ids:
            raise ValueError("instructor_absent needs at least one teacher in the request")
        return {"kind": kind, "teacher": rng.choice(teacher_ids), "day": day, "allow_day_move": rng.random() < 0.5}

    if kind in ("room_unavailable", "equipment_failure"):
        pool = [room["id"] for room in request["rooms"] if kind == "room_unavailable" or room["type"] == "lab"]
        if not pool:
            raise ValueError(f"{kind} needs at least one lab room in the request")
        return {"kind": kind, "room": rng.choice(pool), "day": day}

    # extra_class: a fresh Session-shaped payload, gated against the frozen shape below.
    session = {
        "id": f"gen-s-extra-{seed}",
        "course": f"GENX{seed}",
        "duration_min": rng.choice(_DURATIONS),
        "is_merged": False,
        "section_ids": [rng.choice(section_ids)] if section_ids else [],
        "combined_strength": rng.choice(_STRENGTHS),
    }
    if teacher_ids:
        session["teacher_id"] = rng.choice(teacher_ids)
    normalize_session(session)  # self-gate: the event must carry a frozen-shape session
    return {"kind": kind, "session": session}

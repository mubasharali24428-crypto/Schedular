"""A5 P84 — contract harness v2: reschedule event + substitute shapes.

V1 pinned Session/Room/ChangeRequest. V2 pins the repair surface: per-kind
event dicts the gate accepts, plan output rows (incl. substitute_teacher),
change entries, and the persisted DisruptionEvent JSON columns.
"""

from __future__ import annotations

import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from solver.reschedule import plan_reschedule  # noqa: E402
from solver.samples import load_request  # noqa: E402
from solver.solver import solve  # noqa: E402

EVENT_KEYS = {"kind", "room", "teacher", "session", "day", "days", "allow_day_move"}
ROOM_EVENT_KINDS = {"room_unavailable", "equipment_failure"}
CHANGE_KEYS = {"session_id", "action", "from", "to", "reason"}
ASSIGNMENT_KEYS = {"session_id", "day", "start", "end", "room_id", "part_index",
                   "substitute_teacher"}


def check_event(event):
    assert set(event) <= EVENT_KEYS, set(event) - EVENT_KEYS
    assert event["kind"] in ROOM_EVENT_KINDS | {"instructor_absent", "extra_class"}
    if event["kind"] in ROOM_EVENT_KINDS:
        assert event["room"], event


def test_event_shapes():
    check_event({"kind": "room_unavailable", "room": "R1", "day": 0,
                 "teacher": None, "session": None, "days": None, "allow_day_move": False})
    check_event({"kind": "instructor_absent", "teacher": "T1", "day": 1,
                 "room": None, "session": None, "days": None, "allow_day_move": True})
    check_event({"kind": "extra_class",
                 "session": {"id": "X1", "course": "X", "duration_min": 60, "is_merged": False,
                             "section_ids": ["A"], "combined_strength": 30},
                 "room": None, "teacher": None, "day": None, "days": None, "allow_day_move": False})


def test_plan_output_shapes():
    request = load_request("cse-dept")
    placements = solve(request)["assignments"]
    room = request["rooms"][0]["id"]
    plan = plan_reschedule(request, placements,
                           [{"kind": "room_unavailable", "room": room, "day": 0}])
    assert set(plan) >= {"assignments", "changes", "conflicts", "stats"}
    assert set(plan["stats"]) == {"changed", "total"}
    for row in plan["assignments"]:
        # part_index exists only on split blocks; substitute_teacher always set (None = unchanged).
        assert {"session_id", "day", "start", "end", "room_id"} <= set(row), set(row)
        assert "substitute_teacher" in row
    for change in plan["changes"]:
        assert set(change) == CHANGE_KEYS, set(change) ^ CHANGE_KEYS
        assert change["reason"], change


def test_disruption_event_json_columns():
    from scheduler.models_assignments import DisruptionEvent

    fields = {f.name for f in DisruptionEvent._meta.get_fields()}
    assert {"event_type", "scope", "affected_sessions", "substitute_map",
            "created_by", "created_at", "version"} <= fields

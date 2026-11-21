"""A6 — the exam-week placement engine.

Pure-dict tests for the hard rules (capacity, type, windows, room/section/
invigilator overlap), the spread objective, determinism, and the conflict
shape — which reuses the frozen timetable contract's conflict codes.
"""
from __future__ import annotations

from solver.exams import plan_exams


def _room(rid, *, capacity=100, rtype="theory", home="d1", windows=None):
    return {"id": rid, "capacity": capacity, "type": rtype, "home_dept": home,
            "windows": windows or []}


def _exam(eid, *, students=30, duration=120, sections=None, rtype=None,
          invigilators=None):
    return {"id": eid, "course": f"c-{eid}", "students": students,
            "duration_min": duration, "section_ids": sections or [f"sec-{eid}"],
            "required_room_type": rtype, "invigilators": invigilators or []}


def test_plans_a_clean_week_deterministically():
    request = {"exams": [_exam("E1"), _exam("E2"), _exam("E3")],
               "rooms": [_room("r1"), _room("r2")]}
    first = plan_exams(request)
    second = plan_exams(request)
    assert first == second
    assert len(first["placements"]) == 3
    assert first["conflicts"] == []


def test_capacity_is_hard():
    request = {"exams": [_exam("E1", students=200)],
               "rooms": [_room("r1", capacity=100)]}
    result = plan_exams(request)
    assert result["placements"] == []
    assert [c["code"] for c in result["conflicts"]] == ["unplaced_exam"]


def test_room_type_is_hard():
    request = {"exams": [_exam("E1", rtype="lab")],
               "rooms": [_room("r1", rtype="theory")]}
    assert [c["code"] for c in plan_exams(request)["conflicts"]] == ["unplaced_exam"]


def test_windows_are_hard():
    windows = [{"days": [4], "start": "08:00", "end": "10:00", "applies_to": "g"}]
    request = {"exams": [_exam("E1")], "rooms": [_room("r1", windows=windows)]}
    result = plan_exams(request)
    assert len(result["placements"]) == 1
    assert result["placements"][0]["day"] == 4  # the only day the window opens


def test_sections_never_sit_two_exams_at_once():
    request = {"exams": [_exam("E1", sections=["sec-shared"], invigilators=["I1"]),
                         _exam("E2", sections=["sec-shared"], invigilators=["I2"])],
               "rooms": [_room("r1")]}
    result = plan_exams(request)
    slots = [(p["day"], p["start"], p["end"]) for p in result["placements"]]
    day0 = [s for s in slots if s[0] == 0]
    assert len(day0) <= 1 or (day0[0][2] <= day0[1][1] or day0[1][2] <= day0[0][1])


def test_spread_prefers_another_day_for_the_same_cohort():
    """Two exams for one section: the second pays EXAM_SAME_DAY on day 0, and
    with only one room, spreading to day 1 is free — the score says which."""
    request = {"exams": [_exam("E1", sections=["sec-shared"]),
                         _exam("E2", sections=["sec-shared"])],
               "rooms": [_room("r1")]}
    result = plan_exams(request)
    days = sorted(p["day"] for p in result["placements"])
    assert days == [0, 1]
    assert result["score"] == 0


def test_same_day_cohort_collision_is_scored_not_blocked():
    """One room, one day (windows close everything else): both exams land on
    day 0 back to back — legal, and the same-day cost shows in the score."""
    windows = [{"days": [0], "start": "08:00", "end": "18:00", "applies_to": "g"}]
    request = {"exams": [_exam("E1", sections=["sec-shared"], duration=240),
                         _exam("E2", sections=["sec-shared"], duration=240)],
               "rooms": [_room("r1", windows=windows)]}
    result = plan_exams(request)
    assert len(result["placements"]) == 2
    assert result["score"] == 5


def test_invigilator_is_never_double_booked():
    request = {"exams": [_exam("E1", invigilators=["I1", "I2"]),
                         _exam("E2", invigilators=["I1", "I2"])],
               "rooms": [_room("r1"), _room("r2")]}
    result = plan_exams(request)
    # One exam gets I1, the other gets I2 (or they sit at different times).
    busy = {}
    for p in result["placements"]:
        for inv in p["invigilators"]:
            for other_day, other_start, other_end, other_inv in busy.get(inv, ()):
                if other_day == p["day"]:
                    assert p["end"] <= other_start or other_end <= p["start"]
            busy.setdefault(inv, []).append((p["day"], p["start"], p["end"], inv))


def test_existing_sittings_are_reserved_before_planning():
    """A hand-made sitting (minutes) occupies its slot: the planner neither
    collides with it nor counts it into the spread score."""
    request = {
        "exams": [_exam("E1", sections=["sec-shared"])],
        "rooms": [_room("r1")],
        "existing_sittings": [{"exam_id": "EX0", "room_id": "r1", "day": 0,
                               "start": 8 * 60, "end": 10 * 60,
                               "section_ids": ["sec-shared"], "invigilator": "I0"}],
    }
    result = plan_exams(request)
    assert len(result["placements"]) == 1
    placement = result["placements"][0]
    assert placement["day"] != 0 or placement["start"] >= "10:00"

"""Pure engine tests for scheduler/recurrence.py — no database, no Django.

Every edge the fixture and the /schedule/ page rely on: wall-clock stability
across DST, midnight crossing, term clipping, open-ended rejection, cancelled /
moved exceptions, closures, strict-vs-back-to-back overlap, conflicted scans and
capacity warnings. If one of these fails, the page is lying to a human.
"""
from __future__ import annotations

import datetime as dt

import pytest

from scheduler.recurrence import (
    build_report,
    capacity_warnings,
    expand_all,
    expand_meeting,
    find_conflicts,
    parse_date,
    parse_time,
    weekly_dates,
)

TERM = {"name": "Fall 2026", "start_date": "2026-09-21", "end_date": "2026-12-18",
        "timezone": "America/Los_Angeles"}


def _meeting(**over):
    base = {"id": "m1", "session_id": "s1", "room_id": "r1", "days": [0, 2],
            "start": "09:00", "end": "10:15", "start_date": "2026-09-21",
            "end_date": None, "timezone": "America/Los_Angeles"}
    base.update(over)
    return base


# --- weekly generation + validation -----------------------------------------

def test_weekly_dates_basic():
    got = weekly_dates(dt.date(2026, 9, 21), dt.date(2026, 10, 2), [0, 2])
    assert got == [dt.date(2026, 9, 21), dt.date(2026, 9, 23),
                   dt.date(2026, 9, 28), dt.date(2026, 9, 30)]


def test_expand_clips_to_term_on_both_ends():
    meeting = _meeting(start_date="2026-09-01", end_date="2026-12-31")
    occs = expand_meeting(meeting, [], [], TERM)
    assert occs[0]["date"] == "2026-09-21"   # term start, a Monday
    assert occs[-1]["date"] == "2026-12-16"  # last Mon/Wed on or before 12-18


def test_open_ended_meeting_needs_term_or_end_date():
    with pytest.raises(ValueError, match="open-ended"):
        expand_meeting(_meeting(end_date=None), [], [], None)
    assert len(expand_meeting(_meeting(end_date=None), [], [], TERM)) > 0


@pytest.mark.parametrize("over", [
    {"days": []},
    {"days": [7]},
    {"days": [0, 0]},
    {"days": ["mon"]},
    {"start": "9:00"},
    {"start": "24:00"},
    {"end": "10:75"},
    {"start": "09:00", "end": "09:00"},
    {"timezone": "Fake/Zone"},
    {"start_date": "2026-12-01", "end_date": "2026-11-01"},
    {"start_date": "not-a-date"},
])
def test_invalid_inputs_are_rejected(over):
    with pytest.raises(ValueError):
        expand_meeting(_meeting(**over), [], [], TERM)


def test_parse_helpers():
    assert parse_date("2026-09-21") == dt.date(2026, 9, 21)
    assert parse_date(dt.date(2026, 9, 21)) == dt.date(2026, 9, 21)
    assert parse_time("23:30") == dt.time(23, 30)
    with pytest.raises(ValueError):
        parse_date("21-09-2026")
    with pytest.raises(ValueError):
        parse_time("23:60")


# --- timezone behavior -------------------------------------------------------

def test_dst_keeps_wall_clock_and_moves_utc():
    meeting = _meeting(days=[2], start="09:00", end="10:15")  # Wednesdays
    occs = {o["date"]: o for o in expand_meeting(meeting, [], [], TERM)}
    before, after = occs["2026-10-28"], occs["2026-11-04"]  # either side of 11-01 DST
    assert before["start"] == after["start"] == "09:00"
    assert before["start_dt"].utcoffset() == dt.timedelta(hours=-7)  # PDT
    assert after["start_dt"].utcoffset() == dt.timedelta(hours=-8)   # PST
    utc = dt.timezone.utc
    assert before["start_dt"].astimezone(utc).hour == 16
    assert after["start_dt"].astimezone(utc).hour == 17


def test_same_wall_clock_in_another_zone_shifts_utc():
    la = expand_meeting(_meeting(days=[0]), [], [], TERM)[0]
    ny = expand_meeting(_meeting(days=[0], timezone="America/New_York"), [], [], TERM)[0]
    assert la["start"] == ny["start"] == "09:00"
    assert ny["start_dt"].astimezone(dt.timezone.utc) == \
        la["start_dt"].astimezone(dt.timezone.utc) - dt.timedelta(hours=3)


def test_midnight_crossing_ends_next_day():
    occ = expand_meeting(_meeting(days=[0], start="23:00", end="00:30"), [], [], TERM)[0]
    assert occ["start_dt"].date() == dt.date(2026, 9, 21)
    assert occ["end_dt"].date() == dt.date(2026, 9, 22)
    assert occ["end_dt"] - occ["start_dt"] == dt.timedelta(minutes=90)


# --- exceptions --------------------------------------------------------------

def test_cancelled_is_kept_but_never_a_conflict():
    week = {"days": [0], "start": "09:00", "end": "10:00", "end_date": "2026-09-27"}
    m1 = _meeting(id="m1", session_id="s1", **week)
    m2 = _meeting(id="m2", session_id="s2", **{**week, "start": "09:30", "end": "10:30"})
    sessions = {"s1": {"teacher": "A", "strength": 1}, "s2": {"teacher": "B", "strength": 1}}
    occs = expand_all([m1, m2], [], [], TERM)
    assert len(find_conflicts(occs, sessions=sessions)["room"]) > 0
    cancels = [{"meeting_id": "m2", "date": "2026-09-21", "kind": "cancelled", "reason": "x"}]
    occs2 = expand_all([m1, m2], cancels, [], TERM)
    assert len(occs2) == len(occs)  # cancelled rows stay visible
    assert [o for o in occs2 if o["status"] == "cancelled"][0]["meeting_id"] == "m2"
    assert find_conflicts(occs2, sessions=sessions)["room"] == []


def test_moved_suppresses_original_and_applies_room():
    exc = {"meeting_id": "m1", "date": "2026-09-21", "kind": "moved",
           "new_date": "2026-09-22", "new_room_id": "r2", "reason": "swap"}
    occs = expand_meeting(_meeting(days=[0], end_date="2026-09-27"), [exc], [], TERM)
    assert [o["date"] for o in occs] == ["2026-09-22"]
    moved = occs[0]
    assert moved["status"] == "moved"
    assert moved["original_date"] == "2026-09-21"
    assert moved["room_id"] == "r2"


def test_moved_new_day_picks_same_week():
    exc = {"meeting_id": "m1", "date": "2026-09-23", "kind": "moved", "new_day": 4}  # Wed -> Fri
    occs = expand_meeting(_meeting(days=[2], end_date="2026-09-27"), [exc], [], TERM)
    assert [o["date"] for o in occs] == ["2026-09-25"]


def test_moved_outside_term_is_rejected():
    exc = {"meeting_id": "m1", "date": "2026-09-21", "kind": "moved", "new_date": "2027-01-05"}
    with pytest.raises(ValueError, match="outside the term"):
        expand_meeting(_meeting(days=[0]), [exc], [], TERM)


def test_duplicate_exception_rows_are_rejected():
    exc = [{"meeting_id": "m1", "date": "2026-09-21", "kind": "cancelled"},
           {"meeting_id": "m1", "date": "2026-09-21", "kind": "moved", "new_date": "2026-09-22"}]
    with pytest.raises(ValueError, match="two rows"):
        expand_meeting(_meeting(days=[0]), exc, [], TERM)


def test_unknown_exception_kind_is_rejected():
    with pytest.raises(ValueError, match="unknown kind"):
        expand_meeting(_meeting(days=[0]),
                       [{"meeting_id": "m1", "date": "2026-09-21", "kind": "postponed"}], [], TERM)


def test_closure_removes_inclusive_range():
    closures = [{"start_date": "2026-09-23", "end_date": "2026-09-23", "title": "Holiday"}]
    occs = expand_meeting(_meeting(days=[0, 2]), [], closures, TERM)
    assert "2026-09-23" not in [o["date"] for o in occs]
    assert "2026-09-21" in [o["date"] for o in occs]


# --- conflicts ---------------------------------------------------------------

def test_back_to_back_is_not_a_conflict():
    m1 = _meeting(id="m1", session_id="s1", days=[0], start="09:00", end="10:00")
    m2 = _meeting(id="m2", session_id="s2", days=[0], start="10:00", end="11:00")
    sessions = {"s1": {"teacher": "A", "strength": 1}, "s2": {"teacher": "A", "strength": 1}}
    conflicts = find_conflicts(expand_all([m1, m2], [], [], TERM), sessions=sessions)
    assert conflicts["room"] == [] and conflicts["instructor"] == []


def test_room_instructor_and_student_conflict_detection():
    m1 = _meeting(id="m1", session_id="s1", room_id="r1", days=[0], start="09:00", end="10:00")
    m2 = _meeting(id="m2", session_id="s2", room_id="r1", days=[0], start="09:30", end="10:30")
    m3 = _meeting(id="m3", session_id="s3", room_id="r3", days=[0], start="09:30", end="10:30")
    sessions = {"s1": {"teacher": "A", "strength": 1}, "s2": {"teacher": "A", "strength": 1},
                "s3": {"teacher": "B", "strength": 1}}
    conflicts = find_conflicts(expand_all([m1, m2, m3], [], [], TERM), sessions=sessions,
                               enrollments={"stu1": ["s1", "s3"], "stu2": ["s2"]})
    assert {p["detail"] for p in conflicts["room"]} == {"room r1"}
    assert {p["detail"] for p in conflicts["instructor"]} == {"instructor A"}
    assert {p["detail"] for p in conflicts["student"]} == {"student stu1"}
    assert len(conflicts["room"]) == 13  # every Monday of the term overlaps that way


# --- capacity + missing data -------------------------------------------------

def test_capacity_overflow_reported_once_per_session_room():
    occs = expand_all([_meeting(days=[0, 2])], [], [], TERM)  # 26 occurrences
    sessions = {"s1": {"teacher": "A", "strength": 70}}
    warnings = capacity_warnings(occs, sessions=sessions, rooms={"r1": {"capacity": 60}})
    assert warnings == [{"kind": "capacity", "session_id": "s1", "room_id": "r1",
                         "strength": 70, "capacity": 60, "date": occs[0]["date"],
                         "meeting_id": "m1", "detail": "70 enrolled > 60 seats"}]
    assert capacity_warnings(occs, sessions={"s1": {"teacher": "A", "strength": 60}},
                             rooms={"r1": {"capacity": 60}}) == []


def test_unassigned_room_and_missing_instructor_warnings():
    occs = expand_meeting(_meeting(room_id=None, days=[0]), [], [], TERM)
    warnings = capacity_warnings(occs, sessions={"s1": {"teacher": "", "strength": 5}}, rooms={})
    kinds = {w["kind"] for w in warnings}
    assert kinds == {"unassigned_room", "missing_instructor"}


# --- report + determinism ----------------------------------------------------

def test_build_report_counts_and_deterministic_order():
    terms_meetings = [_meeting(id="m2", session_id="s2", days=[0], start="11:00", end="12:00"),
                      _meeting(id="m1", session_id="s1", days=[0], start="09:00", end="10:00")]
    report = build_report(TERM, terms_meetings, [], [], sessions={}, rooms={})
    dates = [(o["date"], o["start"], o["meeting_id"]) for o in report["occurrences"]]
    assert dates == sorted(dates)
    assert report["counts"]["meetings"] == 2
    assert report["counts"]["occurrences"] == 26
    again = build_report(TERM, terms_meetings, [], [], sessions={}, rooms={})
    assert again["occurrences"] == report["occurrences"]

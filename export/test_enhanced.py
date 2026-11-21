"""R3.1 / F-08 -- the enhanced exports print real course, teacher, room type and block length.

Before: `/export/csv/enhanced/` emitted blank course/teacher on every row, called a lab block in
a lab room "theory", and wrote 60 minutes for 90- and 120-minute sessions. The module had no
test at all (0% coverage).
"""
import csv
import io

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from export import enhanced
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_version import TimetableVersion

ROWS = [
    {"session_id": "A", "day": 0, "start": "09:00", "end": "10:30", "room_id": "R1"},
    {"session_id": "B", "day": 0, "start": "10:00", "end": "11:00", "room_id": "R1"},  # clashes with A
    {"session_id": "C", "day": 2, "start": "14:30", "end": "16:30", "room_id": "L1", "part_index": 1},
]


def test_normalize_derives_duration_and_names_the_day():
    rows = enhanced.normalize_assignments(ROWS)
    assert [r["duration_min"] for r in rows] == [90, 60, 120]
    assert [r["day"] for r in rows] == ["Mon", "Mon", "Wed"]
    assert enhanced.normalize_assignments([{"start": "bad"}])[0]["duration_min"] == 60


def test_csv_rows_carry_what_the_caller_supplied():
    rows = [{**ROWS[2], "course": "Algo Lab", "teacher": "Dr B", "room_type": "lab"}]
    parsed = list(csv.DictReader(io.StringIO(enhanced.build_enhanced_csv(rows))))
    assert parsed == [{
        "session_id": "C", "course": "Algo Lab", "teacher": "Dr B", "day": "Wed", "start": "14:30",
        "end": "16:30", "room": "L1", "room_type": "lab", "duration_min": "120", "part_index": "1"}]


def test_conflicts_and_analytics():
    rows = enhanced.normalize_assignments(ROWS)
    assert enhanced.detect_time_conflicts(rows) == [
        {"row1": "A", "row2": "B", "day": "Mon", "room": "R1"}]
    analytics = enhanced.compute_schedule_analytics(rows)
    assert analytics["total_sessions"] == 3 and analytics["total_hours"] == 4.5
    assert analytics["rooms_used"] == ["R1", "L1"] and analytics["day_coverage"] == {"Mon": 2.5, "Wed": 2.0}


def test_recommendations_flag_imbalance_and_a_crowded_slot():
    crowded = {"room_utilization": {"R1": 9.0}, "day_coverage": {"Mon": 6.0, "Tue": 1.0},
               "peak_hours": [{"slot": "09:00-10:00", "sessions": 6}]}
    kinds = [r["message"] for r in enhanced.generate_export_recommendations(crowded)]
    assert any("heavily utilized" in m for m in kinds) and any("unbalanced" in m for m in kinds)
    assert len(kinds) == 3


def test_pdf_html_renders_with_and_without_analytics():
    rows = [{**r, "course": "Algo <b>", "teacher": "Dr A"} for r in ROWS]
    full = enhanced.build_professional_pdf_html(rows, version="Fall/CSE", department="CSE", semester="Fall")
    assert "Fall/CSE" in full and "Algo &lt;b&gt;" in full and "Algo <b>" not in full  # escaped
    bare = enhanced.build_professional_pdf_html(rows, include_analytics=False)
    assert bare and len(bare) < len(full)
    assert enhanced.build_professional_pdf_html([])  # an empty schedule still renders


def test_export_factory():
    assert enhanced.get_export("enhanced_csv", ROWS).startswith("session_id,")
    with pytest.raises(ValueError):
        enhanced.get_export("nope", ROWS)


# --- the route: the data must come from Session / Room, joined by code ------------------------

@pytest.mark.django_db
def test_enhanced_csv_route_prints_course_teacher_room_type_and_real_duration():
    Room.objects.create(code="L201", type="lab", capacity=30)
    Session.objects.create(code="CS102-lab", course="Systems Lab", duration_min=120,
                           combined_strength=30, teacher="t-cse-2")
    version = TimetableVersion.objects.create(semester="Fall 2026", department="CSE", state="draft")
    Assignment.objects.create(version=version, session_id="CS102-lab", day=1, start="14:30", end="16:30",
                              room_id="L201")
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    client = Client()
    client.force_login(get_user_model().objects.create_superuser("r31-export"))
    response = client.get("/export/csv/enhanced/")
    assert response.status_code == 200
    row = list(csv.DictReader(io.StringIO(response.content.decode())))[0]
    assert (row["course"], row["teacher"], row["room_type"], row["duration_min"]) == (
        "Systems Lab", "t-cse-2", "lab", "120")
    pdf = client.get("/export/pdf/enhanced/")
    assert pdf.status_code == 200 and "Systems Lab" in pdf.content.decode()


def test_csv_neutralises_formula_prefixes_in_free_text():
    """L-3: a course title or teacher name that starts with `=` must not become a
    formula when the download is opened in a spreadsheet."""
    rows = [{"session_id": "A", "course": "=HYPERLINK(\"http://x\",\"go\")",
             "teacher": "@SUM(1+1)", "day": 0, "start": "09:00", "end": "10:00",
             "room_id": "R1"}]
    parsed = list(csv.DictReader(io.StringIO(enhanced.build_enhanced_csv(rows))))
    assert parsed[0]["course"].startswith("'=")
    assert parsed[0]["teacher"].startswith("'@")
    # Ordinary values keep their exact bytes.
    plain = list(csv.DictReader(io.StringIO(enhanced.build_enhanced_csv(ROWS))))
    assert plain[0]["session_id"] == "A"

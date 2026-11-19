"""B1-4 (L-3): the Excel-safe companion of /export/csv/.

The frozen `to_csv` bytes stay as they are for machines; the companion route
prefixes formula-leading cells with an apostrophe so a spreadsheet shows text.
"""
from __future__ import annotations

import csv
import io

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from export.build import to_csv
from export.formats import excel_safe_csv
from scheduler.models_assignments import Assignment
from scheduler.models_version import TimetableVersion

ROWS = [{"session_id": sid, "day": 0, "start": "09:00", "end": "10:00", "room_id": room}
        for sid, room in (("=HYPERLINK(\"http://x\")", "+R1"), ("-2+3", "@SUM(A1)"),
                          ("\tTAB", "\rCR"), ("CS-101", "R-1"))]


def _cells(text):
    return [cell for row in csv.reader(io.StringIO(text)) for cell in row]


def test_every_formula_prefix_is_escaped():
    safe = _cells(excel_safe_csv(to_csv(ROWS, version="v1")))
    for raw in ("=HYPERLINK(\"http://x\")", "+R1", "-2+3", "@SUM(A1)", "\tTAB", "\rCR"):
        assert "'" + raw in safe and raw not in safe
    assert "CS-101" in safe and "R-1" in safe  # a dash inside a value is left alone


def test_frozen_csv_is_untouched():
    assert "=HYPERLINK" in to_csv(ROWS, version="v1").splitlines()[1]


@pytest.mark.django_db
def test_route_downloads_escaped_rows_of_the_published_snapshot():
    version = TimetableVersion.objects.create(semester="XS-SEM", department="XS", state="draft")
    for row in ROWS:
        Assignment.objects.create(version=version, session_id=row["session_id"], day=0,
                                  start="09:00", end="10:00", room_id=row["room_id"])
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    client = Client()
    client.force_login(User.objects.create_superuser("xs-admin", password="Xs-Admin-2026!"))
    plain = client.get(reverse("ui:export_csv"))
    safe = client.get(reverse("ui:export_csv_excel_safe"))
    assert safe.status_code == 200 and safe["Content-Type"].startswith("text/csv")
    assert safe["Content-Disposition"].endswith('-excel-safe.csv"')
    assert safe.content.decode() == excel_safe_csv(plain.content.decode())
    assert "'=HYPERLINK" in safe.content.decode()
    assert safe.content.decode().splitlines()[0].startswith("session,day")

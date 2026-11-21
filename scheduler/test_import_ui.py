"""P17 (A3) — /import/ routes: preview dry-run, confirm write, guards. A5 adopts into e2e."""
import re

import pytest

from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from scheduler.models import Room, Session
from scheduler.models_version import TimetableVersion

ROOM_CSV = ("room_id,erp_id,capacity,type,home_dept,windows\n"
            "IMP-R1,,40,theory,CSE,MOCK:freshers Mon 11:00-13:00\n"
            "IMP-BAD,,0,theory,CSE,MOCK:freshers Mon 11:00-13:00\n")
SES_CSV = ("session_id,course,duration_min,teacher,section_ids,combined_strength,"
           "is_merged,required_room_type,windows_group\n"
           "IMP-S1,CS101,90,t-rao,IMP-A1,60,false,,\n")


pytestmark = pytest.mark.django_db


@pytest.fixture
def client():
    cache.clear()  # one-time import tokens live in the file cache, not the DB
    published = list(TimetableVersion.objects.filter(state="published").values_list("id", flat=True))
    TimetableVersion.objects.filter(id__in=published).update(state="draft")  # UI never sends --allow-published
    admin = User.objects.create(username="IMP-admin", is_staff=True, is_superuser=True)
    logged = Client()
    logged.force_login(admin)  # P43 hides preview/confirm controls from non-writers
    return logged


def _file(text):
    return SimpleUploadedFile("up.csv", text.encode(), content_type="text/csv")


def _token(body):
    return re.search(r'name="token" value="([0-9a-f]+)"', body).group(1)


def test_page_renders_both_cards(client):
    body = client.get(reverse("ui:import_page")).content.decode()
    assert "Bulk Import" in body and "import-rooms-result" in body and "import-sessions-result" in body


def test_rooms_preview_reports_and_writes_nothing(client):
    body = client.post(reverse("ui:import_preview", args=["rooms"]), {"csv": _file(ROOM_CSV)}).content.decode()
    assert "1 ok, 1 rejected" in body and "bad capacity" in body and 'name="token"' in body
    assert not Room.objects.filter(code__startswith="IMP-").exists()  # dry-run: zero writes


def test_sessions_preview_shows_teacher_count(client):
    body = client.post(reverse("ui:import_preview", args=["sessions"]), {"csv": _file(SES_CSV)}).content.decode()
    assert "1 distinct teachers: t-rao" in body and 'name="token"' in body


def test_bad_header_is_a_clean_error(client):
    body = client.post(reverse("ui:import_preview", args=["rooms"]), {"csv": _file("nope\n1\n")}).content.decode()
    assert "bad header" in body and 'name="token"' not in body


def test_get_on_apply_is_405(client):
    assert client.get(reverse("ui:import_apply", args=["rooms"])).status_code == 405


def test_apply_writes_once_then_token_expires(client):
    body = client.post(reverse("ui:import_preview", args=["rooms"]), {"csv": _file(ROOM_CSV)}).content.decode()
    token = _token(body)
    response = client.post(reverse("ui:import_apply", args=["rooms"]), {"token": token})
    assert response.status_code == 302 and response["Location"].endswith(reverse("ui:rooms"))
    assert Room.objects.get(code="IMP-R1").capacity == 40
    follow = client.post(reverse("ui:import_apply", args=["rooms"]), {"token": token}, follow=True)
    assert "expired" in follow.content.decode()  # one-time token: re-post never re-writes


def test_published_guard_is_a_clean_message(client):
    TimetableVersion.objects.create(semester="IMP-TEST", department="IMP", state="published")
    body = client.post(reverse("ui:import_preview", args=["sessions"]), {"csv": _file(SES_CSV)}).content.decode()
    follow = client.post(reverse("ui:import_apply", args=["sessions"]), {"token": _token(body)}, follow=True)
    assert "Import refused" in follow.content.decode() and "published version exists" in follow.content.decode()
    assert not Session.objects.filter(code="IMP-S1").exists()  # refusal: zero writes


def test_xlsx_upload_is_converted_and_previewed(client):
    import io

    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["room_id", "erp_id", "capacity", "type", "home_dept", "windows"])
    ws.append(["IMP-R1", "", 40, "theory", "CSE", "MOCK:freshers Mon 11:00-13:00"])
    ws.append(["IMP-BAD", "", 0, "theory", "CSE", "MOCK:freshers Mon 11:00-13:00"])
    buf = io.BytesIO()
    wb.save(buf)
    upload = SimpleUploadedFile(
        "rooms.xlsx", buf.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    body = client.post(reverse("ui:import_preview", args=["rooms"]), {"csv": upload}).content.decode()
    assert "1 ok, 1 rejected" in body and 'name="token"' in body


def test_executable_upload_is_refused(client):
    upload = SimpleUploadedFile("setup.exe", b"MZ\x90\x00", content_type="application/octet-stream")
    body = client.post(reverse("ui:import_preview", args=["rooms"]), {"csv": upload}).content.decode()
    assert "Executable" in body and 'name="token"' not in body


def test_preview_diff_counts_new_rows(client):
    body = client.post(reverse("ui:import_preview", args=["rooms"]), {"csv": _file(ROOM_CSV)}).content.decode()
    assert "Dry-run diff: 1 new · 0 update existing" in body


def test_preview_diff_counts_updates_for_existing_codes(client):
    Room.objects.create(code="IMP-R1", capacity=40, type="theory")
    body = client.post(reverse("ui:import_preview", args=["rooms"]), {"csv": _file(ROOM_CSV)}).content.decode()
    assert "Dry-run diff: 0 new · 1 update existing" in body


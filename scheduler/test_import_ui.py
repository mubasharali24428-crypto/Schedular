"""P17 (A3) — /import/ routes: preview dry-run, confirm write, guards. A5 adopts into e2e."""
import os
import re

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.cache import cache  # noqa: E402
from django.core.files.uploadedfile import SimpleUploadedFile  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

from scheduler.models import Room, Session  # noqa: E402
from scheduler.models_version import TimetableVersion  # noqa: E402

ROOM_CSV = ("room_id,erp_id,capacity,type,home_dept,windows\n"
            "IMP-R1,,40,theory,CSE,MOCK:freshers Mon 11:00-13:00\n"
            "IMP-BAD,,0,theory,CSE,MOCK:freshers Mon 11:00-13:00\n")
SES_CSV = ("session_id,course,duration_min,teacher,section_ids,combined_strength,"
           "is_merged,required_room_type,windows_group\n"
           "IMP-S1,CS101,90,t-rao,IMP-A1,60,false,,\n")


@pytest.fixture(scope="module")
def client():
    call_command("migrate", verbosity=0)
    published = list(TimetableVersion.objects.filter(state="published").values_list("id", flat=True))
    TimetableVersion.objects.filter(id__in=published).update(state="draft")  # UI never sends --allow-published
    admin = User.objects.create(username="IMP-admin", is_staff=True, is_superuser=True)
    logged = Client()
    logged.force_login(admin)  # P43 hides preview/confirm controls from non-writers
    yield logged
    User.objects.filter(username="IMP-admin").delete()
    TimetableVersion.objects.filter(id__in=published).update(state="published")
    Room.objects.filter(code__startswith="IMP-").delete()
    Session.objects.filter(code__startswith="IMP-").delete()
    TimetableVersion.objects.filter(semester="IMP-TEST").delete()
    cache.clear()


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

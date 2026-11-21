"""B1-2: the sessionless student timetable at /share/<token>/.

The signed widget token is the only credential. Bad, revoked or teacher tokens
are 404; the page carries no student name or roll number; there is no integer
id in the URL to scan.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.urls import reverse

from scheduler.models import Student
from scheduler.test_phase6_surface import _world
from scheduler.widget_tokens import student_token, teacher_token

pytestmark = pytest.mark.django_db


def _url(token):
    return reverse("ui:student_public", kwargs={"token": token})


def test_good_token_shows_published_rows_without_identity():
    _world()
    with override_settings(SCHED_REQUIRE_LOGIN=True):  # no session, production gate on
        response = Client().get(_url(student_token("R60")))
    assert response.status_code == 200
    body = response.content.decode()
    assert "P6 Algebra" in body and "P6 Physics" in body and "09:00" in body
    for pii in ("R60", "ERP-60", ">Six<", "Prof One"):
        assert pii not in body.replace(_url(student_token("R60")), "")
    assert response["Cache-Control"] == "private, no-store"


@pytest.mark.parametrize("token", ["garbage", "1", "2", "student:R60", "R60"])
def test_bad_or_guessed_token_is_404(token):
    _world()
    assert Client().get(_url(token)).status_code == 404


def test_sequential_ids_resolve_to_nothing():
    """Walking integers finds nothing: the route has no id, only a signature."""
    _world()
    student = Student.objects.get(roll_number="R60")
    for guess in range(student.pk - 2, student.pk + 3):
        assert Client().get(_url(str(guess))).status_code == 404
    assert Client().get(f"/share/{student.pk}/").status_code == 404


def test_teacher_widget_token_does_not_open_a_student_page():
    _world()
    assert Client().get(_url(teacher_token("Prof One"))).status_code == 404


def test_revoked_token_is_404():
    _world()
    token = student_token("R60")
    admin = User.objects.create_superuser("share-admin", password="Share-Admin-2026!")
    from scheduler import services
    services.revoke_feed_link(admin, "http://host" + _url(token), reason="leaked")
    assert Client().get(_url(token)).status_code == 404


def test_share_page_offers_the_public_link_to_writers_only():
    _world()
    student = Student.objects.get(roll_number="R60")
    admin = User.objects.create_superuser("share-writer", password="Share-Writer-2026!")
    client = Client()
    client.force_login(admin)
    body = client.get(reverse("ui:student_share", kwargs={"student_id": student.pk})).content.decode()
    # 1.8 reworded the card ("Share link (no sign-in)") but the contract holds:
    # a writer's share page hands out the signed /share/ token URL, not a raw ID.
    assert "/share/" in body and "Share link" in body
    assert f"value=\"/students/{student.pk}/\"" not in body

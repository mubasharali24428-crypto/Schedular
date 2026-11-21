"""S8: the term editor — create/update terms; add/delete meetings, exceptions, events.

The editor is the only DB writer outside the fixture commands. Every test
asserts both the redirect and the row that changed, so a form that "succeeds"
without persisting (or persists a rejected value) fails here.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from scheduler.models_recurrence import MeetingException, RecurringMeeting, Term, TermEvent

pytestmark = pytest.mark.django_db


@pytest.fixture()
def client():
    """A writer: the editor's POSTs are timetable writes, and the view guards the
    role itself (P1.7), so an anonymous client is refused by design."""
    User.objects.filter(username="editor-client").delete()
    client = Client()
    client.force_login(User.objects.create_superuser("editor-client",
                                                     password="Editor-Client-2026!"))
    return client


@pytest.fixture()
def seeded():
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    return Term.objects.get(code="fall-2026")


def test_editor_forms_require_a_writer(client):
    anon = Client().get(reverse("ui:term_editor")).content.decode()
    assert "staff account" in anon
    user = User.objects.create_superuser("editor-admin", password="Editor-Admin-2026!")
    client.force_login(user)
    body = client.get(reverse("ui:term_editor")).content.decode()
    assert "Create term" in body
    assert "Save term" in body


def test_schedule_page_links_to_editor(client, seeded):
    user = User.objects.create_superuser("editor-link-admin", password="Editor-Link-2026!")
    client.force_login(user)
    body = client.get(reverse("ui:term_schedule")).content.decode()
    assert reverse("ui:term_editor_term", kwargs={"code": "fall-2026"}) in body


def test_create_term_redirects_to_its_editor(client):
    response = client.post(reverse("ui:term_edit_save"), {
        "code": "Spring-2027", "name": "Spring 2027",
        "start_date": "2027-01-11", "end_date": "2027-04-30",
        "timezone": "America/Los_Angeles"})
    term = Term.objects.get(code="spring-2027")  # codes normalise to lowercase
    assert term.start_date.isoformat() == "2027-01-11"
    assert response.status_code == 302
    assert response["Location"] == reverse("ui:term_editor_term", kwargs={"code": "spring-2027"})


def test_update_term_saves_and_refuses_invalid_range(client, seeded):
    url = reverse("ui:term_edit_save")
    good = {"pk": seeded.pk, "name": seeded.name, "start_date": "2026-09-21",
            "end_date": "2026-12-11", "timezone": "America/Los_Angeles"}
    response = client.post(url, good)
    seeded.refresh_from_db()
    assert response.status_code == 302
    assert seeded.end_date.isoformat() == "2026-12-11"
    client.post(url, dict(good, end_date="2026-09-01"))
    seeded.refresh_from_db()
    assert seeded.end_date.isoformat() == "2026-12-11"  # refused, unchanged


def test_editor_lists_seeded_meetings_and_events(client, seeded):
    body = client.get(reverse("ui:term_editor_term", kwargs={"code": "fall-2026"})).content.decode()
    assert "meet-cs101-lecture" in body
    assert "Thanksgiving Break" in body


def test_add_meeting_then_delete_cascades_its_exception(client, seeded):
    add = client.post(reverse("ui:meeting_add"), {
        "term_code": "fall-2026", "session_code": "class-cs399",
        "room_code": "room-library-3", "days": ["0", "4"],
        "start": "08:00", "end": "09:00"})
    meeting = RecurringMeeting.objects.get(term=seeded, session__code="class-cs399")
    assert add.status_code == 302
    assert meeting.days == [0, 4] and meeting.room.code == "room-library-3"
    exc_add = client.post(reverse("ui:exception_add"), {
        "meeting_code": meeting.code, "date": "2026-09-25", "kind": "cancelled"})
    assert exc_add.status_code == 302
    assert MeetingException.objects.filter(meeting=meeting, date="2026-09-25").exists()
    delete = client.post(reverse("ui:meeting_delete", kwargs={"pk": meeting.pk}))
    assert delete.status_code == 302
    assert not RecurringMeeting.objects.filter(pk=meeting.pk).exists()
    assert not MeetingException.objects.filter(meeting_id=meeting.pk).exists()


def test_moved_exception_requires_new_date_or_day(client, seeded):
    meeting = RecurringMeeting.objects.get(code="meet-cs101-lecture")
    bad = client.post(reverse("ui:exception_add"), {
        "meeting_code": meeting.code, "date": "2026-09-28", "kind": "moved"}, follow=True)
    assert "a moved occurrence needs" in bad.content.decode()
    assert not MeetingException.objects.filter(meeting=meeting, date="2026-09-28").exists()
    client.post(reverse("ui:exception_add"), {
        "meeting_code": meeting.code, "date": "2026-09-28", "kind": "moved",
        "new_day": "4", "new_start": "09:30", "new_end": "10:45",
        "new_room_code": "room-science-202"})
    row = MeetingException.objects.get(meeting=meeting, date="2026-09-28")
    assert row.kind == "moved" and row.new_day == 4
    assert row.new_room.code == "room-science-202"


def test_closure_event_shows_on_schedule_page(client, seeded):
    response = client.post(reverse("ui:event_add"), {
        "term_code": "fall-2026", "title": "Founders Day", "kind": "closure",
        "start_date": "2026-11-11", "end_date": "2026-11-11"})
    event = TermEvent.objects.get(term=seeded, title="Founders Day")
    assert response.status_code == 302 and event.all_day
    body = client.get(reverse("ui:term_schedule")).content.decode()
    assert "Founders Day" in body


def test_form_errors_surface_and_unknown_pk_is_404(client, seeded):
    broken = client.post(reverse("ui:meeting_add"), {
        "term_code": "fall-2026", "session_code": "nope", "days": ["0"],
        "start": "08:00", "end": "09:00"}, follow=True)
    assert "no session with code" in broken.content.decode()
    assert client.post(reverse("ui:meeting_delete", kwargs={"pk": 999999})).status_code == 404


def test_delete_endpoints_reject_get(client, seeded):
    assert client.get(reverse("ui:meeting_delete", kwargs={"pk": 1})).status_code == 405
    assert client.get(reverse("ui:exception_delete", kwargs={"pk": 1})).status_code == 405
    assert client.get(reverse("ui:event_delete", kwargs={"pk": 1})).status_code == 405


def test_edit_meeting_in_place_keeps_its_exceptions(client, seeded):
    """B1-3: a meeting's room/days/time edit lands on the same row; exceptions stay."""
    meeting = RecurringMeeting.objects.get(code="meet-cs101-lecture")
    MeetingException.objects.create(meeting=meeting, date="2026-09-28", kind="cancelled")
    exceptions = MeetingException.objects.filter(meeting=meeting).count()
    response = client.post(reverse("ui:meeting_update", kwargs={"pk": meeting.pk}), {
        "room_code": "room-science-202", "days": ["1", "3"],
        "start": "13:00", "end": "14:15"})
    assert response.status_code == 302
    meeting.refresh_from_db()
    assert (meeting.days, meeting.start, meeting.end) == ([1, 3], "13:00", "14:15")
    assert meeting.room.code == "room-science-202"
    assert MeetingException.objects.filter(meeting=meeting).count() == exceptions
    body = client.get(reverse("ui:term_editor_term", kwargs={"code": "fall-2026"})).content.decode()
    assert reverse("ui:meeting_update", kwargs={"pk": meeting.pk}) in body


def test_invalid_meeting_edit_is_refused_and_row_unchanged(client, seeded):
    meeting = RecurringMeeting.objects.get(code="meet-cs101-lecture")
    before = (meeting.days, meeting.start, meeting.end)
    response = client.post(reverse("ui:meeting_update", kwargs={"pk": meeting.pk}), {
        "days": [], "start": "10:00", "end": "10:00"}, follow=True)
    assert "Meeting not saved" in response.content.decode()
    meeting.refresh_from_db()
    assert (meeting.days, meeting.start, meeting.end) == before
    assert client.post(reverse("ui:meeting_update", kwargs={"pk": 999999})).status_code == 404
    assert client.get(reverse("ui:meeting_update", kwargs={"pk": meeting.pk})).status_code == 405


def test_teacher_post_to_every_editor_write_is_403(seeded):
    meeting = RecurringMeeting.objects.get(code="meet-cs101-lecture")
    before = (meeting.days, meeting.start, meeting.end)
    teacher = Client()
    teacher.force_login(User.objects.create_user("editor-teacher", password="Editor-Teacher-2026!"))
    for url in (reverse("ui:term_edit_save"), reverse("ui:meeting_add"),
                reverse("ui:meeting_update", kwargs={"pk": meeting.pk}),
                reverse("ui:meeting_delete", kwargs={"pk": meeting.pk}),
                reverse("ui:exception_add"), reverse("ui:event_add")):
        assert teacher.post(url, {"days": ["0"], "start": "08:00", "end": "09:00"}).status_code == 403, url
    meeting.refresh_from_db()
    assert (meeting.days, meeting.start, meeting.end) == before

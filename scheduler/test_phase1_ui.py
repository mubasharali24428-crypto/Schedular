"""Phase 1 — UI-level items: export version selector (P1.4), extra_class form
consistency (P1.5), authorization hardening on the AI endpoints (P1.7), and the
validate-draft page (P1.3's HTTP face).

Service-level behaviour lives in test_phase1_publish.py; this file pins the
request/response contract the templates depend on.
"""
from __future__ import annotations

import pytest

from django.contrib.auth.models import User
from django.http import Http404
from django.test import Client, RequestFactory
from django.urls import reverse

from scheduler import views_ui
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_version import TimetableVersion

pytestmark = pytest.mark.django_db

PREFIX = "UI1-"


def _seed_versions():
    """A published version, a draft, and an archived one — the selector's world.
    Rows are written while draft, then state flips (the D2 model guard refuses
    Assignment writes on a published version)."""
    published = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                                department=PREFIX + "DEPT", state="draft")
    Assignment.objects.create(version=published, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "R1")
    TimetableVersion.objects.filter(pk=published.pk).update(state="published")
    draft = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                            department=PREFIX + "DEPT2", state="draft")
    Assignment.objects.create(version=draft, session_id=PREFIX + "S1", day=1,
                              start="09:00", end="10:00", room_id=PREFIX + "R1")
    archived = TimetableVersion.objects.create(semester=PREFIX + "OLD",
                                               department=PREFIX + "DEPT", state="archived")
    return published, draft, archived


# --- P1.4: export version selector -------------------------------------------

def test_export_pin_to_published_version_uses_its_label():
    published, _, _ = _seed_versions()
    label, rows = views_ui._saved_assignments(version_pk=published.pk)
    assert label == f"{PREFIX}SEM/{PREFIX}DEPT"
    assert len(rows) == 1


def test_export_pin_to_draft_is_clearly_marked():
    _, draft, _ = _seed_versions()
    label, rows = views_ui._saved_assignments(version_pk=draft.pk)
    assert label.endswith(" (DRAFT)")
    assert len(rows) == 1, "a draft export shows the draft's own rows, not the published snapshot"


def test_export_unknown_pin_yields_no_rows_never_another_version():
    """A stale pin (version deleted mid-session) exports NOTHING rather than
    quietly handing back a different version's rows under that pin."""
    _seed_versions()
    assert views_ui._saved_assignments(version_pk=99999) == (None, None)


def test_export_version_pk_parses_and_rejects_garbage():
    """Parsing is user-independent; the scope check needs a user, so the pin
    tests run as an unrestricted (admin) caller."""
    factory = RequestFactory()
    admin = User.objects.create_superuser("ui1-scope-admin", password="x")
    version = TimetableVersion.objects.create(semester="PIN", department="CSE")
    pin_url = f"/x/?version={version.pk}"
    for url in (pin_url, "/x/?version=abc", "/x/"):
        request = factory.get(url)
        request.user = admin
        request2 = RequestFactory().get(url)  # no user at all: fail closed
        if url == pin_url:
            assert views_ui._export_version_pk(request) == version.pk
            with pytest.raises(Http404):
                views_ui._export_version_pk(request2)
        elif url == "/x/?version=abc":
            with pytest.raises(Http404):
                views_ui._export_version_pk(request)
            with pytest.raises(Http404):
                views_ui._export_version_pk(request2)
        else:
            assert views_ui._export_version_pk(request) is None


def test_export_csv_honours_version_pin():
    published, draft, _ = _seed_versions()
    factory = RequestFactory()
    admin = User.objects.create_superuser("ui1-csv-admin", password="x")
    draft_req = factory.get(f"/x/?version={draft.pk}")
    draft_req.user = admin
    pub_req = factory.get(f"/x/?version={published.pk}")
    pub_req.user = admin
    response = views_ui.export_csv(draft_req)
    body = response.content.decode()
    assert " (DRAFT)" in body, "draft export must say so in the artifact itself"
    assert f"{PREFIX}SEM/{PREFIX}DEPT2" in body
    response = views_ui.export_csv(pub_req)
    assert " (DRAFT)" not in response.content.decode()


def test_export_page_lists_versions_newest_first():
    published, draft, archived = _seed_versions()
    client = Client()
    admin = User.objects.create_superuser("ui1-admin", password="x")
    client.force_login(admin)
    response = client.get("/export/")
    assert response.status_code == 200
    ordered = [v["id"] for v in response.context["export_versions"]]
    assert ordered == sorted([published.pk, draft.pk, archived.pk], reverse=True)


# --- P1.5: extra_class form -> event ----------------------------------------

def test_extra_class_form_builds_solver_session_event():
    event = views_ui._events_from_form({
        "kind": "extra_class",
        "extra_code": PREFIX + "X1",
        "extra_course": "Intro to Testing",
        "extra_teacher": "Dr. Test",
        "extra_duration": "90",
        "extra_strength": "45",
        "extra_sections": "SEC-A, SEC-B",
        "extra_room_type": "lab",
    })
    assert event == [{
        "kind": "extra_class",
        "session": {
            "id": PREFIX + "X1",
            "course": "Intro to Testing",
            "teacher_id": "Dr. Test",
            "duration_min": 90,
            "is_merged": False,
            "section_ids": ["SEC-A", "SEC-B"],
            "combined_strength": 45,
            "required_room_type": "lab",
        },
    }]


def test_extra_class_form_bad_numbers_name_the_field():
    with pytest.raises(ValueError, match="duration must be a number"):
        views_ui._events_from_form({"kind": "extra_class", "extra_duration": "ninety",
                                    "extra_strength": "10"})
    with pytest.raises(ValueError, match="strength must be a positive number"):
        views_ui._events_from_form({"kind": "extra_class", "extra_duration": "60",
                                    "extra_strength": "0"})


def test_extra_class_is_in_the_form_choices_and_event_types():
    assert any(kind == "extra_class" for kind, _ in views_ui.RESCHEDULE_KINDS)
    from scheduler.models_assignments import DisruptionEvent
    assert any(value == "extra_class" for value, _ in DisruptionEvent.EVENT_TYPES)


def test_reschedule_page_offers_the_extra_class_fieldset():
    published, _, _ = _seed_versions()  # the form renders against a published snapshot
    admin = User.objects.create_superuser("ui1-admin2", password="x")
    client = Client()
    client.force_login(admin)
    response = client.get("/reschedule/")
    body = response.content.decode()
    assert "extra_code" in body and "extra_sections" in body


# --- P1.7: AI endpoints are write-role gated --------------------------------

@pytest.fixture
def roles():
    teacher = User.objects.create_user("ui1-teacher", password="T!cher-Pass-9")
    admin = User.objects.create_superuser("ui1-root", password="R00t-Pass-9!")
    return teacher, admin


def test_ai_assistant_refuses_a_teacher(roles):
    teacher, _ = roles
    client = Client()
    client.force_login(teacher)
    response = client.post(reverse("ai_assistant"), {"prompt": "move something"})
    assert response.status_code == 403
    assert b"cannot change scheduling data" in response.content


def test_ai_assistant_admits_an_admin_past_the_role_gate(roles):
    _, admin = roles
    client = Client()
    client.force_login(admin)
    response = client.post(reverse("ai_assistant"), data='{"prompt": "hi"}', content_type="application/json")
    assert response.status_code != 403, "the role gate must not catch admins"


def test_advanced_tool_api_refuses_a_teacher(roles):
    teacher, _ = roles
    client = Client()
    client.force_login(teacher)
    response = client.post(reverse("api_execute_advanced_tool"),
                           data='{"tool_name": "anything"}', content_type="application/json")
    assert response.status_code == 403


def test_advanced_tool_api_admits_an_admin_past_the_role_gate(roles):
    _, admin = roles
    client = Client()
    client.force_login(admin)
    response = client.post(reverse("api_execute_advanced_tool"),
                           data='{"tool_name": "definitely-not-a-tool"}',
                           content_type="application/json")
    assert response.status_code != 403


def test_write_role_denials_are_audited(roles):
    teacher, _ = roles
    from scheduler.models_audit import AuditLog
    client = Client()
    client.force_login(teacher)
    client.post(reverse("ai_assistant"), {"prompt": "move something"})
    assert AuditLog.objects.filter(action="authz_denied").exists()


# --- P1.3 HTTP face: the validate-draft page --------------------------------

def _draft_with_overlap():
    Room.objects.create(code=PREFIX + "R1", capacity=60, type="theory",
                        home_dept=PREFIX + "DEPT")
    Session.objects.create(code=PREFIX + "S1", course="A", duration_min=60,
                           combined_strength=30, section_ids=["S1"])
    Session.objects.create(code=PREFIX + "S2", course="B", duration_min=60,
                           combined_strength=30, section_ids=["S2"])
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                              department=PREFIX + "DEPT", state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "R1")
    Assignment.objects.create(version=version, session_id=PREFIX + "S2", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "R1")
    return version


def test_validate_draft_page_reports_hard_problems():
    version = _draft_with_overlap()
    admin = User.objects.create_superuser("ui1-admin3", password="x")
    client = Client()
    client.force_login(admin)
    response = client.get(f"/publish/{version.pk}/validate/")
    assert response.status_code == 200
    assert b"double-booked" in response.content


def test_validate_draft_page_is_department_scoped():
    version = _draft_with_overlap()
    teacher = User.objects.create_user("ui1-deptless", password="T!cher-Pass-9")
    client = Client()
    client.force_login(teacher)  # no AppUser -> empty department scope
    response = client.get(f"/publish/{version.pk}/validate/")
    assert response.status_code == 404


def test_publish_with_expected_version_conflict_tells_the_user_to_reload():
    version = _draft_with_overlap()
    admin = User.objects.create_superuser("ui1-admin4", password="x")
    client = Client()
    client.force_login(admin)
    response = client.post(f"/publish/{version.pk}/",
                           {"expected_updated_at": "2000-01-01T00:00:00+00:00",
                            "idempotency_key": "ui1-conflict-key"})
    assert response.status_code in (204, 302)  # HX redirect, or plain redirect
    version.refresh_from_db()
    assert version.state == "draft"
    from scheduler.models_publish import PublishEvent
    assert not PublishEvent.objects.exists(), "a conflicted publish must record no event"

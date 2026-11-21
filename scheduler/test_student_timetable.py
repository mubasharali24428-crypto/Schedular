"""R3.1 / F-22 -- a student whose term has a published version gets their enrolled courses
from both the API and the UI. Before this the two views raised FieldError (`select_related`
on string-code columns, filtered with Session primary keys), so the feature never worked."""
import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from scheduler.models import Room, Session, Student, StudentEnrollment
from scheduler.models_assignments import Assignment
from scheduler.models_section import Section
from scheduler.models_version import TimetableVersion

pytestmark = pytest.mark.django_db


@pytest.fixture
def term():
    student = Student.objects.create(
        erp_id="E1", roll_number="R1", name="Stu", department="CSE", semester="Fall 2026", year=2)
    section = Section.objects.create(code="S1", semester="Fall 2026", department="CSE")
    theory = Session.objects.create(
        code="CS101-th", course="Algorithms", duration_min=60, combined_strength=30,
        section_ids=["S1"], teacher="Dr A")
    lab = Session.objects.create(
        code="CS101-lab", course="Algorithms Lab", duration_min=120, combined_strength=30,
        section_ids=["S1"], teacher="Dr B")
    other = Session.objects.create(  # not enrolled: must not appear
        code="CS999", course="Other", duration_min=60, combined_strength=30, teacher="Dr Z")
    for s in (theory, lab):
        StudentEnrollment.objects.create(student=student, section=section, session=s)
    Room.objects.create(code="R101", type="theory", capacity=60)
    Room.objects.create(code="L201", type="lab", capacity=30)
    # Rows are written while the version is still a draft — the model-level D2
    # guard (audit fix) refuses Assignment writes on a published version.
    version = TimetableVersion.objects.create(semester="Fall 2026", department="CSE", state="draft")
    Assignment.objects.bulk_create([
        Assignment(version=version, session_id="CS101-lab", day=2, start="14:30", end="16:30", room_id="L201"),
        Assignment(version=version, session_id="CS101-th", day=0, start="09:00", end="10:00", room_id="R101"),
        Assignment(version=version, session_id=other.code, day=1, start="09:00", end="10:00", room_id="R101"),
    ])
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    return student


@pytest.fixture
def admin():
    client = Client()
    client.force_login(get_user_model().objects.create_superuser("r31-admin"))
    return client


def test_api_returns_the_enrolled_published_timetable_sorted(term, admin):
    data = admin.get(f"/api/v1/students/{term.id}/").json()
    assert data["success"] and data["version"]["state"] == "published"
    assert [(c["session_code"], c["day"], c["room"], c["room_type"]) for c in data["courses"]] == [
        ("CS101-th", 0, "R101", "theory"), ("CS101-lab", 2, "L201", "lab")]
    assert [t["day_name"] for t in data["timetable"]] == ["Monday", "Wednesday"]


def test_ui_renders_the_same_timetable(term, admin):
    from django.urls import reverse
    response = admin.get(reverse("ui:student_timetable", args=[term.id]))
    assert response.status_code == 200
    assert [c["session_code"] for c in response.context["courses"]] == ["CS101-th", "CS101-lab"]
    assert "Algorithms" in response.content.decode() and "Other" not in response.content.decode()


def test_no_published_version_gives_an_empty_timetable_not_an_error(term, admin):
    TimetableVersion.objects.filter(state="published").update(state="draft")
    data = admin.get(f"/api/v1/students/{term.id}/").json()
    assert data["success"] and data["version"] is None and data["courses"] == []


def test_drafts_never_reach_a_student(term, admin):
    draft = TimetableVersion.objects.create(semester="Fall 2026", department="CSE", state="draft")
    Assignment.objects.create(version=draft, session_id="CS101-th", day=4, start="16:00", end="17:00", room_id="R101")
    days = [c["day"] for c in admin.get(f"/api/v1/students/{term.id}/").json()["courses"]]
    assert 4 not in days


# --- the rest of the student surface: lists, courses, share, "my own" lookup ---------------------

from django.urls import reverse  # noqa: E402

from scheduler.models_version import AppUser  # noqa: E402


def test_courses_share_and_list_pages_for_an_admin(term, admin):
    assert admin.get(reverse("ui:student_courses", args=[term.id])).status_code == 200
    assert admin.get(reverse("ui:student_share", args=[term.id])).status_code == 200
    page = admin.get(reverse("ui:student_list") + "?department=CSE&semester=Fall 2026&q=Stu")
    assert page.status_code == 200 and [s.id for s in page.context["students"]] == [term.id]


def test_student_list_page_refuses_non_staff(term):
    user = get_user_model().objects.create_user("plain")
    client = Client()
    client.force_login(user)
    assert client.get(reverse("ui:student_list")).context["students"] == []


def test_a_student_finds_their_own_timetable_by_erp_id_but_a_name_match_alone_is_refused(term):
    """No route passes student_id=None, so the "my own" lookup is exercised by calling the views.
    A username that merely equals the student's name is found but not authorized (R0.2): 404."""
    from django.test import RequestFactory

    from scheduler.views_student import student_timetable
    from scheduler.views_student_api import student_timetable_api

    by_erp = get_user_model().objects.create_user("someone")
    AppUser.objects.create(user=by_erp, name="x", erp_id="E1")
    by_name = get_user_model().objects.create_user("Stu")
    stranger = get_user_model().objects.create_user("nobody")

    def request_for(user):
        request = RequestFactory().get("/")
        request.user = user
        return request

    assert student_timetable_api(request_for(by_erp)).status_code == 200
    assert student_timetable(request_for(by_erp)).status_code == 200
    # 5.8 changed the name-match refusal shape: the UI answers with the
    # "request a link" page instead of a bare 404; the API answers 404 JSON
    # (returned, not raised).
    assert student_timetable_api(request_for(by_name)).status_code == 404
    # The UI refusal needs the messages middleware (it explains the fix), so
    # exercise it through the stack rather than a bare RequestFactory call.
    from django.test import Client

    client = Client()
    client.force_login(by_name)
    page = client.get("/students/me/")
    assert b"linked to your account" in page.content
    assert student_timetable_api(request_for(stranger)).status_code == 404  # no record at all


def test_list_api_filters_for_admin(term, admin):
    data = admin.get("/api/v1/students/?department=CSE&q=R1").json()
    assert data["count"] == 1 and admin.get("/api/v1/students/?department=MECH").json()["count"] == 0


def test_courses_api_groups_by_course(term, admin):
    data = admin.get(f"/api/v1/students/{term.id}/courses/").json()
    assert [c["course"] for c in data["courses"]] == ["Algorithms", "Algorithms Lab"]
    assert data["courses"][0]["sections"] == ["S1"] and data["courses"][0]["teachers"] == ["Dr A"]


# --- 1.8: the share page mints a signed expiring token; the raw-ID placeholder is gone ---

def _minted_token(response) -> str:
    return response.context["share_url"].rstrip("/").rsplit("/", 1)[-1]


def test_share_page_mints_a_signed_token_not_a_raw_id(term, admin):
    from scheduler.models_audit import AuditLog
    from scheduler.widget_tokens import resolve

    response = admin.get(reverse("ui:student_share", args=[term.id]))
    assert response.status_code == 200
    body = response.content.decode()
    assert f'value="/students/{term.id}/"' not in body, "raw-ID placeholder input must be gone"
    assert "/share/" in body, "the signed token link is the only link handed out"
    assert resolve(_minted_token(response)) == ("student", term.roll_number)
    assert AuditLog.objects.filter(action="student_share_mint",
                                   entity_id=term.roll_number).exists()


def test_minted_share_token_serves_the_public_page(term, admin):
    token = _minted_token(admin.get(reverse("ui:student_share", args=[term.id])))
    public = admin.get(reverse("ui:student_public", kwargs={"token": token}))
    assert public.status_code == 200
    body = public.content.decode()
    assert "Algorithms" in body
    assert term.name not in body, "the public page shows no name"


def test_linked_student_mints_their_own_share_link(term):
    from scheduler.models_version import AppUser

    user = get_user_model().objects.create_user("own-stu")
    AppUser.objects.create(user=user, name="own-stu", erp_id=term.erp_id)
    client = Client()
    client.force_login(user)
    response = client.get(reverse("ui:student_share", args=[term.id]))
    assert response.status_code == 200
    # and "my timetable" offers the path to it — the /my/ics owner-mint pattern
    mine = client.get(reverse("ui:student_own"))
    assert mine.status_code == 200
    assert reverse("ui:student_share", args=[term.id]) in mine.content.decode()


def test_foreign_student_share_is_a_bare_404(term):
    stranger = get_user_model().objects.create_user("not-stu")
    AppUser.objects.create(user=stranger, name="not-stu", erp_id="E-OTHER")
    client = Client()
    client.force_login(stranger)
    response = client.get(reverse("ui:student_share", args=[term.id]))
    assert response.status_code == 404
    assert term.roll_number not in response.content.decode()


# --- 1.9: the student lane is /api/v1/* too — marked and counted like the ninja lane ---

def test_student_api_carries_v1_marking_and_counts_usage(term, admin):
    from scheduler.models_token import ApiVersionUsage

    response = admin.get(f"/api/v1/students/{term.id}/")
    assert response.status_code == 200
    assert response.headers["Deprecation"] == "true"
    assert ApiVersionUsage.objects.get(version="v1").count == 1


def test_student_api_sunset_header_when_configured(term, admin):
    from django.test import override_settings

    with override_settings(SCHED_API_V1_SUNSET="2027-06-30"):
        response = admin.get(f"/api/v1/students/{term.id}/")
    assert response.headers["Sunset"] == "Wed, 30 Jun 2027 00:00:00 GMT"


def test_student_api_401_is_marked_but_not_counted(term):
    from scheduler.models_token import ApiVersionUsage

    response = Client().get(f"/api/v1/students/{term.id}/")
    assert response.status_code == 401
    assert response.headers["Deprecation"] == "true"
    assert not ApiVersionUsage.objects.exists()

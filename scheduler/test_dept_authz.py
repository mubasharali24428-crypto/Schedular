"""P42 — department-scoped ChangeRequest read gate (AppUser.can_view_request)."""

import pytest

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Group
from django.db import transaction
from django.test import Client, RequestFactory
from django.urls import reverse

from scheduler import views_ui
from scheduler.models import ChangeRequest, Session
from scheduler.models_assignments import Assignment
from scheduler.models_version import AppUser, TimetableVersion

User = get_user_model()

pytestmark = pytest.mark.django_db


@pytest.fixture
def migrated():
    hod_group, _ = Group.objects.get_or_create(name="hod")
    admin = User.objects.create_superuser("P42-admin", password="x")
    hod = User.objects.create_user("P42-hod")
    hod.groups.add(hod_group)
    AppUser.objects.create(user=hod, name="P42-hod", department="CSE")
    hod_empty = User.objects.create_user("P42-hod-empty")
    hod_empty.groups.add(hod_group)  # lazy profile keeps department=""
    t_linked = User.objects.create_user("P42-authA")
    AppUser.objects.create(user=t_linked, name="P42-teacherA", department="CSE")
    t_uname = User.objects.create_user("P42-teacherB")  # linked name differs
    prof = AppUser.for_user(t_uname)
    prof.name = "P42-other"
    prof.save()
    AppUser.objects.create(name="P42-mechT", department="MECH")  # unlinked row
    req_cse = ChangeRequest.objects.create(teacher="P42-teacherA")
    req_uname = ChangeRequest.objects.create(teacher="P42-teacherB")
    req_mech = ChangeRequest.objects.create(teacher="P42-mechT")
    return {"admin": admin, "hod": hod, "hod_empty": hod_empty,
            "t_linked": t_linked, "t_uname": t_uname,
            "cse": req_cse, "uname": req_uname, "mech": req_mech}


def test_admin_sees_all(migrated):
    assert AppUser.can_view_request(migrated["admin"], migrated["cse"])
    assert AppUser.can_view_request(migrated["admin"], migrated["mech"])


def test_hod_sees_own_dept_only(migrated):
    assert AppUser.can_view_request(migrated["hod"], migrated["cse"])
    assert not AppUser.can_view_request(migrated["hod"], migrated["mech"])


def test_hod_empty_dept_sees_none(migrated):
    assert not AppUser.can_view_request(migrated["hod_empty"], migrated["cse"])
    assert not AppUser.can_view_request(migrated["hod_empty"], migrated["mech"])


def test_teacher_sees_own_requests(migrated):
    assert AppUser.can_view_request(migrated["t_linked"], migrated["cse"])
    assert AppUser.can_view_request(migrated["t_uname"], migrated["uname"])


def test_cross_dept_denied(migrated):
    assert not AppUser.can_view_request(migrated["t_linked"], migrated["mech"])
    assert not AppUser.can_view_request(migrated["t_uname"], migrated["cse"])
    assert not AppUser.can_view_request(migrated["t_linked"], None)


def test_anonymous_denied(migrated):
    assert not AppUser.can_view_request(None, migrated["cse"])
    assert not AppUser.can_view_request(AnonymousUser(), migrated["cse"])


def test_department_of_none_safe(migrated):
    assert AppUser.department_of(None) == ""
    assert AppUser.department_of(User(username="P42-ghost")) == ""
    assert AppUser.department_of(migrated["hod"]) == "CSE"


# --- fix #17: the gate is wired into the views -------------------------------
# Everything above tests the predicate directly. These test the two production
# call sites that had ZERO callers of it: requests_page (the list) and
# request_decide (the mutation). The fixture rows above are reused, so these
# decide the SAME CSE/MECH rows the predicate tests use.
#
# View matrix (role x department):
#   caller              queue shows     decide own dept   decide other dept
#   admin               everything     n/a               200
#   hod (CSE)           CSE only       200               404 (existence hidden)
#   hod (no dept)       nothing        n/a               404 (fails closed)
#   teacher             own only       403 (role gate)   403 (role gate)
#   anonymous           nothing        n/a               403 (role gate)


def _client_for(user):
    client = Client()
    client.force_login(user)
    return client


def _request_for(user):
    """A GET-shaped request carrying `user`; _visible_requests only reads .user."""
    request = RequestFactory().get(reverse("ui:requests"))
    request.user = user
    return request


def _queue(client):
    response = client.get(reverse("ui:requests"))
    assert response.status_code == 200
    return response.content.decode()


def test_admin_queue_lists_every_department(migrated):
    body = _queue(_client_for(migrated["admin"]))
    assert "P42-teacherA" in body and "P42-mechT" in body


def test_hod_queue_lists_own_department_only(migrated):
    body = _queue(_client_for(migrated["hod"]))
    assert "P42-teacherA" in body          # CSE row, teacher AppUser dept = CSE
    assert "P42-mechT" not in body         # MECH row is not theirs to read
    assert "P42-teacherB" not in body


def test_hod_queue_without_a_department_shows_nothing(migrated):
    """Fail-closed: an unlinked profile carries department="" and matches nothing.

    The request-queue arm of the department read gate. Distinct from
    test_hod_without_a_department_sees_nothing(dept) further down, which pins
    the same fail-closed rule on ui:sessions / ui:teachers / ui:publish_page.
    """
    body = _queue(_client_for(migrated["hod_empty"]))
    assert "P42-teacherA" not in body and "P42-mechT" not in body


def test_teacher_queue_lists_own_request_only(migrated):
    body = _queue(_client_for(migrated["t_linked"]))
    assert "P42-teacherA" in body          # own: matches the linked AppUser.name
    assert "P42-mechT" not in body         # another department's teacher
    assert "P42-teacherB" not in body      # another teacher entirely


def test_anonymous_queue_is_empty(migrated):
    body = _queue(Client())
    assert "P42-teacherA" not in body and "P42-mechT" not in body


def test_hod_decides_own_department_and_gets_404_on_another(migrated):
    with transaction.atomic():
        client = _client_for(migrated["hod"])
        approved = client.post(reverse("ui:request_approve", args=[migrated["cse"].pk]))
        assert approved.status_code == 200
        migrated["cse"].refresh_from_db()
        assert migrated["cse"].status == "approved"

        denied = client.post(reverse("ui:request_approve", args=[migrated["mech"].pk]))
        assert denied.status_code == 404, "a cross-department decide must not confirm existence"
        migrated["mech"].refresh_from_db()
        assert migrated["mech"].status == "pending"
        transaction.set_rollback(True)


def test_hidden_row_and_missing_row_are_indistinguishable(migrated):
    """The 404 for a forbidden pk must match the 404 for a pk that does not exist,
    or the status code becomes an existence oracle for another department's queue."""
    client = _client_for(migrated["hod"])
    forbidden = client.post(reverse("ui:request_approve", args=[migrated["mech"].pk]))
    missing = client.post(reverse("ui:request_approve", args=[99999999]))
    assert forbidden.status_code == missing.status_code == 404
    assert forbidden.content == missing.content


def test_admin_decides_any_department(migrated):
    with transaction.atomic():
        response = _client_for(migrated["admin"]).post(
            reverse("ui:request_approve", args=[migrated["mech"].pk]))
        assert response.status_code == 200
        migrated["mech"].refresh_from_db()
        assert migrated["mech"].status == "approved"
        transaction.set_rollback(True)


def test_hod_without_a_department_cannot_decide(migrated):
    with transaction.atomic():
        response = _client_for(migrated["hod_empty"]).post(
            reverse("ui:request_approve", args=[migrated["cse"].pk]))
        assert response.status_code == 404
        migrated["cse"].refresh_from_db()
        assert migrated["cse"].status == "pending"
        transaction.set_rollback(True)


def test_teacher_cannot_decide_even_their_own_request(migrated):
    """can_view_request lets a teacher SEE their own request, so on its own it is
    not a write gate: a teacher approving their own request is the failure mode.
    The role gate answers row-independently (own row and another row both 403), so
    the status code reveals nothing about any particular request."""
    with transaction.atomic():
        client = _client_for(migrated["t_linked"])
        own = client.post(reverse("ui:request_approve", args=[migrated["cse"].pk]))
        other = client.post(reverse("ui:request_approve", args=[migrated["mech"].pk]))
        assert own.status_code == other.status_code == 403
        assert own.content == other.content
        migrated["cse"].refresh_from_db()
        assert migrated["cse"].status == "pending"
        transaction.set_rollback(True)


def test_anonymous_cannot_decide(migrated):
    with transaction.atomic():
        response = Client().post(reverse("ui:request_approve", args=[migrated["cse"].pk]))
        assert response.status_code == 403
        migrated["cse"].refresh_from_db()
        assert migrated["cse"].status == "pending"
        transaction.set_rollback(True)


def test_list_matches_predicate_on_mixed_permissions(migrated):
    """The list filter and the single-object gate must be the same decision.

    Every row currently in the shared dev DB participates (seed rows, other
    suites' rows, this module's rows), so this is a mixed-permission dataset
    rather than three rows chosen to agree.
    """
    everyone = list(ChangeRequest.objects.all().order_by("-id"))
    assert len(everyone) >= 3
    for label, user in (("admin", migrated["admin"]),
                        ("hod", migrated["hod"]),
                        ("hod_empty_department", migrated["hod_empty"]),
                        ("teacher_linked_name", migrated["t_linked"]),
                        ("teacher_username_match", migrated["t_uname"]),
                        ("anonymous", AnonymousUser())):
        listed = views_ui._visible_requests(_request_for(user))
        expected = [c for c in everyone if AppUser.can_view_request(user, c)]
        assert listed == expected, label


def test_htmx_decide_on_a_hidden_row_redirects_to_the_own_queue(migrated):
    """Same 404 as the non-HTMX path, plus the repo's HX-Redirect convention so the
    HTMX swap lands on the caller's own (already filtered) queue instead of dying."""
    response = _client_for(migrated["hod"]).post(
        reverse("ui:request_approve", args=[migrated["mech"].pk]), HTTP_HX_REQUEST="true")
    assert response.status_code == 404 and response["HX-Redirect"] == reverse("ui:requests")


def _flag(client, teacher):
    """POST the flag form as `client`, claiming to be `teacher`; returns new rows."""
    before = set(ChangeRequest.objects.values_list("pk", flat=True))
    response = client.post(reverse("ui:request_create"), {
        "teacher": teacher, "day": "1", "start": "09:00",
        "duration": "60", "reason": "other"})
    assert response.status_code == 302
    return [c for c in ChangeRequest.objects.all() if c.pk not in before]


def test_teacher_files_a_request_only_as_themselves(migrated):
    """`teacher` is free text on the form. Unpinned, a caller files a row into
    another department's queue under someone else's name: invisible to its nominal
    owner (the predicate matches the caller's own name) and unresolvable by that
    department's HOD. Admin/HOD keep filing on a teacher's behalf — the form is
    prefilled from a placement, which is the legitimate use."""
    with transaction.atomic():
        created = _flag(_client_for(migrated["t_linked"]), "P42-victim")
        assert len(created) == 1 and created[0].teacher == "P42-teacherA"
        assert not ChangeRequest.objects.filter(teacher="P42-victim").exists()
        on_behalf = _flag(_client_for(migrated["hod"]), "P42-teacherA")
        assert len(on_behalf) == 1 and on_behalf[0].teacher == "P42-teacherA"
        transaction.set_rollback(True)


def test_decide_still_rejects_get(migrated):
    response = _client_for(migrated["admin"]).get(
        reverse("ui:request_approve", args=[migrated["cse"].pk]))
    assert response.status_code == 405


# =============================================================================
# P42 residual — the three read paths can_view_request cannot gate
# =============================================================================
# can_view_request answers "is this change request yours?". A Session, an
# AppUser row and a TimetableVersion carry a department code and nothing
# personal, so the gate for them is AppUser.can_view_department(user, dept):
# admin -> every department, hod/teacher -> their own, empty on either side ->
# False. Everything below is the second half of that fix: the predicate, and
# the three list views that were leaking across department boundaries.
#
# Marker discipline: every assertion is on a marker this fixture owns. A test
# that passes because somebody ELSE's row happened to be visible is not a test.
#
# DP is deliberately not a "P42-" prefix, so the two fixtures' markers stay
# distinguishable in the shared database they both write to within a test.

DP = "DPT-"


@pytest.fixture
def dept():
    """Users in four departments plus one per empty/unmapped combination.

    Function-scoped on pytest-django's `django_db`: the rows live for the one test
    that asks for them and the outer transaction rolls them back afterwards, so
    the prefix-filter teardown this fixture used to carry is gone. Per-test writes
    below still stay inside transaction.atomic() + set_rollback(True), which is
    the pattern scheduler/test_session_dept.py uses: a write must not be visible
    to the assertion that runs after it, not merely undone at teardown.
    """
    hod_group, _ = Group.objects.get_or_create(name="hod")
    admin = User.objects.create_superuser(DP + "admin", password="x")

    hod_cse, hod_mech, hod_none = (User.objects.create_user(DP + n)
                                   for n in ("hodCSE", "hodMECH", "hodNone"))
    for user in (hod_cse, hod_mech, hod_none):
        user.groups.add(hod_group)
    AppUser.objects.create(user=hod_cse, name=DP + "hodCSE", role="hod", department="CSE")
    AppUser.objects.create(user=hod_mech, name=DP + "hodMECH", role="hod", department="MECH")
    # hod_none keeps the lazy profile: department "".

    t_cse, t_mech, t_none = (User.objects.create_user(DP + n)
                             for n in ("tCSE", "tMECH", "tNone"))
    AppUser.objects.create(user=t_cse, name=DP + "cseTeacher", role="teacher",
                           department="CSE", erp_id=DP + "ERP-CSE")
    AppUser.objects.create(user=t_mech, name=DP + "mechTeacher", role="teacher",
                           department="MECH", erp_id=DP + "ERP-MECH")
    AppUser.objects.create(user=t_none, name=DP + "noneTeacher", role="teacher",
                           department="", erp_id=DP + "ERP-NONE")
    # An AppUser row whose ROLE is hod: never on the teachers page, department
    # aside. Pins that the role filter still runs after the department one.
    AppUser.objects.create(name=DP + "cseHod", role="hod", department="CSE")

    def session(code, dept_code):
        return Session.objects.create(code=code, course=code + "-Course", duration_min=60,
                                      section_ids=[code + "-SEC"], combined_strength=30,
                                      dept=dept_code)

    s_cse = session(DP + "S-CSE", "CSE")
    s_mech = session(DP + "S-MECH", "MECH")
    s_mixed = session(DP + "S-MIXED", None)   # sections span departments
    s_blank = session(DP + "S-BLANK", "")     # mapped to nothing at all

    # published versions are created as drafts and flipped after their rows are
    # seeded — the D2 model guard (audit fix) refuses Assignment writes on a
    # published version.
    versions = {key: TimetableVersion.objects.create(semester=DP + "TERM", department=dept_code,
                                                     state="draft")
                for key, (dept_code, state) in {
                    "cse_draft": ("CSE", "draft"), "mech_draft": ("MECH", "draft"),
                    "cse_pub": ("CSE", "published"),
                    "mech_pub": ("MECH", "published")}.items()}
    # Its own semester: a department="" version rendered as "<semester>/" would
    # otherwise be indistinguishable from a "<semester>/CSE" marker.
    versions["blank_draft"] = TimetableVersion.objects.create(
        semester=DP + "BLANK", department="", state="draft")
    Assignment.objects.create(version=versions["cse_pub"], session_id=DP + "S-CSE",
                              day=0, start="09:00", end="10:00", room_id=DP + "R-CSE")
    Assignment.objects.create(version=versions["mech_pub"], session_id=DP + "S-MECH",
                              day=1, start="11:00", end="12:00", room_id=DP + "R-MECH")
    for key in ("cse_pub", "mech_pub"):
        TimetableVersion.objects.filter(pk=versions[key].pk).update(state="published")

    return {"admin": admin, "hod_cse": hod_cse, "hod_mech": hod_mech, "hod_none": hod_none,
            "t_cse": t_cse, "t_mech": t_mech, "t_none": t_none,
            "sessions": {"cse": s_cse, "mech": s_mech, "mixed": s_mixed, "blank": s_blank},
            "versions": versions}


def _page(client, name):
    response = client.get(reverse(name))
    assert response.status_code == 200, name
    return response.content.decode()


# --- the predicate ------------------------------------------------------------


def test_predicate_admin_sees_every_department(dept):
    assert AppUser.can_view_department(dept["admin"], "CSE")
    assert AppUser.can_view_department(dept["admin"], "MECH")
    assert AppUser.can_view_department(dept["admin"], "")


def test_predicate_hod_and_teacher_see_only_their_own(dept):
    for viewer in ("hod_cse", "t_cse"):
        assert AppUser.can_view_department(dept[viewer], "CSE"), viewer
        assert not AppUser.can_view_department(dept[viewer], "MECH"), viewer
    for viewer in ("hod_mech", "t_mech"):
        assert AppUser.can_view_department(dept[viewer], "MECH"), viewer
        assert not AppUser.can_view_department(dept[viewer], "CSE"), viewer


def test_predicate_fails_closed_on_an_empty_department_on_either_side(dept):
    """The case most likely to be got wrong, so it is tested from both sides.

    Viewer side: a lazy profile (hod_none) and a linked-but-unmapped profile
    (t_none) both carry department "" and are denied everything.
    Object side: "" and None are both unmapped, and only an admin may see them.
    """
    for viewer in ("hod_none", "t_none"):
        assert AppUser.department_of(dept[viewer]) == "", viewer
        for target in ("CSE", "MECH", "", None):
            assert not AppUser.can_view_department(dept[viewer], target), (viewer, target)
    for viewer in ("hod_cse", "t_cse", "hod_mech", "t_mech"):
        for target in ("", None):
            assert not AppUser.can_view_department(dept[viewer], target), (viewer, target)
    # An admin is the one role that still sees an unmapped row — it is the role
    # that can reconcile it. Pinned so a future "fail closed harder" edit to the
    # admin branch has to say so out loud.
    assert AppUser.can_view_department(dept["admin"], "")
    assert AppUser.can_view_department(dept["admin"], None)


def test_predicate_anonymous_is_denied(dept):
    for target in ("CSE", "MECH", ""):
        assert not AppUser.can_view_department(None, target), target
        assert not AppUser.can_view_department(AnonymousUser(), target), target


def test_predicate_is_exact_string_equality(dept):
    """Free-text codes, compared exactly. "CSE " is not "CSE" — no trimming."""
    assert not AppUser.can_view_department(dept["t_cse"], "CSE ")
    assert not AppUser.can_view_department(dept["t_cse"], "cse")
    assert not AppUser.can_view_department(dept["t_cse"], "CS")


def test_predicate_does_not_take_a_change_request(dept):
    """It is department-scoped, so it must NOT answer the request-shaped
    question: one department cannot see another department's data just because
    the caller could once see a request filed by one of its teachers."""
    request = ChangeRequest(teacher=DP + "cseTeacher")
    assert AppUser.can_view_request(dept["t_cse"], request)
    assert not AppUser.can_view_department(dept["t_mech"], "CSE")


# --- 1. a teacher in A cannot see B's sessions --------------------------------


def test_teacher_cannot_see_another_departments_sessions(dept):
    body = _page(_client_for(dept["t_cse"]), "ui:sessions")
    assert DP + "S-CSE-Course" in body
    assert DP + "S-MECH-Course" not in body
    # The HTMX partial is the same list by another route, so it is gated too.
    partial = _page(_client_for(dept["t_cse"]), "ui:sessions_partial")
    assert DP + "S-CSE-Course" in partial and DP + "S-MECH-Course" not in partial


def test_teacher_cannot_see_an_unmapped_session(dept):
    body = _page(_client_for(dept["t_cse"]), "ui:sessions")
    assert DP + "S-MIXED-Course" not in body   # dept NULL: spans departments
    assert DP + "S-BLANK-Course" not in body   # dept ""


# --- 2. a teacher cannot see another department's faculty roll -----------------


def test_teacher_cannot_see_other_departments_teacher_names_or_erp_ids(dept):
    body = _page(_client_for(dept["t_cse"]), "ui:teachers")
    assert DP + "cseTeacher" in body
    assert DP + "ERP-CSE" in body
    assert DP + "mechTeacher" not in body
    assert DP + "ERP-MECH" not in body
    assert DP + "noneTeacher" not in body       # department ""
    assert DP + "cseHod" not in body           # role=hod is not a teacher row
    partial = _page(_client_for(dept["t_cse"]), "ui:teachers_partial")
    assert DP + "cseTeacher" in partial and DP + "mechTeacher" not in partial


def test_teacher_kpi_counts_only_their_own_faculty(dept):
    """The KPI sits directly above the table; a global count would disclose the
    size of every other department and contradict the rows underneath it."""
    body = _page(_client_for(dept["t_cse"]), "ui:teachers")
    shown = int(body.split('id="kpi-teachers">')[1].split("<")[0])
    everything = AppUser.objects.filter(role="teacher").count()
    assert shown == len(views_ui.teacher_rows(dept["t_cse"]))
    assert shown < everything, "an unscoped count still discloses every other faculty"


# --- 3. an HOD sees its own department and not others -------------------------


def test_hod_sees_own_department_only(dept):
    body = _page(_client_for(dept["hod_cse"]), "ui:teachers")
    assert DP + "cseTeacher" in body and DP + "mechTeacher" not in body
    sessions = _page(_client_for(dept["hod_cse"]), "ui:sessions")
    assert DP + "S-CSE-Course" in sessions and DP + "S-MECH-Course" not in sessions


def test_hod_without_a_department_sees_nothing(dept):
    client = _client_for(dept["hod_none"])
    for name in ("ui:sessions", "ui:teachers", "ui:publish_page"):
        body = _page(client, name)
        for marker in (DP + "S-CSE", DP + "S-MECH", DP + "cseTeacher", DP + "mechTeacher",
                       DP + "TERM/"):
            assert marker not in body, (name, marker)


# --- 4. an admin sees everything ----------------------------------------------


def test_admin_sees_every_department(dept):
    body = _page(_client_for(dept["admin"]), "ui:sessions")
    for code in ("S-CSE", "S-MECH", "S-MIXED", "S-BLANK"):
        assert DP + code + "-Course" in body, code
    teachers = _page(_client_for(dept["admin"]), "ui:teachers")
    assert DP + "cseTeacher" in teachers and DP + "mechTeacher" in teachers
    publish = _page(_client_for(dept["admin"]), "ui:publish_page")
    assert DP + "TERM/CSE" in publish and DP + "TERM/MECH" in publish


# --- 5. publish_page -----------------------------------------------------------


def test_publish_page_hides_other_departments_versions_and_placements(dept):
    body = _page(_client_for(dept["t_cse"]), "ui:publish_page")
    assert DP + "TERM/CSE" in body
    assert DP + "TERM/MECH" not in body
    # The placement table reads the published snapshot, so it takes the same
    # scope -- otherwise this page would filter the drafts and then publish
    # whichever department happened to publish last.
    assert DP + "S-CSE" in body and DP + "S-MECH" not in body


def test_publish_page_unmapped_department_versions_stay_admin_only(dept):
    assert DP + "BLANK/" in _page(_client_for(dept["admin"]), "ui:publish_page")
    for viewer in ("t_cse", "hod_cse", "hod_none"):
        body = _page(_client_for(dept[viewer]), "ui:publish_page")
        assert DP + "BLANK/" not in body, viewer


# --- 6. anonymous is denied ----------------------------------------------------


def test_anonymous_reads_no_departments_data(dept):
    body_sessions = _page(Client(), "ui:sessions")
    body_teachers = _page(Client(), "ui:teachers")
    body_publish = _page(Client(), "ui:publish_page")
    for body in (body_sessions, body_teachers, body_publish):
        for marker in (DP + "S-CSE", DP + "S-MECH", DP + "S-MIXED",
                       DP + "cseTeacher", DP + "mechTeacher", DP + "TERM/CSE"):
            assert marker not in body, marker


# --- 7. list filter and predicate agree, on a genuinely mixed dataset ----------

_VIEWERS = ("admin", "hod_cse", "hod_mech", "hod_none", "t_cse", "t_mech", "t_none")


def test_session_list_matches_predicate(dept):
    """Every Session row currently in the shared dev DB participates — the seeded
    CSE/MECH/ECE rows, this fixture's four, other suites' leftovers — so this is
    a mixed-department dataset, not three rows chosen to agree."""
    everyone = list(Session.objects.all().order_by("pk"))
    assert len({s.dept for s in everyone}) >= 3, "the fixture must not be the only data"
    for label in _VIEWERS:
        request = _request_for(dept[label])
        listed = [s.pk for s in views_ui._visible_sessions(request).order_by("pk")]
        expected = [s.pk for s in everyone
                    if AppUser.can_view_department(dept[label], s.dept)]
        assert listed == expected, label
    listed = [s.pk for s in views_ui._visible_sessions(_request_for(AnonymousUser())).order_by("pk")]
    assert listed == []


def test_teacher_list_matches_predicate(dept):
    everyone = list(AppUser.objects.filter(role="teacher").order_by("pk"))
    assert len(everyone) >= 2
    for label in _VIEWERS:
        rows = views_ui.teacher_rows(dept[label])
        expected = [row for row in everyone
                    if AppUser.can_view_department(dept[label], row.department)]
        assert [row["id"] for row in rows] == [row.pk for row in expected], label
    assert views_ui.teacher_rows(AnonymousUser()) == []


def test_version_list_matches_predicate(dept):
    for state in ("draft", "published"):
        everyone = list(TimetableVersion.objects.filter(state=state).order_by("pk"))
        for label in _VIEWERS:
            listed = sorted(row["id"] for row in views_ui._versions(state, dept[label]))
            expected = sorted(v.pk for v in everyone
                              if AppUser.can_view_department(dept[label], v.department))
            assert listed == expected, (state, label)
        assert views_ui._versions(state, AnonymousUser()) == []


def test_the_helpers_fail_closed_on_their_default_argument(dept):
    """`teacher_rows()` / `_versions("draft")` are callable with no user (a
    P75 query-budget test in test_nplusone.py does exactly that). The default
    must resolve to no department, not to every department."""
    assert views_ui.teacher_rows() == []
    assert views_ui._versions("draft") == []
    assert views_ui._versions("published") == []


def test_department_scope_is_admin_only_when_unrestricted(dept):
    assert views_ui._department_scope(dept["admin"]) is None
    assert views_ui._department_scope(dept["hod_cse"]) == "CSE"
    assert views_ui._department_scope(dept["t_mech"]) == "MECH"
    assert views_ui._department_scope(dept["hod_none"]) == ""
    assert views_ui._department_scope(AnonymousUser()) == ""


# --- writes are rolled back, not left behind ----------------------------------


def test_a_new_department_is_invisible_to_another_department_and_leaves_no_row(dept):
    """Same decision for a row that exists only inside this test, and the row
    does not survive the test (shared dev DB, known defect fixed in a later wave)."""
    before = set(Session.objects.values_list("pk", flat=True))
    with transaction.atomic():
        Session.objects.create(code=DP + "S-TMP", course=DP + "S-TMP-Course", duration_min=60,
                               section_ids=[DP + "S-TMP-SEC"], combined_strength=30, dept="ECE")
        request = _request_for(dept["t_cse"])
        listed = [s.code for s in views_ui._visible_sessions(request)]
        assert DP + "S-TMP" not in listed, "ECE is not the CSE teacher's department"
        expected = [s.pk for s in Session.objects.all().order_by("pk")
                    if AppUser.can_view_department(dept["t_cse"], s.dept)]
        assert [s.pk for s in views_ui._visible_sessions(request).order_by("pk")] == expected
        transaction.set_rollback(True)
    assert set(Session.objects.values_list("pk", flat=True)) == before


# --- can_view_request is untouched by this change ------------------------------


def test_can_view_request_semantics_are_unchanged(dept):
    """The refactor moved its role/department/name lookups behind shared helpers.
    The name-or-username match, the HOD department equality, the admin
    short-circuit and the deny-everything default are all pinned here so a drift
    in the shared helpers cannot quietly change this gate."""
    hod_cse, t_cse, t_mech = dept["hod_cse"], dept["t_cse"], dept["t_mech"]
    with transaction.atomic():   # writes roll back: the shared dev DB stays clean
        own = ChangeRequest.objects.create(teacher=DP + "cseTeacher")
        same_dept_other_teacher = ChangeRequest.objects.create(teacher=DP + "cseHod")
        by_username = ChangeRequest.objects.create(teacher=DP + "tCSE")
        other_dept = ChangeRequest.objects.create(teacher=DP + "mechTeacher")
        blank = ChangeRequest.objects.create(teacher="")
        # teacher: own name (linked AppUser.name) OR the auth username
        assert AppUser.can_view_request(t_cse, own)
        assert AppUser.can_view_request(t_cse, by_username)
        assert not AppUser.can_view_request(t_cse, other_dept)
        assert not AppUser.can_view_request(t_mech, own)
        # hod: department equality, NOT identity — a colleague's request is visible
        assert AppUser.can_view_request(hod_cse, same_dept_other_teacher)
        assert not AppUser.can_view_request(hod_cse, other_dept)
        assert not AppUser.can_view_request(hod_cse, blank)
        # admin: everything non-None; None / anonymous / empty teacher: nothing
        assert AppUser.can_view_request(dept["admin"], other_dept)
        assert not AppUser.can_view_request(dept["admin"], None)
        assert not AppUser.can_view_request(None, own)
        assert not AppUser.can_view_request(AnonymousUser(), own)
        transaction.set_rollback(True)


def test_teacher_names_helper_still_feeds_the_flag_form(dept):
    """views_ui._teacher_names now delegates to AppUser.own_names; the flag form
    pins to the first name, so both orders and both membership tests have to
    still hold."""
    assert views_ui._teacher_names(dept["t_cse"]) == [DP + "cseTeacher", DP + "tCSE"]
    assert views_ui._teacher_names(AnonymousUser()) == []

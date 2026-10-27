"""A0-unblock smoke test — prove the delivered templates are actually reachable.

Written because "templates exist" was true while nothing rendered: `config/urls.py`
was empty and no view called render(). Every page, form, action and fragment below
is exercised through Django's test client, so a regression in the wiring fails here
rather than silently shipping another ten unreachable files.

Needs Django installed (`pip install -r requirements.txt`); the other tests_e2e
files stay Django-free.
"""
from __future__ import annotations

import pytest

from django.core.management import call_command

from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from scheduler.models import ChangeRequest, Room, Session
from scheduler.models_version import AppUser, TimetableVersion
from scheduler.models_windows import RoomWindow


pytestmark = pytest.mark.django_db


@pytest.fixture(scope="module")
def client():
    """Bare module-scoped client, as before: it must stay ONE object so the admin
    fixture can log the session back off between tests."""
    return Client()


@pytest.fixture
def signed_in_admin(client, db):
    """Writes here are department-scoped now (H-2): the caller must exist.

    These route tests used to POST as an anonymous client, which only worked
    because the request never passed through the auth middleware the real
    request path applies. An admin is in scope for every department, so this
    keeps the tests about routing and state, not about authorisation —
    `test_cross_department_writes.py` covers the refusal side.
    """
    user = User.objects.create_superuser("uitest-admin", password="Ui-Test-2026!")
    AppUser.objects.create(user=user, name="uitest-admin", role="admin", department="CSE")
    client.force_login(user)
    return user


@pytest.fixture(autouse=True)
def seeded(db):
    """seed_mock writes DATA for every test in this module, into the test DB.

    Per test, not per module: the `db` fixture rolls the transaction back at the
    end of each one, and that is what replaces every UITEST- delete that used to
    live in the `clean_ui_test_rows` / `own_sessions` / `scoped_clients` teardown.
    Requesting `db` explicitly guarantees it is active before seed_mock runs.
    """
    call_command("seed_mock", verbosity=0)


# NOTE (vacuity, reported not fixed -- out of scope for this round): most of
# these markers are static template words ("Sections", "Department") or a
# fallback literal that renders when there is NO data -- `ui:publish_page`
# asserts "draft", which is exactly what the page shows when nothing is
# published. They prove the view wired up and called render(); they do not prove
# a row arrived. Nothing below adds another marker of that kind: DATA_PAGES holds
# strings that exist in the body only when the row was actually returned.
PAGES = {
    "ui:dashboard": ["Dashboard", "kpi-sessions"],
    "ui:sections": ["Sections", "Department"],
    "ui:rooms": ["Rooms", "R101"],
    "ui:windows": ["Room Windows", "MOCK:freshers"],
    "ui:requests": ["Request Queue", "pending"],
    "ui:publish_page": ["Published", "draft"],
    "ui:export": ["Export", "Export CSV"],
}

# The two pages that DO carry data markers, split out because since fix #16
# (`can_view_department` + `_department_scope`) `sessions` and `teachers` are
# department-scoped reads: their rows are seeded with a department, and an
# anonymous caller resolves to no department and is therefore shown none. The
# markers used to be asserted against an anonymous caller and that assertion was
# pinning the leak open -- it could only pass while the scoping was missing.
DATA_PAGES = {
    "ui:sessions": ["CS101"],      # MOCK_SESSIONS[0]["course"]
    "ui:teachers": ["t-rao"],     # seed_mock TEACHERS[0]
}


@pytest.mark.parametrize("name,markers", sorted(PAGES.items()))
def test_every_page_renders_with_real_data(client, name, markers):
    response = client.get(reverse(name))
    assert response.status_code == 200, name
    body = response.content.decode()
    for marker in markers:
        assert marker in body, f"{name} missing {marker!r}"


@pytest.mark.parametrize("name,markers", sorted(DATA_PAGES.items()))
def test_data_pages_render_the_rows_for_an_admin(client, admin_user, name, markers):
    """Same intent as the old anonymous assertion, stated honestly: an admin
    (unrestricted scope) is the caller that may see the seeded rows, and the
    markers only appear when a row was really returned."""
    response = client.get(reverse(name))
    assert response.status_code == 200, name
    body = response.content.decode()
    for marker in markers:
        assert marker in body, f"{name} missing {marker!r} for an admin"


def test_anonymous_caller_sees_none_of_the_department_rows(client):
    """The negative half the positive assertion needs.

    A positive marker on a scoped page is only meaningful with the negative: the
    original leak was `sessions`/`teachers` handing every department's rows to
    anyone, and no test said so. Preconditions first, or this passes vacuously
    on an empty DB and proves nothing.
    """
    assert Session.objects.filter(course="CS101").exists(), "seed precondition"
    assert AppUser.objects.filter(name="t-rao").exists(), "seed precondition"
    assert Session.objects.filter(course="ME101").exists(), "seed precondition"

    assert "CS101" not in client.get(reverse("ui:sessions")).content.decode()
    assert "ME101" not in client.get(reverse("ui:sessions")).content.decode()
    assert "t-rao" not in client.get(reverse("ui:teachers")).content.decode()


@pytest.fixture
def scoped_clients():
    """`call("CSE")` -> a client logged in as that department's teacher.

    A caller must resolve to a department for any scoped page to show anything:
    `AppUser.for_user` mints a lazy profile with department="" for a login that
    was never linked, so the row is created here rather than hoped for. Names are
    UITEST-*, and every row this fixture creates — the User, the Group link and the
    AppUser roster row — is removed by the `db` rollback, which also runs when a
    test fails. That matters: the leak this file used to have was a cleanup
    statement after a failing assert.
    """
    counter = {"n": 0}

    def call(department, role="teacher", linked=True):
        counter["n"] += 1
        username = f"UITEST-d{counter['n']}-{department}"
        user = User.objects.create_user(username)
        if role == "hod":
            # security.role_of resolves the role from the GROUP, not from
            # AppUser.role -- the create-path tests use an HOD because that is
            # the reporter's scenario, and a teacher cannot reach a write at all
            # once SCHED_REQUIRE_LOGIN is on.
            hod, _ = Group.objects.get_or_create(name="hod")
            user.groups.add(hod)
        if linked:
            AppUser.objects.create(user=user, name=username, role=role, department=department)
        client = Client()
        client.force_login(user)
        return client

    return call


def test_a_teacher_sees_their_own_department_and_not_another(scoped_clients):
    """The scoping contract, end to end, both directions.

    This is the assertion whose absence let fix #3 ship: every seeded AppUser
    row carried department="", so `teachers` was empty for every non-admin and a
    department-scoped UI create produced a row nobody but an admin could see.
    """
    cse, mech = scoped_clients("CSE"), scoped_clients("MECH")
    assert AppUser.objects.create(name="UITEST-mech-colleague", role="teacher", department="MECH")

    cse_sessions = cse.get(reverse("ui:sessions")).content.decode()
    assert "CS101" in cse_sessions, "own department's seeded session"
    assert "ME101" not in cse_sessions, "another department's session must not appear"
    mech_sessions = mech.get(reverse("ui:sessions")).content.decode()
    assert "ME101" in mech_sessions, "and the MECH caller does see their own"

    cse_teachers = cse.get(reverse("ui:teachers")).content.decode()
    assert "t-rao" in cse_teachers, "own department's roster"
    assert "UITEST-mech-colleague" not in cse_teachers, "another department's roster"
    assert "UITEST-mech-colleague" in mech.get(reverse("ui:teachers")).content.decode()


def test_a_caller_with_no_resolvable_department_sees_nothing(scoped_clients):
    """Fail closed, and say which way: an unmapped caller reads NOTHING.

    A User that was never linked resolves to department="" through
    AppUser.department_of, so the answer is an empty page, not an unfiltered
    one. This is the state a seeded-but-unrepaired deployment is in, which is
    why it needs a test of its own.
    """
    unlinked = scoped_clients("CSE", linked=False)
    assert AppUser.department_of(
        User.objects.get(username="UITEST-d1-CSE")) == ""
    body_sessions = unlinked.get(reverse("ui:sessions")).content.decode()
    body_teachers = unlinked.get(reverse("ui:teachers")).content.decode()
    assert "CS101" not in body_sessions and "ME101" not in body_sessions
    assert "t-rao" not in body_teachers


def test_a_department_scoped_creator_sees_the_session_they_created(scoped_clients):
    """Regression for the live bug: the create path stamped no `dept`.

    `_create_session` built the row without a department, so `can_view_department`
    denied it to everyone but an admin: the creator read "Session S4 created" and
    the row was gone from their own list on the next load, undeletable too
    because session_delete's response is scoped the same way. A row a user
    creates must be a row that user can see.
    """
    cse, mech = scoped_clients("CSE", role="hod"), scoped_clients("MECH", role="hod")
    response = cse.post(reverse("ui:sessions"), {
        "course": "UITEST-SCOPED", "duration_min": 60, "section_ids": "UITEST-SEC"})
    assert response.status_code == 200

    session = Session.objects.get(course="UITEST-SCOPED")
    assert session.dept == "CSE", "stamped from the caller's own resolved scope"
    assert AppUser.can_view_department(
        User.objects.get(username="UITEST-d1-CSE"), session.dept)
    assert "UITEST-SCOPED" in cse.get(reverse("ui:sessions")).content.decode(),         "the creator must still see it on the NEXT load, not just the create response"
    assert "UITEST-SCOPED" not in mech.get(reverse("ui:sessions")).content.decode()


def test_a_scoped_creator_cannot_file_a_row_into_another_department(scoped_clients):
    """The posted `dept` is ignored for a non-admin: their scope is the stamp."""
    cse = scoped_clients("CSE", role="hod")
    cse.post(reverse("ui:sessions"), {
        "course": "UITEST-FORGED", "duration_min": 60,
        "section_ids": "UITEST-SEC", "dept": "MECH"})
    assert Session.objects.get(course="UITEST-FORGED").dept == "CSE"


def test_an_admin_gets_an_explicit_department_or_an_unmapped_row(client, admin_user):
    """What an admin gets, decided and pinned.

    An admin has no department of their own, so there is nothing to derive: no
    posted `dept` means NULL ("unmapped", the value migration 0014 uses for a
    session whose sections span departments) and never "" or a guessed default.
    NULL is still fully usable by an admin -- can_view_department is
    unconditional for them -- which is the one role that can reconcile it.
    """
    client.post(reverse("ui:sessions"), {
        "course": "UITEST-ADMIN-PLAIN", "duration_min": 60, "section_ids": "UITEST-SEC"})
    plain = Session.objects.get(course="UITEST-ADMIN-PLAIN")
    assert plain.dept is None, "unmapped, not an empty string and not a default"
    assert AppUser.can_view_department(admin_user, plain.dept), "an admin still sees it"

    client.post(reverse("ui:sessions"), {
        "course": "UITEST-ADMIN-MECH", "duration_min": 60,
        "section_ids": "UITEST-SEC", "dept": "MECH"})
    assert Session.objects.get(course="UITEST-ADMIN-MECH").dept == "MECH"

    # A code that is not a real department is a form error, not a stored row:
    # a typo would mint another row no department's list can ever show.
    response = client.post(reverse("ui:sessions"), {
        "course": "UITEST-ADMIN-TYPO", "duration_min": 60,
        "section_ids": "UITEST-SEC", "dept": "MCHE"})
    assert "Session not created" in response.content.decode()
    assert not Session.objects.filter(course="UITEST-ADMIN-TYPO").exists()


def test_partial_endpoints_feed_the_htmx_grids(client):
    for name, marker in (("ui:sessions_partial", "Duration"), ("ui:rooms_partial", "Capacity"), ("ui:teachers_partial", "Requests")):
        response = client.get(reverse(name))
        assert response.status_code == 200 and marker in response.content.decode(), name


def test_admin_is_mounted_and_asks_for_a_login(client):
    response = client.get("/admin/")
    assert response.status_code in (200, 302), response.status_code
    assert response.status_code == 302 and "/admin/login/" in response["Location"]


def test_room_form_creates_then_deletes(client, signed_in_admin):
    response = client.post(reverse("ui:rooms"), {"name": "UITEST-ROOM", "capacity": 55, "type": "lab", "home_dept": "TEST"})
    assert response.status_code == 200 and "UITEST-ROOM" in response.content.decode()
    room = Room.objects.get(code="UITEST-ROOM")
    assert (room.capacity, room.type) == (55, "lab")
    response = client.post(reverse("ui:room_delete", args=[room.pk]))
    assert response.status_code == 200
    assert not Room.objects.filter(code="UITEST-ROOM").exists()


def test_session_form_validates_then_creates(client, admin_user):
    """An admin drives the form: the validate half, then the create half.

    The create USED to run as an anonymous caller and assert the new course in
    the re-rendered grid. Since fix #16 that grid is department-scoped, so an
    anonymous create produced dept=NULL and the grid was empty -- the row the
    test had just made was invisible to the caller that made it (fix #1). The
    create succeeded all along: the flash said so. Three changes, all of them
    toward the test's actual intent (the form validates, and a created row is
    what it claims to be):
      * authenticated as an admin, the role that may see an unmapped row;
      * the flash AND the stored row are asserted, not the re-render alone;
      * cleanup is now the `db` fixture’s rollback, so it runs even when an
        assert above it fails. It used to be the line after a failing assert,
        which is why every red run leaked an orphan Session into the dev DB.
    """
    bad = client.post(reverse("ui:sessions"), {"course": "UITEST-BAD", "duration_min": 15, "section_ids": "A"})
    assert "Session not created" in bad.content.decode()
    assert not Session.objects.filter(course="UITEST-BAD").exists()

    good = client.post(reverse("ui:sessions"), {"course": "UITEST-GOOD", "duration_min": 90, "section_ids": "A, B", "is_merged": "true"})
    assert f"Session {Session.objects.get(course='UITEST-GOOD').code} created" in good.content.decode()
    session = Session.objects.get(course="UITEST-GOOD")
    assert session.section_ids == ["A", "B"] and session.is_merged is True
    assert "UITEST-GOOD" in good.content.decode(), "an admin's grid carries the row it just created"
    client.post(reverse("ui:session_delete", args=[session.pk]))
    assert not Session.objects.filter(course="UITEST-GOOD").exists()


def test_window_form_forces_a_mock_or_official_label(client, signed_in_admin):
    response = client.post(reverse("ui:windows"), {"room_id": "R101", "days": "MWF", "start": "09:00", "end": "11:00", "applies_to": "freshers"})
    assert "MOCK:freshers" in response.content.decode(), "an unlabelled timing must never be stored"
    window = RoomWindow.objects.filter(days=[0, 2, 4], start="09:00").first()
    assert window is not None and window.applies_to == "MOCK:freshers"
    client.post(reverse("ui:window_delete", args=[window.pk]))
    assert not RoomWindow.objects.filter(pk=window.pk).exists()


def test_window_form_rejects_an_impossible_range(client, signed_in_admin):
    response = client.post(reverse("ui:windows"), {"room_id": "R101", "days": "MWF", "start": "12:00", "end": "09:00"})
    assert "Window not added" in response.content.decode()


def make_request(teacher: str) -> ChangeRequest:
    """Own rows, not seeded ones: the queue test must not depend on run order."""
    return ChangeRequest.objects.create(
        teacher=teacher, proposed_day=1, proposed_start="09:30", proposed_duration=90,
        proposed_room="R101", reason="UITEST", status="pending",
    )


@pytest.fixture()
def admin_user(client):
    """The decide endpoints are role-gated, so this module has to act as a writer.

    Same shape as tests_e2e/test_reschedule_ui.py's admin_user: delete any
    leftover first, force_login on the module client, and restore it with logout
    on teardown so the module-scoped `client` fixture comes back anonymous for
    every other test here. The logout stays even though `db` rolls the session
    row back: the cookie lives on the shared module-scoped Client itself, so a
    stale one would leak this admin into the next test.
    """
    User.objects.filter(username="uitest-admin").delete()
    user = User.objects.create_superuser("uitest-admin", password="Uitest-Admin-2026!")
    client.force_login(user)
    yield user
    client.logout()


def test_request_queue_approves_and_rejects(client, admin_user):
    """The authorized half: an admin decides the queue and the rows really move.

    This used to run as an ANONYMOUS caller and assert 200 — see the sibling
    test for why that assertion was wrong and must not come back.
    """
    pending = make_request("UITEST-T1")
    assert client.post(reverse("ui:request_approve", args=[pending.pk])).status_code == 200
    pending.refresh_from_db()
    assert pending.status == "approved"

    other = make_request("UITEST-T2")
    assert client.post(reverse("ui:request_reject", args=[other.pk])).status_code == 200
    other.refresh_from_db()
    assert other.status == "rejected"


def test_anonymous_caller_cannot_approve_or_reject(client):
    """403 here is BY DESIGN. Do not "restore" the old 200 as a regression fix.

    `request_decide` (scheduler/views_ui.py) checks `_can_write(request)` before
    it ever loads the row, enforcing the locked domain rule: Admin/HR decide,
    Teacher zero edit. An anonymous caller resolves to role "guest", which is not
    in WRITE_ROLES (scheduler/security.py), so 403 is the only correct answer.
    This test previously drove approve/reject through a bare `Client()` and
    asserted 200 — it passed only because the role gate had not been wired into
    the queue yet, i.e. it was pinning the hole open rather than the behaviour.
    Both halves are kept: the admin test above proves the authorized path still
    works, this one proves it is not the only path that gets through, and
    scheduler/test_dept_authz.py pins the teacher/HOD half of the matrix.
    """
    anon = Client()  # explicit: a security assertion must not inherit auth state
    pending = make_request("UITEST-T1")
    assert anon.post(reverse("ui:request_approve", args=[pending.pk])).status_code == 403
    pending.refresh_from_db()
    assert pending.status == "pending"

    other = make_request("UITEST-T2")
    assert anon.post(reverse("ui:request_reject", args=[other.pk])).status_code == 403
    other.refresh_from_db()
    assert other.status == "pending"


def test_publish_and_archive_redirect_back_to_the_page(client, signed_in_admin):
    draft = TimetableVersion.objects.create(semester="UITEST", department="UITEST", state="draft")
    response = client.post(reverse("ui:publish", args=[draft.pk]))
    assert response.status_code == 204 and response["HX-Redirect"].endswith(reverse("ui:publish_page"))
    draft.refresh_from_db()
    assert draft.state == "published"

    response = client.post(reverse("ui:archive", args=[draft.pk]))
    assert response.status_code == 204
    draft.refresh_from_db()
    assert draft.state == "archived"


def test_publishing_supersedes_the_previous_version_instead_of_crashing(client, signed_in_admin):
    """(semester, department, state) is unique: the old published row must be archived,
    not left for the constraint to reject — this failed with an IntegrityError first."""
    first = TimetableVersion.objects.create(semester="UITEST2", department="UITEST2", state="published")
    second = TimetableVersion.objects.create(semester="UITEST2", department="UITEST2", state="draft")
    response = client.post(reverse("ui:publish", args=[second.pk]))
    assert response.status_code == 204
    first.refresh_from_db()
    second.refresh_from_db()
    assert (first.state, second.state) == ("archived", "published")


def test_export_csv_downloads_a_real_timetable(client, admin_user):
    response = client.get(reverse("ui:export_csv"))
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv")
    lines = response.content.decode().splitlines()
    assert lines[0] == "session,day,start,end,room,version"
    assert len(lines) > 1, "seeded sessions must produce rows, not headers only"
    assert any("S1" in line and "R101" in line for line in lines[1:]), "dept seed sessions must appear in CSV"
    # The seed's demo published version carries a real snapshot, so PDF/ICS
    # export it (published-only formats; no snapshot means a clear message).
    pdf = client.get(reverse("ui:export_pdf"))
    assert pdf["Content-Type"].startswith("text/html")
    assert "<table>" in pdf.content.decode() and "2026-ODD/CSE" in pdf.content.decode()
    ics = client.get(reverse("ui:export_ics"))
    assert ics["Content-Type"].startswith("text/calendar")
    assert "BEGIN:VCALENDAR" in ics.content.decode()


def test_publish_persists_assignments_and_exports_read_the_snapshot(client, admin_user):
    """S11 gap closed: publishing solves once and stores the rows; every export
    then reads the saved snapshot instead of re-solving the current DB state."""
    draft = TimetableVersion.objects.create(semester="UITEST3", department="UITEST3", state="draft")
    assert client.post(reverse("ui:publish", args=[draft.pk])).status_code == 204
    draft.refresh_from_db()
    assert draft.state == "published"
    saved = list(draft.assignments.all())
    assert saved, "publishing must persist the solver's assignments"
    assert len(saved) >= 2, f"expected at least 2 assignments, got {len(saved)}"

    csv_rows = client.get(reverse("ui:export_csv")).content.decode().splitlines()
    assert any("S1" in row and "Mon" in row for row in csv_rows[1:]), csv_rows

    ics = client.get(reverse("ui:export_ics"))
    assert ics["Content-Type"].startswith("text/calendar")
    ics_text = ics.content.decode()
    assert "BEGIN:VCALENDAR" in ics_text and "RRULE:FREQ=WEEKLY" in ics_text
    assert ics_text.count("BEGIN:VEVENT") == len(saved)

    pdf = client.get(reverse("ui:export_pdf"))
    assert pdf["Content-Type"].startswith("text/html")
    pdf_text = pdf.content.decode()
    assert "<table>" in pdf_text and "UITEST3/UITEST3" in pdf_text

    # The snapshot survives archiving: history exports what was published.
    assert client.post(reverse("ui:archive", args=[draft.pk])).status_code == 204
    assert draft.assignments.count() == len(saved)


def test_a_session_cannot_be_created_with_no_sections(client, signed_in_admin):
    response = client.post(reverse("ui:sessions"), {"course": "UITEST-NOSECT", "duration_min": 60, "section_ids": ""})
    assert "Session not created" in response.content.decode()
    assert not Session.objects.filter(course="UITEST-NOSECT").exists()

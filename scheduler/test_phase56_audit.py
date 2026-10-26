"""Independent failure-path probes for the Phase 5/6 completion claims."""
import csv
import io
import logging
from datetime import date, timedelta

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.db import DatabaseError, connection, transaction
from django.test import Client, override_settings
from django.urls import reverse
from django.urls import path

from scheduler import analytics, services
from scheduler.error_report import ErrorReportHandler
from scheduler.models import ChangeRequest, Room, Student
from scheduler.models_errors import ErrorEvent
from scheduler.models_identity import StudentIdentityLink
from scheduler.models_recurrence import Term
from scheduler.models_surface import ExamSitting
from scheduler.models_token import ApiToken
from scheduler.models_version import AppUser, TimetableVersion
from scheduler.test_phase6_surface import (
    DEPT, PREFIX, _admin, _freeze_monday, _term, _world,
)

pytestmark = pytest.mark.django_db


def _crash(request):
    raise RuntimeError("audit correlation probe")


urlpatterns = [path("crash/", _crash)]


def test_production_swap_form_and_counterpart_consent():
    _world()
    first = User.objects.create_user("first", password="x")
    second = User.objects.create_user("second", password="x")
    AppUser.objects.create(user=first, name="Prof One")
    AppUser.objects.create(user=second, name="Prof Two")
    admin = _admin()
    client = Client()
    client.force_login(first)
    with override_settings(SCHED_REQUIRE_LOGIN=True):
        page = client.get(reverse("ui:requests")).content.decode()
        form = page.split('action="/requests/swap/"')[1].split("</form>")[0]
        assert "Propose swap</button>" in form
        response = client.post(reverse("ui:swap_request"), {
            "teacher": "Spoofed", "counterpart": "Prof Two", "day": "0", "start": "09:00"})
        assert response.status_code == 302
        swap = ChangeRequest.objects.get(kind="swap")
        assert swap.teacher == "Prof One"
        assert services.visible_change_request(admin, swap.pk) is None
        with pytest.raises(services.DomainError, match="only the counterpart"):
            services.consent_swap(admin, swap.pk)
        client.force_login(second)
        assert "Consent</button>" in client.get(reverse("ui:requests")).content.decode()
        assert client.post(reverse("ui:swap_consent", args=[swap.pk])).status_code == 302
    swap.refresh_from_db()
    assert swap.counterpart_consent_at is not None


def test_production_identity_request_is_reachable_without_student_list_access():
    _world()
    student = Student.objects.get(roll_number="R60")
    user = User.objects.create_user("student-account", password="x")
    client = Client()
    client.force_login(user)
    with override_settings(SCHED_REQUIRE_LOGIN=True):
        page = client.get(reverse("ui:student_list")).content.decode()
        assert "Request link</button>" in page
        assert student.name not in page
        response = client.post(reverse("ui:student_link_request"), {"roll_number": student.roll_number})
        assert response.status_code == 302
        assert client.post(reverse("ui:student_link_request"), {"student": "bad"}).status_code == 302
    assert StudentIdentityLink.objects.filter(user=user, status="pending").exists()


@pytest.mark.parametrize("payload", [{"capacity": -1}, {"capacity": 0},
                                     {"room_type": "bogus"}, {"features": [123]}])
def test_api_invalid_room_patch_refuses_without_changes(payload):
    _world()
    user = _admin()
    _, token = ApiToken.generate(label="audit", user=user, scopes=("write",))
    client = Client()
    response = client.patch(f"/api/v2/rooms/{PREFIX}HALL", payload,
                            content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {token}")
    assert response.status_code == 400
    room = Room.objects.get(code=PREFIX + "HALL")
    assert room.capacity == 100 and room.type == "theory" and room.features == []


def test_api_invalid_session_create_rolls_back_every_write():
    _world()
    from scheduler.models import Session
    count = Session.objects.count()
    _, token = ApiToken.generate(label="audit", user=_admin(), scopes=("write",))
    response = Client().post("/api/v2/sessions", {
        "course": "invalid", "duration_min": 61, "combined_strength": 1,
        "section_ids": [PREFIX + "A"], "teacher": "T"}, content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}")
    assert response.status_code == 400 and Session.objects.count() == count


def test_error_capture_failure_does_not_poison_transaction_or_hide_retry(monkeypatch):
    cache.clear()
    record = logging.LogRecord("scheduler.audit", logging.ERROR, __file__, 1, "database error", (), None)
    with transaction.atomic():
        with monkeypatch.context() as patcher:
            patcher.setattr(ErrorEvent.objects, "create", lambda **kw: (_ for _ in ()).throw(DatabaseError("down")))
            ErrorReportHandler().emit(record)
        assert User.objects.count() >= 0
        ErrorReportHandler().emit(record)
    assert ErrorEvent.objects.filter(message="database error").count() == 1


def test_real_http_error_carries_response_request_id_and_path():
    cache.clear()
    with override_settings(ROOT_URLCONF=__name__, SCHED_REQUIRE_LOGIN=False):
        response = Client(raise_request_exception=False).get("/crash/", HTTP_X_REQUEST_ID="error-probe-123")
    row = ErrorEvent.objects.get(request_id="error-probe-123")
    assert response.status_code == row.status == 500
    assert row.path == "/crash/" and row.exc_type == "RuntimeError"
    assert response["X-Request-ID"] == row.request_id


def test_analytics_department_filter_median_and_csv_quoting():
    _world()
    from django.utils import timezone
    now = timezone.now()
    for hours in (2, 10):
        ChangeRequest.objects.create(teacher="T", status="approved", created_at=now,
                                     decided_at=now + timedelta(hours=hours))
    assert analytics.request_analytics()["median_decision"] == timedelta(hours=6)
    report = analytics.utilization_report(DEPT)
    report["teachers"] = [{"teacher": "Last, First", "minutes": 60, "blocks": 1}]
    rows = list(csv.reader(io.StringIO(analytics.utilization_csv(report))))
    assert ["teacher", "Last, First", "", "60", "1"] in rows


def test_bookings_respect_all_publications_term_dates_and_recurring_meetings():
    version, _ = _world()
    term = _term()
    other = TimetableVersion.objects.create(semester="OTHER", department="OTHER")
    TimetableVersion.objects.filter(pk=other.pk).update(state="published")
    with pytest.raises(services.DomainError, match="busy"):
        services.create_booking(None, term=term, title="clash", room_code=PREFIX + "HALL",
                                date=date(2026, 10, 5), start="09:00", end="10:00")
    with pytest.raises(services.DomainError, match="inside"):
        services.create_booking(None, term=term, title="out of range", room_code=PREFIX + "SNUG",
                                date=date(2027, 1, 1), start="14:00", end="15:00")
    from scheduler.models import Session
    term.meetings.create(code="recur", session=Session.objects.get(code=PREFIX + "S1"),
                         room=Room.objects.get(code=PREFIX + "SNUG"), days=[0],
                         start="14:00", end="15:00", start_date=term.start_date)
    with pytest.raises(services.DomainError, match="recurring meeting"):
        services.create_booking(None, term=term, title="recur clash", room_code=PREFIX + "SNUG",
                                date=date(2026, 10, 5), start="14:00", end="15:00")
    assert version


def test_cancelled_exams_release_their_room_and_student_reservation():
    _world()
    sitting = services.create_exam_sitting(None, code="cancelled", title="old",
        session_code=PREFIX + "S1", day=0, start="13:00", end="15:00", room_code=PREFIX + "HALL")
    ExamSitting.objects.filter(pk=sitting.pk).update(status="cancelled")
    services.create_exam_sitting(None, code="replacement", title="new",
        session_code=PREFIX + "S2", day=0, start="13:00", end="15:00", room_code=PREFIX + "HALL")


def test_rollover_failure_leaves_no_draft_or_shifted_events(monkeypatch):
    _world()
    def fail(*args, **kwargs):
        raise RuntimeError("audit unavailable")
    monkeypatch.setattr(services, "audit", fail)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        services.rollover_term(None, PREFIX + "SEM", DEPT, "NEW")
    assert not TimetableVersion.objects.filter(semester="NEW").exists()


def test_engine_and_weights_share_revision_and_refuse_stale_edits():
    draft = TimetableVersion.objects.create(semester="ENGINE", department=DEPT)
    old = draft.updated_at.isoformat()
    services.set_version_weights(None, draft, {}, expected_updated_at=old, engine="cpsat")
    assert draft.engine == "cpsat" and draft.updated_at.isoformat() != old
    with pytest.raises(services.DomainError, match="changed"):
        services.set_version_weights(None, draft, {}, expected_updated_at=old, engine="heuristic")
    draft.refresh_from_db()
    assert draft.engine == "cpsat"


def test_widget_is_public_under_production_gate_and_uses_students_snapshot(monkeypatch):
    _freeze_monday(monkeypatch)
    _world()
    other = TimetableVersion.objects.create(semester="OTHER", department="OTHER")
    TimetableVersion.objects.filter(pk=other.pk).update(state="published")
    from scheduler.widget_tokens import student_token
    with override_settings(SCHED_REQUIRE_LOGIN=True):
        response = Client().get(f"/widget/{student_token('R60')}.json")
    assert response.status_code == 200
    assert response.json()["count"] == 2


def test_dated_student_calendar_applies_moves_and_cancellations():
    _world()
    student = Student.objects.get(roll_number="R60")
    term = Term.objects.create(code=PREFIX + "SEM", name=PREFIX + "SEM",
                               start_date=date(2026, 10, 1), end_date=date(2026, 12, 20))
    from scheduler.models import Session
    meeting = term.meetings.create(code="calendar-recur", session=Session.objects.get(code=PREFIX + "S1"),
                                   room=Room.objects.get(code=PREFIX + "HALL"), days=[0],
                                   start="09:00", end="10:00", start_date=term.start_date)
    meeting.exceptions.create(date=date(2026, 10, 5), kind="moved", new_date=date(2026, 10, 7),
                               new_start="11:00", new_end="12:00")
    from scheduler.calendars import student_calendar_rows
    rows = student_calendar_rows(student, date(2026, 10, 5), date(2026, 10, 11))
    algebra = [r for r in rows if r["course"] == "P6 Algebra"]
    assert len(algebra) == 1 and algebra[0]["date"] == date(2026, 10, 7)
    assert algebra[0]["start"] == "11:00"
    meeting.exceptions.update(kind="cancelled")
    assert not any(r["course"] == "P6 Algebra" for r in
                   student_calendar_rows(student, date(2026, 10, 5), date(2026, 10, 11)))


@pytest.mark.parametrize("route, label", [("ui:exams_page", "Seat exam"),
                                         ("ui:bookings_page", "Book"),
                                         ("ui:blackouts_page", "Record blackout")])
def test_new_surface_submit_buttons_belong_to_their_forms(route, label):
    _world()
    client = Client()
    client.force_login(_admin())
    body = client.get(reverse(route)).content.decode()
    form = body.split(f'action="{reverse(route)}"')[1].split("</form>")[0]
    assert f">{label}</button>" in form


def test_weekly_exam_refuses_a_dated_booking_and_a_blackout():
    _world()
    term = _term()
    services.create_booking(None, term=term, title="booked", room_code=PREFIX + "SNUG",
                            date=date(2026, 10, 5), start="13:00", end="14:00")
    with pytest.raises(services.DomainError, match="busy"):
        services.create_exam_sitting(None, code="BOOKED", title="no", session_code=PREFIX + "S1",
                                     day=0, start="13:00", end="14:00", room_code=PREFIX + "SNUG")
    services.create_blackout(None, scope_kind="global", scope_value="",
                             first_date=date(2026, 10, 6), last_date=date(2026, 10, 6), reason="closed")
    with pytest.raises(services.DomainError, match="blacked out"):
        services.create_exam_sitting(None, code="CLOSED", title="no", session_code=PREFIX + "S1",
                                     day=1, start="13:00", end="14:00", room_code=PREFIX + "SNUG")


def test_timeslot_bounds_and_term_comparisons():
    from scheduler.timeslots import TermLabel, parse_hhmm
    assert parse_hhmm(-1) is None and parse_hhmm(1440) is None
    assert parse_hhmm("24:00") is None and services.minutes("09:99") is None
    assert TermLabel.parse("Fall2026") == TermLabel.parse("Fall 2026")
    fall, spring = TermLabel.parse("Fall 2026"), TermLabel.parse("Spring 2026")
    assert fall > spring and fall >= spring and spring <= fall


def test_weekgrid_keyboard_axes_execute_correctly():
    from pathlib import Path
    import shutil
    import subprocess
    executable = shutil.which("node")
    if executable is None:
        pytest.skip("Node required to execute grid keyboard handler")
    template = (Path(__file__).resolve().parents[1] / "templates/partials/weekgrid.html").read_text()
    script = template.split("<script>")[1].split("</script>")[0]
    harness = """
      const blocks = [[0, 2], [0, 6], [1, 4]].map(([col,row]) => ({
        dataset:{wgCol:String(col), wgRow:String(row)},
        classList:{contains: () => true}, focus(){document.activeElement=this;}
      }));
      let handler;
      const grid={dataset:{},querySelectorAll:()=>blocks,addEventListener:(kind,fn)=>handler=fn};
      const document={currentScript:{previousElementSibling:{querySelector:()=>grid}},activeElement:blocks[0]};
    """ + script + """
      handler({key:'ArrowRight',preventDefault(){}});
      if(document.activeElement!==blocks[2]) throw Error('right must change day');
      document.activeElement=blocks[0];
      handler({key:'ArrowDown',preventDefault(){}});
      if(document.activeElement!==blocks[1]) throw Error('down must change time');
      handler({key:'Home',preventDefault(){}});
      if(document.activeElement!==blocks[0]) throw Error('home must select earliest block');
    """
    result = subprocess.run([executable, "-e", harness], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr


@pytest.mark.django_db(transaction=True)
def test_concurrent_bookings_have_only_one_winner():
    if connection.vendor != "postgresql":
        pytest.skip("requires PostgreSQL reservation lock")
    _world()
    term = _term()
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from django.db import connections
    barrier = Barrier(2)
    def book(title):
        try:
            barrier.wait(timeout=10)
            services.create_booking(None, term=term, title=title, room_code=PREFIX + "SNUG",
                                    date=date(2026, 10, 5), start="14:00", end="15:00")
            return "booked"
        except services.DomainError:
            return "refused"
        finally:
            connections.close_all()
    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(book, ["one", "two"])) == ["booked", "refused"]


@pytest.mark.django_db(transaction=True)
def test_postgresql_rate_limit_serializes_competing_requests():
    if connection.vendor != "postgresql":
        pytest.skip("requires PostgreSQL token row lock")
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from django.db import connections
    from django.test import RequestFactory
    from scheduler.api import ApiPrincipal, _rate_limit_key
    token, _ = ApiToken.generate(label="concurrent limiter", scopes=("read",))
    barrier = Barrier(2)
    def hit(_):
        try:
            barrier.wait(timeout=10)
            return _rate_limit_key(RequestFactory().get("/"),
                ApiPrincipal(label="test", token_pk=token.pk))[1]
        finally:
            connections.close_all()
    with override_settings(SCHED_API_RATE_LIMIT=1):
        with ThreadPoolExecutor(max_workers=2) as executor:
            assert sorted(executor.map(hit, range(2))) == [False, True]


@pytest.mark.django_db(transaction=True)
def test_real_postgresql_publish_race():
    if connection.vendor != "postgresql":
        pytest.skip("requires PostgreSQL advisory locks")
    out = io.StringIO()
    call_command("pg_race_check", stdout=out)
    assert "one publish recorded" in out.getvalue() and "idempotent replay" in out.getvalue()

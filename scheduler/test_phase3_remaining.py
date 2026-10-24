from html.parser import HTMLParser
from threading import Event, Thread

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from scheduler import services
from scheduler.assignments_api import solve_and_store
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog
from scheduler.models_power import TeacherAvailability, TeacherSkill
from scheduler.models_version import AppUser, TimetableVersion
from scheduler.reschedule_api import apply as apply_repair
from scheduler.test_phase3_power import _admin, _published_world
from solver import soft

pytestmark = pytest.mark.django_db


def world():
    Room.objects.create(code="AUD-R1", capacity=100, type="theory", features=["projector"])
    Room.objects.create(code="AUD-R2", capacity=100, type="theory", features=[])
    Session.objects.create(code="AUD-A", course="C", duration_min=60,
                           teacher="T1", section_ids=["A"], combined_strength=10)
    Session.objects.create(code="AUD-B", course="D", duration_min=60,
                           teacher="T2", section_ids=["B"], combined_strength=10)
    version = TimetableVersion.objects.create(semester="AUD", department="AUD", state="draft")
    a = Assignment.objects.create(version=version, session_id="AUD-A", day=0,
                                  start="09:00", end="10:00", room_id="AUD-R1")
    b = Assignment.objects.create(version=version, session_id="AUD-B", day=0,
                                  start="09:00", end="10:00", room_id="AUD-R2")
    version.refresh_from_db()
    return version, a, b


def publish_fixture(version):
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    version.refresh_from_db()


def test_substitute_controls_are_submitted_by_the_apply_form():
    _published_world()
    services.set_skill(None, "Prof Two", "P3 Algebra", True)
    client = Client()
    client.force_login(_admin())
    response = client.post(reverse("ui:reschedule_preview"), {
        "kind": "instructor_absent", "teacher": "Prof One", "day": "0"})

    class Forms(HTMLParser):
        def __init__(self):
            super().__init__()
            self.form = None
            self.controls = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "form":
                self.form = attrs.get("action")
            if tag == "select" and attrs.get("name", "").startswith("substitute_"):
                self.controls.append((self.form, attrs.get("form")))

        def handle_endtag(self, tag):
            if tag == "form":
                self.form = None

    parser = Forms()
    parser.feed(response.content.decode())
    assert parser.controls
    assert all(action == reverse("ui:reschedule_apply") or owner
               for action, owner in parser.controls), parser.controls


def test_busy_substitute_is_refused_or_results_in_a_valid_draft():
    version, _, _ = world()
    publish_fixture(version)
    TeacherSkill.objects.create(teacher="T2", course="C")
    try:
        draft, _ = apply_repair([
            {"kind": "instructor_absent", "teacher": "T1", "day": 0, "allow_day_move": False}
        ], substitutes={"AUD-A": "T2"})
    except (services.DomainError, ValueError):
        return
    assert not services.validate_draft(draft)["hard"], services.validate_draft(draft)


def test_followup_repair_preserves_existing_substitute():
    version, a, b = world()
    b.start, b.end = "11:00", "12:00"
    b.save()
    a.substitute_teacher = "Cover"
    a.save()
    publish_fixture(version)
    draft, _ = apply_repair([])
    assert draft.assignments.get(session_id="AUD-A").substitute_teacher == "Cover"


def test_drag_move_preserves_split_part_duration():
    version, a, _ = world()
    Session.objects.filter(code="AUD-A").update(duration_min=180)
    a.part_index = 1
    a.save()
    moved = services.apply_draft_move(None, version, "AUD-A", 1, 1, "09:00", "AUD-R1")
    assert moved.end == "10:00", (moved.start, moved.end)


def test_weight_edit_advances_review_revision():
    version, _, _ = world()
    revision = version.updated_at
    services.set_version_weights(None, version, {"waste_strength": 2})
    version.refresh_from_db()
    assert version.updated_at > revision


def test_stale_draft_object_cannot_change_published_weights():
    version, _, _ = world()
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    try:
        services.set_version_weights(None, version, {"waste_strength": 2})
    except (services.DomainError, ValueError):
        return
    version.refresh_from_db()
    assert not version.weights, (version.state, version.weights)


def test_feature_mismatch_cannot_publish():
    version, _, _ = world()
    Session.objects.filter(code="AUD-B").update(required_features=["projector"])
    try:
        published, *_ = services.publish_version(version.pk)
    except services.DomainError:
        return
    assert published.state != "published", services.validate_draft(published)


def test_partial_resolve_respects_preserved_room_reservation():
    Room.objects.create(code="ONLY-LAB", capacity=100, type="lab")
    Session.objects.create(code="TARGET", course="Lab", duration_min=60,
                           teacher="T1", section_ids=["A"], combined_strength=10,
                           required_room_type="lab")
    Session.objects.create(code="FIXED", course="Other", duration_min=60,
                           teacher="T2", section_ids=["B"], combined_strength=10)
    version = TimetableVersion.objects.create(semester="PARTIAL", department="AUD")
    Assignment.objects.create(version=version, session_id="TARGET", day=1,
                              start="09:00", end="10:00", room_id="ONLY-LAB")
    Assignment.objects.create(version=version, session_id="FIXED", day=0,
                              start="08:00", end="09:00", room_id="ONLY-LAB")
    solve_and_store(version, scope={"room_type": "lab"})
    assert not services.validate_draft(version)["hard"], services.validate_draft(version)


def test_hod_cannot_modify_another_departments_availability():
    user = User.objects.create_user("aud-hod")
    user.groups.add(Group.objects.get_or_create(name="hod")[0])
    AppUser.objects.create(user=user, name="HOD", role="hod", department="OWN")
    Session.objects.create(code="FOREIGN", course="X", duration_min=60,
                           teacher="Foreign Teacher", dept="OTHER", section_ids=[], combined_strength=10)
    client = Client()
    client.force_login(user)
    response = client.post(reverse("ui:availability_page"), {
        "teacher": "Foreign Teacher", "day": 0, "start": "09:00", "end": "10:00", "kind": "avoid"})
    assert response.status_code in (403, 404) or not TeacherAvailability.objects.filter(
        teacher="Foreign Teacher").exists()


def test_compare_rejects_malformed_ids_without_a_server_error():
    client = Client(raise_request_exception=False)
    client.force_login(_admin())
    response = client.get(reverse("ui:compare_page"), {"a": "not-a-number", "b": "1"})
    assert response.status_code < 500, response.status_code


def test_honor_rate_uses_substitute_identity():
    version, a, _ = world()
    a.substitute_teacher = "Cover"
    a.save()
    TeacherAvailability.objects.create(teacher="Cover", day=0, start="09:00", end="10:00", kind="avoid")
    assert services.honor_rate("Cover", version) == 0


def test_compare_load_counts_the_actual_substitute():
    version, a, _ = world()
    a.substitute_teacher = "Cover"
    a.save()
    load = services.compare_versions(version, version)["load"]
    assert any(row["teacher"] == "Cover" for row in load), load


def test_draft_move_checks_the_actual_substitute_for_clashes():
    version, a, b = world()
    a.substitute_teacher = "T2"
    a.save()
    b.day = 1
    b.save()
    try:
        services.apply_draft_move(None, version, "AUD-A", None, 1, "09:00", "AUD-R1")
    except services.DomainError:
        return
    assert not services.validate_draft(version)["hard"], services.validate_draft(version)


def test_extra_class_preserves_its_required_features():
    version, _, _ = world()
    publish_fixture(version)
    apply_repair([{"kind": "extra_class", "session": {
        "id": "AUD-EXTRA", "course": "Extra", "duration_min": 60,
        "section_ids": ["EXTRA"], "combined_strength": 10,
        "required_features": ["projector"],
    }}])
    assert Session.objects.get(code="AUD-EXTRA").required_features == ["projector"]


def test_concurrent_profiles_do_not_share_runtime_weights():
    initial = soft.runtime_weights()
    a_ready, b_ready = Event(), Event()
    seen = {}

    def a():
        soft.set_weights({"waste_strength": 1})
        a_ready.set()
        assert b_ready.wait(3)
        seen["a"] = soft.runtime_weights()["waste_strength"]

    def b():
        assert a_ready.wait(3)
        soft.set_weights({"waste_strength": 4})
        b_ready.set()

    try:
        threads = [Thread(target=a), Thread(target=b)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(4)
        assert seen["a"] == 1, seen
    finally:
        soft.set_weights(initial)


@pytest.mark.parametrize("engine", ["heuristic", "cpsat"])
@pytest.mark.parametrize("resource", ["room", "teacher", "section"])
def test_scoped_solve_reserves_every_preserved_resource(engine, resource, monkeypatch):
    monkeypatch.setenv("SCHED_SOLVER_ENGINE", engine)
    version, a, b = world()
    Room.objects.filter(code="AUD-R1").update(type="lab")
    Session.objects.filter(code="AUD-A").update(required_room_type="lab")
    a.day = 1
    a.save()
    b.start, b.end = "08:00", "09:00"
    if resource == "room":
        b.room_id = "AUD-R1"
    elif resource == "teacher":
        Session.objects.filter(code="AUD-B").update(teacher="T1")
    else:
        Session.objects.filter(code="AUD-B").update(section_ids=["A"])
    b.save()
    preserved = (b.pk, b.day, b.start, b.end, b.room_id)
    solve_and_store(version, scope={"room_type": "lab"})
    b.refresh_from_db()
    assert (b.pk, b.day, b.start, b.end, b.room_id) == preserved
    assert not services.validate_draft(version)["hard"]


def test_weights_reject_stale_review_and_roll_back_when_audit_fails(monkeypatch):
    version, _, _ = world()
    before = version.updated_at.isoformat()
    services.set_version_weights(None, version, {"gap_strength": 2})
    with pytest.raises(services.DomainError, match="changed"):
        services.set_version_weights(None, version, {"gap_strength": 3}, expected_updated_at=before)
    current = version.updated_at

    def fail(*args, **kwargs):
        raise RuntimeError("audit failed")

    monkeypatch.setattr(services, "audit", fail)
    with pytest.raises(RuntimeError, match="audit failed"):
        services.set_version_weights(None, version, {"gap_strength": 4})
    version.refresh_from_db()
    assert version.weights == {"gap_strength": 2}
    assert version.updated_at == current


def test_draft_move_rejects_stale_review_and_rolls_back_when_audit_fails(monkeypatch):
    version, a, _ = world()
    stale = version.updated_at.isoformat()
    services.set_version_weights(None, version, {"gap_strength": 2})
    with pytest.raises(services.DomainError, match="changed"):
        services.apply_draft_move(None, version, "AUD-A", None, 1, "09:00", "AUD-R1",
                                  expected_updated_at=stale)
    current = version.updated_at

    def fail(*args, **kwargs):
        raise RuntimeError("audit failed")

    monkeypatch.setattr(services, "audit", fail)
    with pytest.raises(RuntimeError, match="audit failed"):
        services.apply_draft_move(None, version, "AUD-A", None, 1, "09:00", "AUD-R1")
    version.refresh_from_db()
    a.refresh_from_db()
    assert a.day == 0
    assert version.updated_at == current


def test_hod_can_edit_own_teacher_but_cannot_read_or_delete_foreign_windows():
    user = User.objects.create_user("aud-hod-scope")
    user.groups.add(Group.objects.get_or_create(name="hod")[0])
    AppUser.objects.create(user=user, name="HOD", role="hod", department="OWN")
    for name, dept in (("Own Teacher", "OWN"), ("Secret Teacher", "OTHER")):
        Session.objects.create(code=dept, course=dept, teacher=name, dept=dept,
                               duration_min=60, section_ids=[], combined_strength=10)
    secret = services.set_availability(None, teacher="Secret Teacher", day=0,
                                       start="09:00", end="10:00", kind="avoid")
    client = Client()
    client.force_login(user)
    assert "Secret Teacher" not in client.get(reverse("ui:availability_page")).content.decode()
    client.post(reverse("ui:availability_page"), {"action": "delete", "pk": secret.pk})
    assert TeacherAvailability.objects.filter(pk=secret.pk).exists()
    client.post(reverse("ui:availability_page"), {"teacher": "Own Teacher", "day": 0,
                "start": "09:00", "end": "10:00", "kind": "avoid"})
    assert TeacherAvailability.objects.filter(teacher="Own Teacher").exists()
    client.post(reverse("ui:skills_page"), {"teacher": "Secret Teacher", "course": "OTHER", "action": "on"})
    assert not TeacherSkill.objects.filter(teacher="Secret Teacher").exists()
    client.post(reverse("ui:skills_page"), {"teacher": "Own Teacher", "course": "OWN", "action": "on"})
    assert TeacherSkill.objects.filter(teacher="Own Teacher", course="OWN").exists()


def test_embedded_substitutes_cannot_bypass_qualification_and_absences():
    version, _, _ = world()
    publish_fixture(version)
    event = {"kind": "instructor_absent", "teacher": "T1", "day": 0,
             "allow_day_move": False, "substitutes": {"AUD-A": "Unknown"}}
    from scheduler.reschedule_api import RescheduleError

    with pytest.raises(RescheduleError, match="not qualified"):
        apply_repair([event])
    TeacherSkill.objects.create(teacher="T1", course="C")
    event["substitutes"] = {"AUD-A": "T1"}
    with pytest.raises(ValueError, match="absent"):
        apply_repair([event])
    assert TimetableVersion.objects.count() == 1


def test_substitute_selection_uses_the_matching_split_day():
    version, a, b = world()
    a.day, a.part_index = 0, 0
    a.save()
    Assignment.objects.create(version=version, session_id="AUD-A", day=2,
                              start="09:00", end="10:00", room_id="AUD-R1", part_index=1)
    b.start, b.end = "11:00", "12:00"
    b.save()
    TeacherSkill.objects.create(teacher="Cover", course="C")
    publish_fixture(version)
    draft, _ = apply_repair([{"kind": "instructor_absent", "teacher": "T1", "day": 0,
                             "allow_day_move": False}], substitutes={"AUD-A": "Cover"})
    assert draft.assignments.get(session_id="AUD-A", day=0).substitute_teacher == "Cover"
    assert draft.assignments.get(session_id="AUD-A", day=2).substitute_teacher is None


def test_weight_panel_keeps_zero_values_and_supplies_weekend_scope():
    version, _, _ = world()
    services.set_version_weights(None, version, {"home_strength": 0, "gap_strength": 0})
    client = Client()
    client.force_login(_admin())
    response = client.get(reverse("ui:draft_grid", args=[version.pk]))
    html = response.content.decode()
    assert 'name="home_strength" class="form-input" value="0.0"' in html
    assert 'name="gap_strength" class="form-input" value="0.0"' in html
    assert '<option value="6">Sun</option>' in html
    assert len(response.context["grid"]["days"]) == 7
    assert 'name="expected_updated_at"' in html


def test_rendered_repair_form_submits_the_selected_substitute():
    _published_world()
    services.set_skill(None, "Prof Two", "P3 Algebra", True)
    client = Client()
    client.force_login(_admin())
    preview = client.post(reverse("ui:reschedule_preview"), {
        "kind": "instructor_absent", "teacher": "Prof One", "day": "0"})

    class Submission(HTMLParser):
        def __init__(self):
            super().__init__()
            self.current_form = None
            self.controls = []

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "form":
                self.current_form = attrs.get("id")
            if tag in ("input", "select") and attrs.get("name"):
                self.controls.append((attrs.get("form", self.current_form), tag, attrs))

        def handle_endtag(self, tag):
            if tag == "form":
                self.current_form = None

    submission = Submission()
    submission.feed(preview.content.decode())
    form = {attrs["name"]: ("Prof Two" if tag == "select" else attrs.get("value", ""))
            for owner, tag, attrs in submission.controls if owner == "apply-repair"}
    assert form["substitute_P3-S1"] == "Prof Two"
    assert client.post(reverse("ui:reschedule_apply"), form).status_code == 302
    draft = TimetableVersion.objects.filter(state="draft").latest("pk")
    assert draft.assignments.get(session_id="P3-S1").substitute_teacher == "Prof Two"


def test_hod_draft_tools_hide_foreign_rows_and_refuse_foreign_scope():
    version, a, _ = world()
    Session.objects.filter(code="AUD-A").update(dept="AUD")
    Session.objects.filter(code="AUD-B").update(dept="OTHER", course="Confidential Foreign Course")
    user = User.objects.create_user("aud-draft-hod")
    user.groups.add(Group.objects.get_or_create(name="hod")[0])
    AppUser.objects.create(user=user, name="HOD", role="hod", department="AUD")
    client = Client()
    client.force_login(user)
    assert "Confidential" not in client.get(reverse("ui:draft_grid", args=[version.pk])).content.decode()
    assert client.post(reverse("ui:draft_move", args=[version.pk]), {
        "session_id": "AUD-B", "to_day": 1, "to_start": "11:00"}).status_code == 404
    assert client.post(reverse("ui:draft_resolve", args=[version.pk]), {
        "department": "OTHER"}).status_code == 404
    response = client.get(reverse("ui:compare_page"), {"a": version.pk, "b": version.pk})
    assert response.status_code == 200
    assert all(row["teacher"] != "T2" for row in response.context["diff"]["load"])
    a.refresh_from_db()
    assert a.day == 0


@pytest.mark.django_db(transaction=True)
def test_concurrent_moves_serialize_review_revisions():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from django.db import close_old_connections, connection

    if connection.vendor != "postgresql":
        pytest.skip("requires PostgreSQL row locks; exercised by the PostgreSQL verification run")
    version, _, _ = world()
    barrier = Barrier(2)
    revision = version.updated_at.isoformat()

    def move(day):
        close_old_connections()
        try:
            loaded = TimetableVersion.objects.get(pk=version.pk)
            barrier.wait(timeout=5)
            try:
                services.apply_draft_move(None, loaded, "AUD-A", None, day, "09:00", "AUD-R1",
                                          expected_updated_at=revision)
            except services.DomainError:
                return "stale"
            return "moved"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(move, [1, 2]))
    assert sorted(results) == ["moved", "stale"]
    assert AuditLog.objects.filter(action="draft_move").count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_weight_edits_serialize_review_revisions():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from django.db import close_old_connections, connection

    if connection.vendor != "postgresql":
        pytest.skip("requires PostgreSQL row locks; exercised by the PostgreSQL verification run")
    version, _, _ = world()
    barrier = Barrier(2)
    revision = version.updated_at.isoformat()

    def edit(value):
        close_old_connections()
        try:
            loaded = TimetableVersion.objects.get(pk=version.pk)
            barrier.wait(timeout=5)
            try:
                services.set_version_weights(None, loaded, {"gap_strength": value},
                                             expected_updated_at=revision)
            except services.DomainError:
                return "stale"
            return "saved"
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(edit, [2, 3]))
    assert sorted(results) == ["saved", "stale"]
    assert AuditLog.objects.filter(action="weights").count() == 1

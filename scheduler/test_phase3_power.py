"""Phase 3 — scheduling power tools: the skills matrix and substitutes (3.1/3.2),
the drag-drop draft editor with weights and scoped re-solve (3.3-3.6), room
feature matching (3.7), capacity waste (3.8), availability preferences (3.9)
and the what-if compare (3.10).

Service-level tests first (the contracts), then the HTTP faces.
"""
from __future__ import annotations

import pytest

from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from scheduler import services
from scheduler.assignments_api import resolve_weights, solver_request_from_db, solve_and_store
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog
from scheduler.models_power import TeacherAvailability, TeacherSkill
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion
from scheduler.reschedule_api import RescheduleError

pytestmark = pytest.mark.django_db

PREFIX = "P3-"
DEPT = PREFIX + "DEPT"


def _admin(username="p3-admin"):
    user = User.objects.create_user(username, password="x")
    user.groups.add(Group.objects.get_or_create(name="admin")[0])
    user.is_staff = True
    user.save()
    return user


def _seed_rooms():
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT, "features": ["projector"]})
    Room.objects.get_or_create(code=PREFIX + "SNUG", defaults={
        "capacity": 30, "type": "theory", "home_dept": DEPT})
    Room.objects.get_or_create(code=PREFIX + "LAB", defaults={
        "capacity": 40, "type": "lab", "home_dept": DEPT, "features": ["fume_hood"]})


def _seed_sessions():
    _seed_rooms()
    for code, semester in ((PREFIX + "A", PREFIX + "SEM"), (PREFIX + "B", PREFIX + "SEM"),
                           (PREFIX + "C", PREFIX + "SEM")):
        Section.objects.get_or_create(code=code, semester=semester, defaults={"department": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": "P3 Algebra", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "A"], "teacher": "Prof One", "dept": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S2", defaults={
        "course": "P3 Physics", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "B"], "teacher": "Prof Two", "dept": DEPT})
    Session.objects.get_or_create(code=PREFIX + "LABS", defaults={
        "course": "P3 Chem Lab", "duration_min": 60, "combined_strength": 10,
        "section_ids": [PREFIX + "C"], "teacher": "Prof Two", "dept": DEPT,
        "required_room_type": "lab", "required_features": ["fume_hood"]})


def _published_world() -> TimetableVersion:
    """Draft-first fixture (published snapshots are immutable): seed rows while
    draft, then flip. Prof One Mon 09:00 HALL, Prof Two Mon 10:00 SNUG."""
    _seed_rooms()
    _seed_sessions()
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM", department=DEPT, state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "HALL")
    Assignment.objects.create(version=version, session_id=PREFIX + "S2", day=0,
                              start="10:00", end="11:00", room_id=PREFIX + "SNUG")
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    version.refresh_from_db()
    return version


def _draft_world() -> TimetableVersion:
    """A draft with three placed blocks, for drag-drop/weights/resolve. S1
    carries a required feature its own room has and the snug room does not."""
    _seed_rooms()
    _seed_sessions()
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM", department=DEPT, state="draft")
    Session.objects.filter(code=PREFIX + "S1").update(required_features=["projector"])
    Assignment.objects.create(version=version, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "HALL")
    Assignment.objects.create(version=version, session_id=PREFIX + "S2", day=0,
                              start="10:00", end="11:00", room_id=PREFIX + "SNUG")
    Assignment.objects.create(version=version, session_id=PREFIX + "LABS", day=1,
                              start="09:00", end="10:00", room_id=PREFIX + "LAB")
    return version


# --- 3.1 skills ---------------------------------------------------------------

def test_set_skill_grants_revokes_and_audits():
    services.set_skill(None, "Prof One", "P3 Algebra", True)
    assert services.qualified_teachers("P3 Algebra") == ["Prof One"]
    services.set_skill(None, "Prof Two", "P3 Algebra", True)
    assert services.qualified_teachers("P3 Algebra") == ["Prof One", "Prof Two"]
    services.set_skill(None, "Prof One", "P3 Algebra", False)
    assert services.qualified_teachers("P3 Algebra") == ["Prof Two"]
    actions = list(AuditLog.objects.order_by("id").values_list("action", flat=True))
    assert "create" in actions and "delete" in actions


def test_set_skill_requires_both_sides():
    with pytest.raises(services.DomainError):
        services.set_skill(None, "", "P3 Algebra", True)


def test_skills_audit_flags_unqualified_blocks_on_the_published_snapshot():
    _published_world()  # nobody holds any skill yet
    report = services.skills_audit()
    assert report["total"] == 2
    assert report["unqualified"] == 2
    services.set_skill(None, "Prof One", "P3 Algebra", True)
    report = services.skills_audit()
    assert report["unqualified"] == 1
    qualified = [row for row in report["rows"] if row["qualified"]]
    assert qualified[0]["session_id"] == PREFIX + "S1"


def test_skills_page_renders_matrix_and_audit():
    _admin()
    _published_world()
    client = Client()
    client.force_login(User.objects.get(username="p3-admin"))
    response = client.get(reverse("ui:skills_page"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "Prof One" in body and "P3 Algebra" in body


def test_skills_page_post_is_write_gated():
    _admin()
    user = User.objects.create_user("p3-teacher")
    client = Client()
    client.force_login(user)
    response = client.post(reverse("ui:skills_page"), {"teacher": "Prof One", "course": "X"})
    assert response.status_code == 403
    assert not TeacherSkill.objects.exists()


# --- 3.2 substitutes ----------------------------------------------------------

def _absent_event(day=0):
    return {"kind": "instructor_absent", "teacher": "Prof One", "day": day,
            "allow_day_move": False}


def test_substitute_suggestions_list_qualified_free_first():
    _published_world()
    services.set_skill(None, "Prof Two", "P3 Algebra", True)
    plan = {"assignments": [
        {"session_id": PREFIX + "S2", "day": 0, "start": "10:00", "end": "11:00",
         "room_id": PREFIX + "SNUG"}],
        "changes": [{"session_id": PREFIX + "S1", "action": "unplaced",
                     "from": {"day": 0, "start": "09:00", "end": "10:00",
                              "room_id": PREFIX + "HALL"}, "to": None, "reason": "absent"}]}
    suggestions = services.substitute_suggestions([_absent_event()], plan)
    assert len(suggestions) == 1
    entry = suggestions[0]
    assert entry["session_id"] == PREFIX + "S1"
    candidates = {c["teacher"]: c["free"] for c in entry["candidates"]}
    assert candidates == {"Prof Two": True}  # qualified and free at Mon 09:00


def test_substitute_suggestions_mark_busy_candidates():
    _published_world()
    services.set_skill(None, "Prof Two", "P3 Algebra", True)
    plan = {"assignments": [
        # Prof Two placed OVERLAPPING the unplaced block's slot -> busy
        {"session_id": PREFIX + "S2", "day": 0, "start": "09:30", "end": "10:30",
         "room_id": PREFIX + "SNUG"}],
        "changes": [{"session_id": PREFIX + "S1", "action": "unplaced",
                     "from": {"day": 0, "start": "09:00", "end": "10:00",
                              "room_id": PREFIX + "HALL"}, "to": None, "reason": "absent"}]}
    candidates = services.substitute_suggestions([_absent_event()], plan)[0]["candidates"]
    assert candidates[0] == {"teacher": "Prof Two", "free": False}


def test_apply_with_qualified_substitute_keeps_the_block_in_place():
    version = _published_world()
    services.set_skill(None, "Prof Two", "P3 Algebra", True)
    draft, stats = services.apply_reschedule([_absent_event()], substitutes={
        PREFIX + "S1": "Prof Two"})
    assert draft.state == "draft" and draft.pk != version.pk
    row = draft.assignments.get(session_id=PREFIX + "S1")
    assert row.substitute_teacher == "Prof Two"
    assert (row.day, row.start, row.room_id) == (0, "09:00", PREFIX + "HALL")
    # published snapshot untouched
    assert version.assignments.get(session_id=PREFIX + "S1").substitute_teacher is None


def test_apply_refuses_unqualified_substitute():
    _published_world()
    with pytest.raises(RescheduleError) as excinfo:
        services.apply_reschedule([_absent_event()], substitutes={
            PREFIX + "S1": "Prof Random"})
    assert "not qualified" in str(excinfo.value)


def test_apply_refuses_substitute_for_unknown_session():
    _published_world()
    with pytest.raises(RescheduleError) as excinfo:
        services.apply_reschedule([_absent_event()], substitutes={"NOPE-1": "Prof Two"})
    assert "unknown or unplaced" in str(excinfo.value)


def test_reschedule_preview_offers_and_apply_persists_substitutes():
    _admin()
    _published_world()
    services.set_skill(None, "Prof Two", "P3 Algebra", True)
    client = Client()
    client.force_login(User.objects.get(username="p3-admin"))
    preview = client.post(reverse("ui:reschedule_preview"), {
        "kind": "instructor_absent", "teacher": "Prof One", "day": "0"})
    body = preview.content.decode()
    assert "Qualified substitutes" in body and "Prof Two" in body
    response = client.post(reverse("ui:reschedule_apply"), {
        "kind": "instructor_absent", "teacher": "Prof One", "day": "0",
        f"substitute_{PREFIX}S1": "Prof Two"}, follow=True)
    assert response.status_code == 200
    draft = TimetableVersion.objects.order_by("-id").first()
    assert draft.assignments.get(session_id=PREFIX + "S1").substitute_teacher == "Prof Two"


# --- 3.4/3.5 weights ----------------------------------------------------------

def test_set_version_weights_validates_stores_audits():
    version = _draft_world()
    cleaned = services.set_version_weights(None, version, {
        "home_strength": 2.0, "teacher_buffer_min": 30, "waste_strength": 1.5})
    assert cleaned == {"home_strength": 2.0, "teacher_buffer_min": 30, "waste_strength": 1.5}
    version.refresh_from_db()
    assert version.weights["home_strength"] == 2.0
    assert AuditLog.objects.filter(action="weights").exists()


def test_set_version_weights_refuses_bad_keys_and_published_versions():
    version = _draft_world()
    with pytest.raises(services.DomainError):
        services.set_version_weights(None, version, {"typo": 1.0})
    published = _published_world()
    with pytest.raises(services.DomainError):
        services.set_version_weights(None, published, {"home_strength": 2.0})


def test_resolve_weights_fills_defaults_and_ignores_junk():
    version = _draft_world()
    services.set_version_weights(None, version, {"gap_strength": 3.0})
    resolved = resolve_weights(version)
    assert resolved["gap_strength"] == 3.0
    assert resolved["home_strength"] == 1.0 and resolved["waste_strength"] == 0.0


def test_draft_weights_view_saves_preset_and_fields():
    _admin()
    version = _draft_world()
    client = Client()
    client.force_login(User.objects.get(username="p3-admin"))
    response = client.post(reverse("ui:draft_weights", args=[version.pk]), {"profile": "compact_teacher_day"})
    assert response.status_code == 200
    version.refresh_from_db()
    assert version.weights == {"gap_strength": 4.0}
    response = client.post(reverse("ui:draft_weights", args=[version.pk]), {
        "home_strength": "2.5", "teacher_buffer_min": "30"})
    version.refresh_from_db()
    assert version.weights == {"home_strength": 2.5, "teacher_buffer_min": 30}
    response = client.post(reverse("ui:draft_weights", args=[version.pk]), {"home_strength": "loud"})
    assert b"must be a number" in response.content
    response = client.post(reverse("ui:draft_weights", args=[version.pk]), {"profile": "nope"})
    assert b"unknown profile" in response.content


def test_solve_and_store_applies_weights_and_restores_the_runtime():
    version = _draft_world()
    services.set_version_weights(None, version, {"home_strength": 0.0})
    from scheduler.assignments_api import runtime_weights
    before = runtime_weights()
    solve_and_store(version)
    assert runtime_weights() == before  # no strength leaks into later solves
    assert version.assignments.exists()


# --- 3.6 scoped re-solve ------------------------------------------------------

def test_scoped_resolve_by_day_leaves_other_days_rows_alone():
    version = _draft_world()
    # a block on Tuesday owned by a session NOT placed on Monday: the day scope
    # must not touch it
    Session.objects.get_or_create(code=PREFIX + "X3", defaults={
        "course": "P3 X", "duration_min": 60, "combined_strength": 5,
        "section_ids": [PREFIX + "B"], "teacher": "Prof Two", "dept": DEPT})
    Assignment.objects.create(version=version, session_id=PREFIX + "X3", day=1,
                              start="09:00", end="10:00", room_id=PREFIX + "SNUG")
    placed, conflicts = solve_and_store(version, scope={"day": 0})
    assert placed >= 1 and conflicts == 0
    tuesday = version.assignments.get(session_id=PREFIX + "X3")
    assert (tuesday.day, tuesday.start, tuesday.room_id) == (1, "09:00", PREFIX + "SNUG")
    assert version.assignments.filter(session_id=PREFIX + "S1").exists()
    assert version.assignments.filter(session_id=PREFIX + "S2").exists()


def test_scoped_resolve_by_room_type_and_empty_scope():
    version = _draft_world()
    placed, _ = solve_and_store(version, scope={"room_type": "lab"})
    assert placed == 1  # only the lab session demands a lab
    assert version.assignments.get(session_id=PREFIX + "LABS").room_id == PREFIX + "LAB"
    with pytest.raises(ValueError):
        solve_and_store(version, scope={"day": 6})  # nothing placed on Sunday


def test_scoped_resolve_by_department_keeps_other_depts_rows():
    version = _draft_world()
    placed, _ = solve_and_store(version, scope={"department": DEPT})
    assert placed >= 2
    assert version.assignments.filter(session_id=PREFIX + "S1").exists()


def test_draft_resolve_view_renders_the_refreshed_grid():
    _admin()
    version = _draft_world()
    client = Client()
    client.force_login(User.objects.get(username="p3-admin"))
    response = client.post(reverse("ui:draft_resolve", args=[version.pk]), {"day": "0"})
    assert response.status_code == 200
    assert b"Re-solved" in response.content


# --- 3.3 drag-drop draft editing ----------------------------------------------

def test_check_draft_move_accepts_legal_and_refuses_overlapping():
    version = _draft_world()
    ok, reason = services.check_draft_move(version, PREFIX + "S1", None, 0, "11:00", PREFIX + "HALL")
    assert (ok, reason) == (True, None)
    # S2 already sits 10:00-11:00 in SNUG: the room overlaps
    ok, reason = services.check_draft_move(version, PREFIX + "S1", None, 0, "10:00", PREFIX + "SNUG")
    assert ok is False and "rejected" in reason


def test_check_draft_move_enforces_features_and_grid():
    version = _draft_world()
    # SNUG has no projector; S1 demands one -> hard feature mismatch
    ok, reason = services.check_draft_move(version, PREFIX + "S1", None, 2, "14:00", PREFIX + "SNUG")
    assert ok is False and "feature_mismatch" in reason
    ok, reason = services.check_draft_move(version, PREFIX + "S1", None, 0, "08:15", PREFIX + "HALL")
    assert ok is False and "grid" in reason


def test_apply_draft_move_writes_and_audits():
    version = _draft_world()
    row = services.apply_draft_move(None, version, PREFIX + "S1", None, 2, "14:00", PREFIX + "HALL")
    assert (row.day, row.start, row.end, row.room_id) == (2, "14:00", "15:00", PREFIX + "HALL")
    entry = AuditLog.objects.filter(action="draft_move").first()
    assert entry is not None and entry.note.endswith(PREFIX + "HALL")


def test_apply_draft_move_refuses_published_and_unknown_blocks():
    published = _published_world()
    with pytest.raises(services.DomainError):
        services.apply_draft_move(None, published, PREFIX + "S1", None, 2, "14:00", PREFIX + "HALL")
    draft = _draft_world()
    with pytest.raises(services.DomainError):
        services.apply_draft_move(None, draft, "GHOST", None, 2, "14:00", PREFIX + "HALL")


def test_draft_move_view_swaps_the_fragment():
    _admin()
    version = _draft_world()
    client = Client()
    client.force_login(User.objects.get(username="p3-admin"))
    response = client.post(reverse("ui:draft_move", args=[version.pk]), {
        "session_id": PREFIX + "S1", "part_index": "", "to_day": "2", "to_start": "14:00"})
    assert response.status_code == 200
    assert b"draft-grid-root" in response.content
    # the moved row landed (end computed from the session duration)
    row = version.assignments.get(session_id=PREFIX + "S1")
    assert (row.day, row.start) == (2, "14:00")
    # an unknown block renders the reason instead of a 500
    response = client.post(reverse("ui:draft_move", args=[version.pk]), {
        "session_id": "GHOST", "part_index": "", "to_day": "2", "to_start": "14:00"})
    assert "no such block" in response.content.decode()


def test_draft_grid_page_is_dept_scoped():
    _admin()
    version = _draft_world()
    client = Client()
    client.force_login(User.objects.get(username="p3-admin"))
    assert client.get(reverse("ui:draft_grid", args=[version.pk])).status_code == 200
    outsider = User.objects.create_user("p3-outsider")
    AppUser.objects.create(name="p3-outsider", role="teacher", user=outsider, department="ELSEWHERE")
    client2 = Client()
    client2.force_login(outsider)
    assert client2.get(reverse("ui:draft_grid", args=[version.pk])).status_code == 404


# --- 3.10 what-if compare -----------------------------------------------------

def test_compare_versions_reports_moves_and_load_deltas():
    a = _draft_world()
    b = TimetableVersion.objects.create(semester=PREFIX + "SEM", department=DEPT, state="draft")
    Assignment.objects.create(version=b, session_id=PREFIX + "S1", day=3,
                              start="09:00", end="10:00", room_id=PREFIX + "SNUG")
    diff = services.compare_versions(a, b)
    assert len(diff["moves"]) == 1
    assert "SNUG" in diff["moves"][0]["now"]
    loads = {row["teacher"]: row["delta"] for row in diff["load"]}
    # a carries 2 blocks for Prof Two (S2 + LABS), b carries none
    assert loads == {"Prof One": 0, "Prof Two": -2}


def test_compare_page_renders_the_diff():
    _admin()
    a = _draft_world()
    b = TimetableVersion.objects.create(semester=PREFIX + "SEM", department=DEPT, state="draft")
    Assignment.objects.create(version=b, session_id=PREFIX + "S1", day=3,
                              start="09:00", end="10:00", room_id=PREFIX + "SNUG")
    client = Client()
    client.force_login(User.objects.get(username="p3-admin"))
    response = client.get(reverse("ui:compare_page"), {"a": a.pk, "b": b.pk})
    assert response.status_code == 200
    assert b"moved" in response.content


# --- 3.9 availability ---------------------------------------------------------

def test_set_availability_validates_and_deduplicates():
    window = services.set_availability(None, teacher="Prof One", day=0,
                                       start="08:00", end="10:00", kind="avoid")
    services.set_availability(None, teacher="Prof One", day=0,
                              start="08:00", end="10:00", kind="avoid")  # no-op duplicate
    assert TeacherAvailability.objects.count() == 1
    with pytest.raises(services.DomainError):
        services.set_availability(None, teacher="Prof One", day=0,
                                  start="10:00", end="09:00", kind="avoid")
    with pytest.raises(services.DomainError):
        services.set_availability(None, teacher="Prof One", day=0,
                                  start="07:00", end="09:00", kind="avoid")
    services.delete_availability(None, window.pk)
    assert TeacherAvailability.objects.count() == 0


def test_honor_rate_counts_blocks_dodging_avoided_windows():
    _published_world()
    services.set_availability(None, teacher="Prof One", day=0, start="08:00", end="12:00", kind="avoid")
    # Prof One's only block is Mon 09:00-10:00 -> inside the avoided window
    assert services.honor_rate("Prof One") == 0
    services.delete_availability(None, TeacherAvailability.objects.first().pk)
    services.set_availability(None, teacher="Prof One", day=4, start="08:00", end="10:00", kind="avoid")
    assert services.honor_rate("Prof One") == 100


def test_honor_rate_is_none_without_prefs_or_blocks():
    _published_world()
    assert services.honor_rate("Prof One") is None  # no avoid rows
    services.set_availability(None, teacher="Prof Nobody", day=0, start="08:00", end="09:00", kind="avoid")
    assert services.honor_rate("Prof Nobody") is None  # no blocks


def test_solver_request_carries_availability_windows():
    _seed_rooms()
    _seed_sessions()
    services.set_availability(None, teacher="Prof One", day=0, start="08:00", end="10:00", kind="avoid")
    services.set_availability(None, teacher="Prof One", day=1, start="15:00", end="16:00", kind="prefer")
    payload = solver_request_from_db()
    owned = next(s for s in payload["sessions"] if s["id"] == PREFIX + "S1")
    # raw HH:MM windows; normalize_session converts to minutes at solve time
    assert owned["avoid"] == [{"day": 0, "start": "08:00", "end": "10:00"}]
    assert owned["prefer"] == [{"day": 1, "start": "15:00", "end": "16:00"}]
    untouched = next(s for s in payload["sessions"] if s["id"] == PREFIX + "S2")
    assert untouched["avoid"] == [] and untouched["prefer"] == []


def test_availability_page_renders_and_writes():
    _admin()
    client = Client()
    client.force_login(User.objects.get(username="p3-admin"))
    response = client.post(reverse("ui:availability_page"), {
        "teacher": "Prof One", "day": "0", "start": "08:00", "end": "10:00", "kind": "avoid"},
        follow=True)
    assert response.status_code == 200
    assert TeacherAvailability.objects.filter(teacher="Prof One").exists()
    response = client.get(reverse("ui:availability_page"))
    assert b"Prof One" in response.content


# --- 3.8 capacity waste -------------------------------------------------------

def test_capacity_waste_report_ranks_oversized_rooms():
    _published_world()
    # S1: 20 seats in the 100-cap HALL (80 wasted), S2: 20 in the 30-cap SNUG (10)
    report = services.capacity_waste_report()
    assert report["total"] == 90
    assert report["rows"][0]["session_id"] == PREFIX + "S1"


def test_dashboard_renders_the_waste_card():
    _admin()
    _published_world()
    client = Client()
    client.force_login(User.objects.get(username="p3-admin"))
    response = client.get(reverse("ui:dashboard"))
    assert response.status_code == 200
    assert b"Capacity waste" in response.content


# --- 3.7 features -------------------------------------------------------------

def test_session_features_flow_through_the_solver_request():
    _seed_rooms()
    _seed_sessions()
    payload = solver_request_from_db()
    lab = next(s for s in payload["sessions"] if s["id"] == PREFIX + "LABS")
    assert lab["required_features"] == ["fume_hood"]
    equipped = next(r for r in payload["rooms"] if r["id"] == PREFIX + "LAB")
    assert equipped["features"] == ["fume_hood"]


def test_create_session_stamps_cleaned_features():
    _admin()
    user = User.objects.get(username="p3-admin")
    session = services.create_session(course="P3 Feat", duration_min=60,
                                      section_ids=[PREFIX + "F"], combined_strength=10,
                                      required_features=[" projector ", "", "projector"],
                                      user=user)
    assert session.required_features == ["projector"]


def test_set_room_features_replaces_and_audits():
    _seed_rooms()
    room = Room.objects.get(code=PREFIX + "HALL")
    services.set_room_features(None, room.pk, [" projector ", "whiteboard"])
    room.refresh_from_db()
    assert room.features == ["projector", "whiteboard"]
    assert AuditLog.objects.filter(action="features", entity="Room").exists()


def test_room_features_view_updates_and_rerenders():
    _admin()
    _seed_rooms()
    room = Room.objects.get(code=PREFIX + "HALL")
    client = Client()
    client.force_login(User.objects.get(username="p3-admin"))
    response = client.post(reverse("ui:room_features", args=[room.pk]), {"features": "microphone"})
    assert response.status_code == 200
    room.refresh_from_db()
    assert room.features == ["microphone"]
    teacher = User.objects.create_user("p3-t2")
    client.force_login(teacher)
    assert client.post(reverse("ui:room_features", args=[room.pk]), {"features": "x"}).status_code == 403

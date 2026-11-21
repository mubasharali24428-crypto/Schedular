"""Phase 4 — data integrity: import batches + undo (4.3), the new teacher/section/
enrollment kinds (4.1), the column mapping previewer with saved templates (4.2),
and student clash detection at enrollment import (4.5).

Command-level tests run the real management commands (the web apply path calls
exactly these via services.apply_import), then assert on the ImportBatch rows
that stamp every write.
"""
from __future__ import annotations

import io

import pytest
from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.test import Client, override_settings
from django.urls import reverse

from scheduler import services
from scheduler.models import Room, Session, Student, StudentEnrollment
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog
from scheduler.models_import import ImportBatch, ImportTemplate
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion

pytestmark = pytest.mark.django_db

PREFIX = "P4-"
DEPT = PREFIX + "DEPT"

ROOMS_HEADER = "room_id,erp_id,capacity,type,home_dept,windows"
SESSIONS_HEADER = ("session_id,course,duration_min,teacher,section_ids,combined_strength,"
                   "is_merged,required_room_type,windows_group")
TEACHERS_HEADER = "teacher_id,name,department,email"
SECTIONS_HEADER = "section_id,semester,department"
ENROLLMENTS_HEADER = ("roll_number,erp_id,name,department,semester,year,section_id,session_id")


def _csv(tmp_path, name, header, *rows):
    path = tmp_path / name
    path.write_text(header + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    return str(path)


def _admin(username="p4-admin"):
    user = User.objects.create_user(username, password="x")
    user.groups.add(Group.objects.get_or_create(name="admin")[0])
    user.is_staff = True
    user.save()
    return user


def _upload(content: str):
    return SimpleUploadedFile("erp.csv", content.encode("utf-8"))


def _run(command, path, *extra):
    out = io.StringIO()
    call_command(command, path, "--confirm", *extra, stdout=out)
    return out.getvalue()


def _published_world():
    """Draft-first fixture: S1 Mon 09:00 HALL, S3 Mon 09:30-10:30 SNUG (overlaps S1)."""
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT})
    Room.objects.get_or_create(code=PREFIX + "SNUG", defaults={
        "capacity": 30, "type": "theory", "home_dept": DEPT})
    for code in (PREFIX + "A", PREFIX + "B"):
        Section.objects.get_or_create(code=code, semester=PREFIX + "SEM",
                                      defaults={"department": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": "P4 Algebra", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "A"], "teacher": "Prof One"})
    Session.objects.get_or_create(code=PREFIX + "S3", defaults={
        "course": "P4 Overlap", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "B"], "teacher": "Prof Two"})
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM", department=DEPT,
                                              state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "HALL")
    Assignment.objects.create(version=version, session_id=PREFIX + "S3", day=0,
                              start="09:30", end="10:30", room_id=PREFIX + "SNUG")
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    return version


# --- 4.3: batch stamping + undo ------------------------------------------------

def test_rooms_import_stamps_batch(tmp_path):
    path = _csv(tmp_path, "rooms.csv", ROOMS_HEADER,
                f"{PREFIX}R1,,60,theory,{DEPT},")
    _run("import_rooms", path)
    batch = ImportBatch.objects.get(kind="rooms")
    assert batch.written == 1 and batch.rejected == 0
    assert batch.rows == [{"model": "Room", "pk": Room.objects.get(code=PREFIX + "R1").pk,
                           "action": "create", "before": {}}]


def test_rooms_update_import_records_before(tmp_path):
    path1 = _csv(tmp_path, "a.csv", ROOMS_HEADER, f"{PREFIX}R2,,60,theory,{DEPT},")
    _run("import_rooms", path1)
    path2 = _csv(tmp_path, "b.csv", ROOMS_HEADER, f"{PREFIX}R2,ERP-9,80,theory,{DEPT},")
    _run("import_rooms", path2)
    batch = ImportBatch.objects.filter(kind="rooms").order_by("pk").last()
    row = batch.rows[0]
    assert row["action"] == "update"
    assert row["before"]["capacity"] == 60 and row["before"]["erp_id"] is None


def test_undo_restores_updates_and_windows(tmp_path):
    windows = f"MOCK:{PREFIX}w Mon 09:00-10:00"
    path1 = _csv(tmp_path, "a.csv", ROOMS_HEADER, f"{PREFIX}R3,,50,theory,{DEPT},{windows}")
    _run("import_rooms", path1)
    room = Room.objects.get(code=PREFIX + "R3")
    assert room.capacity == 50 and room.window_rows.count() == 1
    path2 = _csv(tmp_path, "b.csv", ROOMS_HEADER,
                 f"{PREFIX}R3,,70,theory,{DEPT},MOCK:{PREFIX}w Tue 10:00-11:00")
    _run("import_rooms", path2)
    batch = ImportBatch.objects.filter(kind="rooms").order_by("pk").last()
    result = services.undo_import(batch.pk)
    room.refresh_from_db()
    assert result == {"reverted": 1, "kept": 0, "gone": 0}
    assert room.capacity == 50
    window = room.window_rows.get()
    assert window.start == "09:00" and window.end == "10:00"
    batch.refresh_from_db()
    assert batch.undone
    assert AuditLog.objects.filter(action="import_undo",
                                   entity_id=str(batch.pk)).exists()


def test_undo_restores_extended_window_metadata(tmp_path):
    room = Room.objects.create(code=PREFIX + "META", capacity=20, type="lab", home_dept=DEPT)
    room.window_rows.create(days=[0, 2], start="09:00", end="10:00",
                            applies_to="OFFICIAL:lab", is_official=True, source="official",
                            department=DEPT, semester=PREFIX + "SEM", last_updated_by="registrar")
    path = _csv(tmp_path, "meta.csv", ROOMS_HEADER,
                f"{room.code},,30,lab,{DEPT},MOCK:temp Tue 10:00-11:00")
    _run("import_rooms", path)
    services.undo_import(ImportBatch.objects.get(kind="rooms").pk)
    restored = room.window_rows.get()
    assert (restored.days, restored.applies_to, restored.is_official, restored.source,
            restored.department, restored.semester, restored.last_updated_by) == (
                [0, 2], "OFFICIAL:lab", True, "official", DEPT, PREFIX + "SEM", "registrar")


def test_import_is_atomic_when_a_later_row_fails(tmp_path, monkeypatch):
    path = _csv(tmp_path, "atomic.csv", ROOMS_HEADER,
                f"{PREFIX}AT1,,20,theory,{DEPT},",
                f"{PREFIX}AT2,,20,theory,{DEPT},")
    create = AuditLog.objects.create

    def fail_second(**kwargs):
        if kwargs.get("entity_id") == PREFIX + "AT2":
            raise RuntimeError("simulated audit storage failure")
        return create(**kwargs)

    monkeypatch.setattr(AuditLog.objects, "create", fail_second)
    with pytest.raises(RuntimeError, match="simulated"):
        _run("import_rooms", path)
    assert not Room.objects.filter(code__in=[PREFIX + "AT1", PREFIX + "AT2"]).exists()
    assert not ImportBatch.objects.filter(kind="rooms").exists()


def test_undo_deletes_created_but_keeps_in_use(tmp_path):
    # A room the batch created with no windows is deletable; one with windows is "in use".
    path = _csv(tmp_path, "a.csv", ROOMS_HEADER,
                f"{PREFIX}R4,,50,theory,{DEPT},",
                f"{PREFIX}R5,,50,theory,{DEPT},MOCK:{PREFIX}w Mon 09:00-10:00")
    _run("import_rooms", path)
    batch = ImportBatch.objects.get(kind="rooms")
    result = services.undo_import(batch.pk)
    assert result == {"reverted": 1, "kept": 1, "gone": 0}
    assert not Room.objects.filter(code=PREFIX + "R4").exists()
    assert Room.objects.filter(code=PREFIX + "R5").exists()


def test_undo_refuses_while_published(tmp_path):
    path = _csv(tmp_path, "a.csv", ROOMS_HEADER, f"{PREFIX}R6,,50,theory,{DEPT},")
    _run("import_rooms", path)
    batch = ImportBatch.objects.get(kind="rooms")
    _published_world()  # any published version blocks rollback of solver-input imports
    with pytest.raises(services.DomainError, match="published"):
        services.undo_import(batch.pk)


def test_undo_twice_refuses(tmp_path):
    path = _csv(tmp_path, "a.csv", ROOMS_HEADER, f"{PREFIX}R7,,50,theory,{DEPT},")
    _run("import_rooms", path)
    batch = ImportBatch.objects.get(kind="rooms")
    result = services.undo_import(batch.pk)
    assert result["reverted"] == 1
    batch.refresh_from_db()
    assert batch.undone
    with pytest.raises(services.DomainError, match="already undone"):
        services.undo_import(batch.pk)


def test_sessions_import_stamps_session_and_section_rows(tmp_path):
    path = _csv(tmp_path, "s.csv", SESSIONS_HEADER,
                f"{PREFIX}S9,P4 Chaos,60,Prof One,{PREFIX}SECX,20,false,,")
    _run("import_sessions", path, "--semester", PREFIX + "SEM", "--department", DEPT)
    batch = ImportBatch.objects.get(kind="sessions")
    models = [(r["model"], r["action"]) for r in batch.rows]
    assert models == [("Session", "create"), ("Section", "create")]
    assert Section.objects.filter(code=PREFIX + "SECX").exists()


# --- 4.1: the new kinds ---------------------------------------------------------

def test_teachers_import_creates_user_and_profile(tmp_path):
    path = _csv(tmp_path, "t.csv", TEACHERS_HEADER,
                f"{PREFIX}tone,Prof One,{DEPT},one@x.edu")
    _run("import_teachers", path)
    user = User.objects.get(username=PREFIX + "tone")
    assert not user.has_usable_password()
    profile = AppUser.objects.get(user=user)
    assert (profile.name, profile.role, profile.department) == ("Prof One", "teacher", DEPT)
    assert ImportBatch.objects.get(kind="teachers").written == 1


def test_teacher_undo_preserves_a_preexisting_auth_user(tmp_path):
    user = User.objects.create_user(PREFIX + "existing", email="old@x.edu", first_name="Old")
    path = _csv(tmp_path, "t.csv", TEACHERS_HEADER,
                f"{user.username},New Name,{DEPT},new@x.edu")
    _run("import_teachers", path)
    batch = ImportBatch.objects.get(kind="teachers")
    assert [row["model"] for row in batch.rows] == ["User", "AppUser"]
    services.undo_import(batch.pk)
    user.refresh_from_db()
    assert (user.first_name, user.email) == ("Old", "old@x.edu")
    assert not AppUser.objects.filter(user=user).exists()


def test_sections_import(tmp_path):
    path = _csv(tmp_path, "sec.csv", SECTIONS_HEADER, f"{PREFIX}SECB,{PREFIX}SEM,{DEPT}")
    _run("import_sections", path)
    section = Section.objects.get(code=PREFIX + "SECB")
    assert (section.semester, section.department) == (PREFIX + "SEM", DEPT)
    assert ImportBatch.objects.get(kind="sections").written == 1


def test_enrollments_import_creates_student_and_enrollment(tmp_path):
    _published_world()
    path = _csv(tmp_path, "e.csv", ENROLLMENTS_HEADER,
                f"ROLL-1,ERP-1,Ada,{DEPT},{PREFIX}SEM,1,{PREFIX}A,{PREFIX}S1")
    _run("import_enrollments", path, "--allow-published")
    student = Student.objects.get(roll_number="ROLL-1")
    assert student.name == "Ada" and student.erp_id == "ERP-1"
    assert StudentEnrollment.objects.filter(student=student,
                                            session__code=PREFIX + "S1").exists()
    batch = ImportBatch.objects.get(kind="enrollments")
    assert [(r["model"], r["action"]) for r in batch.rows] == [
        ("Student", "create"), ("StudentEnrollment", "create")]


def test_enrollments_import_rejects_unknown_section(tmp_path):
    out = _run("import_enrollments", _csv(
        tmp_path, "e.csv", ENROLLMENTS_HEADER,
        f"ROLL-2,ERP-2,Bo,{DEPT},{PREFIX}SEM,1,{PREFIX}NOPE,{PREFIX}S1"))
    assert "unknown section" in out
    assert not Student.objects.filter(roll_number="ROLL-2").exists()


def test_enrollment_import_has_the_same_published_guard(tmp_path):
    _published_world()
    path = _csv(tmp_path, "e.csv", ENROLLMENTS_HEADER,
                f"ROLL-G,ERP-G,Guarded,{DEPT},{PREFIX}SEM,1,{PREFIX}A,{PREFIX}S1")
    with pytest.raises(CommandError, match="published version exists"):
        _run("import_enrollments", path)
    assert not Student.objects.filter(roll_number="ROLL-G").exists()
    assert not ImportBatch.objects.filter(kind="enrollments").exists()


# --- 4.5: clash detection at import ---------------------------------------------

def test_enrollment_clashes_find_published_overlaps():
    version = _published_world()
    student = Student.objects.create(roll_number="ROLL-3", erp_id="ERP-3",
                                     name="Cy", department=DEPT,
                                     semester=PREFIX + "SEM", year=1, section_ids=[])
    StudentEnrollment.objects.create(student=student,
                                     section=Section.objects.get(code=PREFIX + "A"),
                                     session=Session.objects.get(code=PREFIX + "S1"))
    # S3 sits Mon 09:30-10:30 inside S1's Mon 09:00-10:00.
    clashes = services.enrollment_clashes(student, PREFIX + "S3")
    assert len(clashes) == 1
    assert clashes[0]["other"] == PREFIX + "S1" and clashes[0]["day"] == 0
    # Re-importing an existing enrollment never clashes with itself.
    assert services.enrollment_clashes(student, PREFIX + "S1") == []
    assert version  # published world fixture used


def test_enrollment_clashes_use_the_students_term_and_department():
    _published_world()
    student = Student.objects.create(roll_number="ROLL-SCOPE", erp_id="ERP-SCOPE",
                                     name="Scoped", department=DEPT,
                                     semester=PREFIX + "SEM", year=1, section_ids=[])
    StudentEnrollment.objects.create(student=student,
                                     section=Section.objects.get(code=PREFIX + "A"),
                                     session=Session.objects.get(code=PREFIX + "S1"))
    # A later publication elsewhere must not replace this student's snapshot.
    other = TimetableVersion.objects.create(semester="OTHER", department="OTHER", state="draft")
    TimetableVersion.objects.filter(pk=other.pk).update(state="published")
    assert services.enrollment_clashes(student, PREFIX + "S3")


def test_enrollments_import_rejects_clash_then_allows_flag(tmp_path):
    _published_world()
    # Batch 1 enrols ROLL-4 in S1 (Mon 09:00-10:00); batch 2 tries S3 (Mon 09:30),
    # which the student's fresh enrollment makes a clash.
    _run("import_enrollments", _csv(
        tmp_path, "e1.csv", ENROLLMENTS_HEADER,
        f"ROLL-4,ERP-4,Dee,{DEPT},{PREFIX}SEM,1,{PREFIX}A,{PREFIX}S1"),
         "--allow-published")
    clash_csv = _csv(tmp_path, "e2.csv", ENROLLMENTS_HEADER,
                     f"ROLL-4,ERP-4,Changed,{DEPT},{PREFIX}SEM,1,{PREFIX}B,{PREFIX}S3")
    out = _run("import_enrollments", clash_csv, "--allow-published")
    assert "CLASH P4-S3 overlaps P4-S1 day 0 09:30-10:30" in out
    assert not StudentEnrollment.objects.filter(
        student__roll_number="ROLL-4", session__code=PREFIX + "S3").exists()
    student = Student.objects.get(roll_number="ROLL-4")
    assert student.name == "Dee", "a rejected clash must not mutate the student first"
    out = _run("import_enrollments", clash_csv, "--allow-clashes", "--allow-published")
    assert StudentEnrollment.objects.filter(
        student__roll_number="ROLL-4", session__code=PREFIX + "S3").exists()


def test_import_page_lists_all_kinds():
    client = Client()
    client.force_login(_admin())
    response = client.get(reverse("ui:import_page"))
    for kind in ("rooms", "sessions", "teachers", "sections", "enrollments"):
        assert kind in response.content.decode()


def test_import_batches_page_and_http_undo(tmp_path):
    _admin()
    _run("import_rooms", _csv(tmp_path, "a.csv", ROOMS_HEADER,
                              f"{PREFIX}R8,,50,theory,{DEPT},"))
    client = Client()
    client.force_login(User.objects.get(username="p4-admin"))
    page = client.get(reverse("ui:import_batches"))
    body = page.content.decode()
    assert "rooms" in body and "Roll back" in body
    # GET is refused; POST rolls the batch back and flashes the summary.
    batch = ImportBatch.objects.get(kind="rooms")
    assert client.get(reverse("ui:import_batch_undo", args=[batch.pk])).status_code == 405
    response = client.post(reverse("ui:import_batch_undo", args=[batch.pk]), follow=True)
    assert "rolled back" in response.content.decode()
    assert not Room.objects.filter(code=PREFIX + "R8").exists()
    # An unknown batch is a clean message, not a 500.
    response = client.post(reverse("ui:import_batch_undo", args=[999]), follow=True)
    assert "no import batch #999" in response.content.decode()


# --- 4.2: column mapping ---------------------------------------------------------

def test_apply_mapping_reorders_scrambled_columns(tmp_path):
    services.import_spec("rooms")  # smoke: spec resolves
    scrambled = ("home_dept,type,capacity,room_id,windows,erp_id\n"
                 f"{DEPT},theory,42,{PREFIX}RM,,ERP-7\n").encode()
    header, _, _ = services.import_spec("rooms")
    mapping = {field: field for field in header}
    mapped = services.apply_mapping("rooms", scrambled, mapping)
    ok, bad, _, error = services.validate_import("rooms", mapped)
    assert error == "" and len(ok) == 1 and not bad
    assert ok[0]["room_id"] == PREFIX + "RM" and ok[0]["capacity"] == 42


def test_apply_mapping_unmapped_field_arrives_empty():
    header, _, _ = services.import_spec("rooms")
    raw = (ROOMS_HEADER + f"\n{PREFIX}RM2,,10,theory,{DEPT},\n").encode()
    mapping = {field: field for field in header}
    mapping["capacity"] = ""  # dropped on the floor
    mapped = services.apply_mapping("rooms", raw, mapping)
    ok, bad, _, _ = services.validate_import("rooms", mapped)
    assert not ok and any("bad capacity" in reason for reason in bad)


def test_apply_mapping_rejects_non_csv():
    with pytest.raises(services.DomainError, match="not valid UTF-8 CSV"):
        services.apply_mapping("rooms", b"\xff\xfe\x00", {})


def test_mapping_view_flow_end_to_end(tmp_path):
    _admin()
    client = Client()
    client.force_login(User.objects.get(username="p4-admin"))
    csv_file = (f"home_dept,type,capacity,room_id,windows,erp_id\n"
                f"{DEPT},theory,15,{PREFIX}RM3,,ERP-8\n")
    # 1. upload -> mapping editor with the discovered columns
    response = client.post(reverse("ui:import_map_columns"),
                           {"kind": "rooms", "csv": _upload(csv_file)})
    assert response.status_code == 200
    body = response.content.decode()
    assert "map_room_id" in body and "<option" in body
    token = body.split('name="token" value="')[1].split('"')[0]
    header, _, _ = services.import_spec("rooms")
    mapping_post = {f"map_{field}": field for field in header}
    # 2. preview the mapped import (dry-run through the same validators)
    response = client.post(reverse("ui:import_map_preview", args=["rooms"]),
                           {"token": token, **mapping_post})
    body = response.content.decode()
    assert "1 ok, 0 rejected" in body
    apply_token = body.split('name="token" value="')[1].split('"')[0]
    response = client.post(reverse("ui:import_apply", args=["rooms"]),
                           {"token": apply_token}, follow=True)
    assert response.status_code == 200
    assert Room.objects.filter(code=PREFIX + "RM3", capacity=15).exists()
    assert ImportBatch.objects.get(kind="rooms").created_by == "p4-admin"
    # 3. save the mapping as a template, then delete it
    response = client.post(reverse("ui:import_template_save", args=["rooms"]),
                           {"name": "ERP export A", **mapping_post})
    template = ImportTemplate.objects.get(kind="rooms", name="ERP export A")
    assert template.mapping["room_id"] == "room_id"
    response = client.post(reverse("ui:import_template_delete", args=[template.pk]))
    assert not ImportTemplate.objects.filter(pk=template.pk).exists()


def test_saved_mapping_template_is_reused_on_the_next_upload():
    _admin()
    template = ImportTemplate.objects.create(
        kind="rooms", name="Reordered",
        mapping={"room_id": "RID", "erp_id": "ERP", "capacity": "CAP",
                 "type": "KIND", "home_dept": "DEPT", "windows": "WINDOWS"})
    client = Client()
    client.force_login(User.objects.get(username="p4-admin"))
    response = client.post(reverse("ui:import_map_columns"), {
        "kind": "rooms", "template": str(template.pk),
        "csv": _upload("RID,ERP,CAP,KIND,DEPT,WINDOWS\nR,E,10,theory,D,\n"),
    })
    body = response.content.decode()
    assert '<option value="RID" selected>RID</option>' in body
    assert '<option value="CAP" selected>CAP</option>' in body


def test_phase4_admin_routes_fail_closed_for_teacher_role():
    teacher = User.objects.create_user("p4-teacher", password="x")
    client = Client()
    client.force_login(teacher)
    with override_settings(SCHED_REQUIRE_LOGIN=False):
        for name in ("ui:import_batches", "ui:import_map_page", "ui:audit_page",
                     "ui:erp_drift_page"):
            assert client.get(reverse(name)).status_code == 403
        assert client.post(reverse("ui:import_template_save", args=["rooms"]),
                           {"name": "nope"}).status_code == 403

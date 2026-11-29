"""Council F1 — draft placement explainability: why a slot refuses a block,
per room, verbatim from the solver's own `can_place`, plus nearest legal
alternatives. Read-only by contract: no writes, no audit rows, golden
preservation of `Solver.solve()` and of `check_draft_move`'s messages.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.db import connection
from django.urls import reverse

from scheduler import services
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion

pytestmark = pytest.mark.django_db

PREFIX = "F1-"
DEPT = PREFIX + "DEPT"


def _admin(username="f1-admin"):
    user = User.objects.create_user(username, password="x")
    user.groups.add(Group.objects.get_or_create(name="admin")[0])
    user.is_staff = True
    user.save()
    return user


def _seed_world():
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT, "features": ["projector"]})
    Room.objects.get_or_create(code=PREFIX + "SNUG", defaults={
        "capacity": 30, "type": "theory", "home_dept": DEPT})
    Room.objects.get_or_create(code=PREFIX + "LAB", defaults={
        "capacity": 40, "type": "lab", "home_dept": DEPT, "features": ["fume_hood"]})
    for code in (PREFIX + "A", PREFIX + "B"):
        Section.objects.get_or_create(code=code, semester=PREFIX + "SEM",
                                      defaults={"department": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": "F1 Algebra", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "A"], "teacher": "Prof One", "dept": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S2", defaults={
        "course": "F1 Physics", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "B"], "teacher": "Prof One", "dept": DEPT})


def _draft_world() -> TimetableVersion:
    """S1 Mon 09:00 HALL, S2 Mon 10:00 SNUG — same teacher, so Mon 09:00 for S2
    refuses with the solver's own teacher_overlap in every room."""
    _seed_world()
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM", department=DEPT,
                                              state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "HALL")
    Assignment.objects.create(version=version, session_id=PREFIX + "S2", day=0,
                              start="10:00", end="11:00", room_id=PREFIX + "SNUG")
    return version


# --- service-level contracts --------------------------------------------------

def test_slot_reasons_are_verbatim_solver_codes():
    version = _draft_world()
    data = services.explain_block(version, PREFIX + "S2", None, 0, "09:00")
    assert data["ok"] and data["error"] is None
    assert set(data["slot"]["reasons"]) == {PREFIX + "HALL", PREFIX + "SNUG", PREFIX + "LAB"}
    # can_place reports the FIRST failing constraint: S1 itself occupies HALL,
    # so HALL refuses on the room, the empty rooms refuse on the teacher.
    assert data["slot"]["reasons"][PREFIX + "HALL"] == "room_overlap"
    assert data["slot"]["reasons"][PREFIX + "SNUG"] == "teacher_overlap"
    assert data["slot"]["reasons"][PREFIX + "LAB"] == "teacher_overlap"
    # Verbatim == the solver's own verdict through check_draft_move (unwrapped).
    for room, expected in ((PREFIX + "HALL", "room_overlap"), (PREFIX + "SNUG", "teacher_overlap")):
        ok, wrapped = services.check_draft_move(version, PREFIX + "S2", None, 0, "09:00", room)
        assert (ok, wrapped) == (False, f"target slot rejected: {expected}")
        assert data["slot"]["reasons"][room] == expected


def test_alternatives_are_legal_and_capped():
    version = _draft_world()
    data = services.explain_block(version, PREFIX + "S2", None, 0, "09:00")
    alts = data["alternatives"]
    assert 0 < len(alts) <= 12
    assert data["total_alternatives"] >= len(alts)
    assert all((alt["day"], alt["start"]) != (0, "09:00") for alt in alts)
    for alt in alts:
        ok, reason = services.check_draft_move(version, PREFIX + "S2", None,
                                               alt["day"], alt["start"], alt["room"])
        assert ok, reason
    # Nearest-first relative to the refused slot: 08:00 is as near as 10:00 and
    # sorts first.
    assert (alts[0]["day"], alts[0]["start"]) == (0, "08:00")


def test_explain_is_pure_read_no_writes_no_audit():
    version = _draft_world()
    audits_before = AuditLog.objects.count()
    with CaptureQueriesContext(connection) as ctx:
        data = services.explain_block(version, PREFIX + "S2", None, 0, "09:00")
    assert data["ok"]
    mutating = [q["sql"] for q in ctx.captured_queries
                if q["sql"].upper().startswith(("INSERT", "UPDATE"))]
    assert mutating == []
    assert AuditLog.objects.count() == audits_before


def test_split_parts_share_no_day_verbatim():
    _seed_world()
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM", department=DEPT,
                                              state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "HALL",
                              part_index=0)
    Assignment.objects.create(version=version, session_id=PREFIX + "S1", day=1,
                              start="09:00", end="10:00", room_id=PREFIX + "HALL",
                              part_index=1)
    data = services.explain_block(version, PREFIX + "S1", 0, 1, "15:00")
    assert all(reason == "split parts must stay on distinct days"
               for reason in data["slot"]["reasons"].values())
    assert all(alt["day"] != 1 for alt in data["alternatives"])


def test_published_refusal_and_unknown_block_verbatim():
    version = _draft_world()
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    version.refresh_from_db()
    data = services.explain_block(version, PREFIX + "S2", None, 0, "09:00")
    assert data == {"ok": False,
                    "error": "published snapshots are immutable (D2) — move blocks on a draft"}
    fresh = _draft_world()
    data = services.explain_block(fresh, "F1-GHOST", None, 0, "09:00")
    assert data == {"ok": False, "error": "no such block in this draft"}


def test_explain_is_deterministic():
    version = _draft_world()
    first = services.explain_block(version, PREFIX + "S2", None, 0, "09:00")
    second = services.explain_block(version, PREFIX + "S2", None, 0, "09:00")
    assert first == second


def test_invalid_slot_reports_verbatim_grid_rules():
    version = _draft_world()
    data = services.explain_block(version, PREFIX + "S2", None, 9, "09:00")
    assert data["slot"]["error"] == "day must be 0-6"
    data = services.explain_block(version, PREFIX + "S2", None, 0, "09:17")
    assert data["slot"]["error"] == "start '09:17' is off the 08:00-18:00 half-hour grid"
    data = services.explain_block(version, PREFIX + "S2", None, 0, "17:30")
    assert data["slot"]["error"] == "17:30+60min runs past 18:00"


# --- the HTTP face ------------------------------------------------------------

def _client():
    _admin()
    client = Client()
    client.force_login(User.objects.get(username="f1-admin"))
    return client


def test_view_renders_verbatim_reasons_and_is_read_only():
    version = _draft_world()
    # Anonymous: hide-don't-confirm, same as the draft grid page itself.
    assert Client().get(reverse("ui:draft_explain", args=[version.pk]),
                        {"session_id": PREFIX + "S2"}).status_code == 404
    client = _client()
    audits_before = AuditLog.objects.count()
    response = client.get(reverse("ui:draft_explain", args=[version.pk]),
                          {"session_id": PREFIX + "S2", "to_day": 0, "to_start": "09:00"})
    assert response.status_code == 200
    body = response.content.decode()
    assert "room_overlap" in body and "teacher_overlap" in body
    assert "already booked in this slot" in body and "already teaches in this slot" in body
    assert "Nearest legal slots" in body
    assert AuditLog.objects.count() == audits_before


def test_view_is_get_only_and_hides_foreign_depts():
    version = _draft_world()
    client = _client()
    assert client.post(reverse("ui:draft_explain", args=[version.pk])).status_code == 405
    outsider = User.objects.create_user("f1-outsider")
    AppUser.objects.create(name="f1-outsider", role="teacher", user=outsider,
                           department="ELSEWHERE")
    foreign = Client()
    foreign.force_login(outsider)
    assert foreign.get(reverse("ui:draft_explain", args=[version.pk]),
                       {"session_id": PREFIX + "S2"}).status_code == 404


def test_view_without_slot_params_still_lists_alternatives():
    version = _draft_world()
    response = _client().get(reverse("ui:draft_explain", args=[version.pk]),
                             {"session_id": PREFIX + "S2"})
    body = response.content.decode()
    assert "Nearest legal slots" in body
    assert "Slot " not in body.split("Why can't")[1].split("Nearest")[0]


def test_failed_move_offers_the_explain_link():
    version = _draft_world()
    client = _client()
    response = client.post(reverse("ui:draft_move", args=[version.pk]), {
        "session_id": PREFIX + "S2", "part_index": "", "to_day": "0", "to_start": "09:00"})
    body = response.content.decode()
    assert "Why? Show reasons &amp; free slots" in body
    assert reverse("ui:draft_explain", args=[version.pk]) in body


def test_alternative_button_posts_through_the_audited_move_path():
    version = _draft_world()
    client = _client()
    data = services.explain_block(version, PREFIX + "S2", None, 0, "09:00")
    alt = data["alternatives"][0]
    audits_before = AuditLog.objects.count()
    response = client.post(reverse("ui:draft_move", args=[version.pk]), {
        "session_id": PREFIX + "S2", "part_index": "",
        "to_day": str(alt["day"]), "to_start": alt["start"], "to_room": alt["room"]})
    assert response.status_code == 200
    assert AuditLog.objects.count() == audits_before + 1
    row = version.assignments.get(session_id=PREFIX + "S2")
    assert (row.day, row.start, row.room_id) == (alt["day"], alt["start"], alt["room"])


# --- Session 1, chunk 9: move a class without dragging ------------------------

def _move_controls(body):
    """(hx-get URL, tag) for every Move button on the draft page."""
    import html as html_lib
    import re

    tags = [t for t in re.findall(r"<button[^>]*>", body, re.S) if "wg-move" in t]
    return [(html_lib.unescape(re.search(r'hx-get="([^"]+)"', t).group(1)), t) for t in tags]


def test_writer_draft_page_offers_a_move_control_per_block_that_asks_the_explain_view():
    version = _draft_world()
    body = _client().get(reverse("ui:draft_grid", args=[version.pk])).content.decode()
    assert "Move a class" in body
    explain = reverse("ui:draft_explain", args=[version.pk])
    controls = _move_controls(body)
    assert len(controls) == 2                                    # one per placed block (S1, S2)
    assert {url.split("session_id=")[1].split("&")[0] for url, _ in controls} == {PREFIX + "S1", PREFIX + "S2"}
    for url, tag in controls:
        assert url.startswith(explain + "?session_id=")
        assert "to_day" not in url and "to_start" not in url     # picker mode: no target slot
        assert 'hx-target="#explain-panel"' in tag and 'hx-swap="innerHTML"' in tag
        assert 'type="button"' in tag and 'draggable="false"' in tag
        assert 'aria-label="Move F1 ' in tag                      # names the class it moves
        assert "hx-trigger" not in tag                            # a click, never a load
    assert ">Move</button>" in body
    assert 'id="explain-panel"' in body and 'aria-live="polite"' in body


def test_move_control_keeps_a_split_part_index_of_zero():
    version = _draft_world()
    Assignment.objects.filter(version=version, session_id=PREFIX + "S1").update(part_index=0)
    body = _client().get(reverse("ui:draft_grid", args=[version.pk])).content.decode()
    s1 = next(url for url, _ in _move_controls(body) if f"session_id={PREFIX}S1" in url)
    assert s1.endswith("part_index=0")                            # `default:''` would have blanked this


def test_the_move_control_leads_to_a_read_only_panel_of_legal_slots():
    version = _draft_world()
    client = _client()
    body = client.get(reverse("ui:draft_grid", args=[version.pk])).content.decode()
    url = next(u for u, _ in _move_controls(body) if f"session_id={PREFIX}S2" in u)
    audits_before = AuditLog.objects.count()
    before = list(version.assignments.order_by("pk").values_list("session_id", "day", "start", "room_id"))
    panel = client.get(url)
    assert panel.status_code == 200
    html = panel.content.decode()
    assert "Nearest legal slots" in html and "You haven't picked a time yet" in html
    assert 'action="' + reverse("ui:draft_move", args=[version.pk]) + '"' in html   # alternatives POST the audited move
    assert AuditLog.objects.count() == audits_before                                 # opening it writes nothing
    assert list(version.assignments.order_by("pk").values_list("session_id", "day", "start", "room_id")) == before


def test_teacher_never_gets_a_move_control():
    version = _draft_world()
    teacher = User.objects.create_user("f1-teacher", password="x")
    AppUser.objects.create(name="f1-teacher", role="teacher", user=teacher, department=DEPT)
    client = Client()
    client.force_login(teacher)
    response = client.get(reverse("ui:draft_grid", args=[version.pk]))
    assert response.status_code in (200, 403, 404)
    if response.status_code == 200:
        body = response.content.decode()
        assert "wg-move" not in body and "Move a class" not in body
        assert reverse("ui:draft_explain", args=[version.pk]) not in body


def test_refusal_leads_with_the_plain_label_and_the_code_comes_second():
    version = _draft_world()
    body = _client().get(reverse("ui:draft_explain", args=[version.pk]),
                         {"session_id": PREFIX + "S2", "to_day": 0, "to_start": "09:00"}).content.decode()
    for code, label in (("room_overlap", "The room is already booked in this slot"),
                        ("teacher_overlap", "The teacher already teaches in this slot")):
        assert label in body, label
        assert body.index(label) < body.index(code), f"{code} printed before its label"
    # The code stays on the page, but quiet: never a bare <code> leading a line.
    assert "<code>room_overlap</code>" not in body
    assert 'class="reason-code"' in body

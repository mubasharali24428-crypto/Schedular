"""P1.7's rule, applied to the app shell: a mutating view guards the role itself.

`SecurityMiddleware` only enforces roles when `SCHED_REQUIRE_LOGIN` is on, so in
any dev-posture run (and in a deployment that sets the flag off for convenience)
a teacher could POST `/publish/<pk>/` and it published — found by running the
project against the NUST dataset, not by reading it. These refusals now live at
the view, so they hold whatever the deployment configures.
"""
from __future__ import annotations

import pytest
from datetime import date

from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_recurrence import Term
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion
from scheduler.models_windows import RoomWindow

PASSWORD = "View-Gate-2026!"
pytestmark = pytest.mark.django_db


@pytest.fixture()
def world(db):
    term = Term.objects.create(code="vg-term", name="VG Term",
                               start_date=date(2026, 10, 1), end_date=date(2026, 12, 20))
    section = Section.objects.create(code="VG-A", semester="VG", department="CSE")
    room = Room.objects.create(code="VG-R1", capacity=40, type="theory", home_dept="CSE")
    window = RoomWindow.objects.create(room=room, days=[0, 2, 4], start="09:00", end="12:00",
                                       applies_to="MOCK:freshers")
    session = Session.objects.create(code="VG-S1", course="CS-110", duration_min=60,
                                     section_ids=["VG-A"], combined_strength=30,
                                     teacher="vg-t", dept="CSE")
    draft = TimetableVersion.objects.create(semester="VG", department="CSE", state="draft")
    Assignment.objects.create(version=draft, session_id=session.code, day=0,
                              start="09:00", end="10:00", room_id=room.code)
    published = TimetableVersion.objects.create(semester="VG", department="CSE", state="draft")
    Assignment.objects.create(version=published, session_id=session.code, day=1,
                              start="09:00", end="10:00", room_id=room.code)
    published.state = "published"
    published.save(update_fields=["state"])
    return {"term": term, "draft": draft, "published": published, "session": session,
            "room": room, "section": section, "window": window, "meeting": published}


def _group(name):
    group, _ = Group.objects.get_or_create(name=name)
    return group


def _client(username, role, department="CSE"):
    User.objects.filter(username=username).delete()
    AppUser.objects.filter(name=username).delete()
    user = User.objects.create_user(username, password=PASSWORD)
    if role != "teacher":
        user.groups.add(_group(role))
    AppUser.objects.create(user=user, name=username, role=role, department=department)
    client = Client()
    client.force_login(user)
    return client


@pytest.mark.parametrize("path", [
    lambda w: reverse("ui:publish", args=[w["draft"].pk]),
    lambda w: reverse("ui:archive", args=[w["published"].pk]),
    lambda w: reverse("ui:reschedule_preview"),
    lambda w: reverse("ui:reschedule_apply"),
    lambda w: reverse("ui:meeting_add"),
    lambda w: reverse("ui:event_add"),
    lambda w: reverse("ui:exception_add"),
    lambda w: reverse("ui:meeting_delete", args=[1]),
    lambda w: reverse("ui:event_delete", args=[1]),
    lambda w: reverse("ui:exception_delete", args=[1]),
    # The four add forms and the four delete buttons: each was reachable because
    # the view only used `_can_write` to decide what to RENDER, not what to refuse.
    lambda w: reverse("ui:rooms"),
    lambda w: reverse("ui:sections"),
    lambda w: reverse("ui:windows"),
    lambda w: reverse("ui:sessions"),
    lambda w: reverse("ui:room_delete", args=[w["room"].pk]),
    lambda w: reverse("ui:section_delete", args=[w["section"].pk]),
    lambda w: reverse("ui:session_delete", args=[w["session"].pk]),
    lambda w: reverse("ui:window_delete", args=[w["window"].pk]),
    lambda w: reverse("ui:term_edit_save"),
])
def test_a_teacher_cannot_reach_any_timetable_write(world, path):
    teacher = _client("vg-teacher", "teacher")
    response = teacher.post(path(world), {})
    assert response.status_code == 403, path(world)
    world["draft"].refresh_from_db()
    world["published"].refresh_from_db()
    assert (world["draft"].state, world["published"].state) == ("draft", "published")
    # and the rows it was aimed at (or would have created) are untouched
    assert Room.objects.count() == 1 and Session.objects.count() == 1
    assert Section.objects.count() == 1 and RoomWindow.objects.count() == 1


def test_a_writer_still_can_publish_its_own_department(world):
    hod = _client("vg-hod", "hod")
    response = hod.post(reverse("ui:publish", args=[world["draft"].pk]))
    assert response.status_code == 204
    world["draft"].refresh_from_db()
    assert world["draft"].state == "published"


def test_the_refusal_is_audited(world):
    from scheduler.models_audit import AuditLog

    teacher = _client("vg-teacher-audit", "teacher")
    teacher.post(reverse("ui:publish", args=[world["draft"].pk]), {})
    row = AuditLog.objects.filter(action="authz_denied").order_by("-pk").first()
    assert row is not None and "/publish/" in (row.entity_id or "")


# --- the guard-scan allow-list, each item proven rather than asserted ----


def test_a_teacher_cannot_create_an_account(world):
    teacher = _client("vg-teacher-acct", "teacher")
    before = User.objects.count()
    response = teacher.post(reverse("ui:settings_person_create"), {
        "username": "teacher-made", "name": "teacher-made", "email": "x@y.invalid",
        "department": "CSE", "role": "hod", "password1": "Teacher-Made-2026!",
        "password2": "Teacher-Made-2026!"})
    assert response.status_code in (302, 403)
    assert User.objects.count() == before
    assert not User.objects.filter(username="teacher-made").exists()


def test_a_teacher_cannot_change_someones_role(world):
    _client("vg-peer", "teacher", department="CSE")
    peer = AppUser.objects.get(name="vg-peer")
    teacher = _client("vg-teacher-role", "teacher")
    response = teacher.post(reverse("ui:settings_person_update", args=[peer.user_id]),
                            {"name": peer.name, "department": "CSE", "role": "hod"})
    assert response.status_code in (302, 403)
    peer.refresh_from_db()
    assert peer.role == "teacher"


def test_setup_wizard_is_closed_once_a_superuser_exists(world):
    _client("vg-already-admin", "admin")  # a superuser now exists
    teacher = _client("vg-teacher-setup", "teacher")
    before = User.objects.count()
    response = teacher.post(reverse("ui:setup_wizard"), {
        "username": "wizard-made", "password1": "Wizard-Made-2026!",
        "password2": "Wizard-Made-2026!", "setup_token": "anything"})
    assert response.status_code == 200  # the form's own "already set up" answer
    assert User.objects.count() == before
    assert not User.objects.filter(username="wizard-made").exists()


def test_guard_scan_leaves_no_mutating_view_ungated():
    """Every `ui:` view that writes guards the ROLE, in code, not by template.

    The first version of this scan held a hand-written list of view names and
    counted the word `_can_write` anywhere in the function as a guard. Both
    halves of that were wrong: the list missed four delete views and four add
    forms, and `_can_write(request)` there was only deciding whether to render a
    Delete button in the response — it refused nothing. A CSE teacher could POST
    `/rooms/<pk>/delete/`, `/windows/`, `/sessions/` and rename a Term, and the
    suite stayed green, because the service under them checks *department*, not
    *role*.

    So this scan is derived from the URLconf (nothing to forget to add), reads
    each view's own module, treats a view as mutating if it touches
    `request.POST`/`request.body` or `MUTATING`, and accepts as a guard only a
    refusal that runs before the first write: the `require_write_role`
    decorator, or a `_forbidden_response` return that precedes it.
    """
    import ast
    import functools
    import pathlib

    from scheduler.views_ui_urls import urlpatterns

    @functools.lru_cache(maxsize=None)
    def functions(filename):
        tree = ast.parse(pathlib.Path(filename).read_text())
        return {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}

    # Writes a teacher is allowed to make by design (AGENTS.md: "Teacher = zero
    # edit, in-app request with proposed time/room"), or edits their own account.
    TEACHER_LEGIT = {
        "request_create",      # files a ChangeRequest
        "request_thread",      # comments on a request it owns or reviews
        "notifications_page",  # personal channel preferences
        "settings_profile",    # own name + email
        "swap_request_view",   # asks for a swap; a writer still has to apply it
        "inbox",               # mark-read, always filtered on user=request.user
        # C2 self-service device management: a subscription belongs to the
        # caller (owner-scoped delete pinned by test_unsubscribe_is_owner_scoped).
        "push_subscribe",
        "push_unsubscribe",
    }
    # Refused by something other than a `_forbidden_response` in the view body,
    # so each entry is pinned by a named test below — `test_the_allow_list_is_pinned`
    # fails if an allow-list item ever loses its proof.
    OTHER_GUARD = {
        "setup_wizard": "test_setup_wizard_is_closed_once_a_superuser_exists",
        # Roster writes: the service takes request.user and refuses non-superusers.
        "settings_person_create": "test_a_teacher_cannot_create_an_account",
        "settings_person_update": "test_a_teacher_cannot_change_someones_role",
    }
    WRITE_TOKENS = ("services.create_", "services.update_", "services.delete_",
                    "services.publish", "services.apply_", "services.set_",
                    "services.save_", "services.replay_", "services.restore_",
                    "services.archive_", ".save(", ".delete(", ".update(")

    unguarded = []
    for view, pin in OTHER_GUARD.items():
        if not callable(globals().get(pin)):
            unguarded.append(f"{view}: allow-listed but its proof {pin}() does not exist")
    for pattern in urlpatterns:
        callback = getattr(pattern, "callback", None)
        if callback is None or not callback.__module__.startswith("scheduler.views"):
            continue
        name = callback.__name__
        if name in TEACHER_LEGIT or name in OTHER_GUARD:
            continue
        node = functions(callback.__code__.co_filename).get(name)
        if node is None:
            continue
        source = ast.unparse(node)
        if "request.POST" not in source and "request.body" not in source \
                and "MUTATING" not in source:
            continue  # GET-only view
        decorated = any("require_write_role" in ast.unparse(d) for d in node.decorator_list)
        refusal = source.find("_forbidden_response")
        first_write = min((source.find(t) for t in WRITE_TOKENS if source.find(t) >= 0),
                          default=-1)
        inline_guard = refusal != -1 and (first_write == -1 or refusal < first_write)
        if not (decorated or inline_guard):
            unguarded.append(f"{pattern.name or pattern.pattern} -> {name}")
    assert not unguarded, "mutating views with no role refusal: " + ", ".join(sorted(unguarded))

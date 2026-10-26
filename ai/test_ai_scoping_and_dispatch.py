"""Server-owned scope for advanced AI tools + the review dispatcher contract."""
import json
from datetime import timedelta
from unittest import mock

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client, RequestFactory
from django.utils import timezone

from ai.proposal_manager import Proposal
from scheduler import views_ai
from scheduler.ai_scope import AiScopeError, scope_advanced_call
from scheduler.models import Assignment, Room, Session
from scheduler.models_version import AppUser, TimetableVersion

pytestmark = pytest.mark.django_db


def make_user(username, *, department="", role="hod", superuser=False):
    user = (User.objects.create_superuser(username, password="test")
            if superuser else User.objects.create_user(username, password="test"))
    if role and not superuser:
        user.groups.add(Group.objects.get_or_create(name=role)[0])
    if department:
        AppUser.objects.create(user=user, name=username, department=department, role=role)
    return user


def week(department, *, code, room="R-A", day=0, state="published"):
    Room.objects.get_or_create(code=room, defaults={"capacity": 40, "type": "theory"})
    Session.objects.get_or_create(code=code, defaults={
        "course": code, "duration_min": 60, "combined_strength": 20,
        "section_ids": [f"SEC-{department}"], "dept": department, "teacher": "T-1",
    })
    version = TimetableVersion.objects.create(semester="F24", department=department)
    Assignment.objects.create(version=version, session_id=code, room_id=room,
                              day=day, start="09:00", end="10:00")
    if state != "draft":
        version.state = state
        version.save(update_fields=["state"])
    return version


# --- pure scope rules ---------------------------------------------------------

def test_admin_arguments_pass_through_unchanged():
    admin = make_user("scope-admin", superuser=True)
    args = {"semester": "F24", "departments": ["A", "B"]}
    assert scope_advanced_call(admin, "plan_semester", args) == args


def test_hod_plan_semester_is_pinned_and_foreign_is_refused():
    hod = make_user("scope-hod", department="OWN")
    scoped = scope_advanced_call(hod, "plan_semester", {"semester": "F24"})
    assert scoped["departments"] == ["OWN"]
    with pytest.raises(AiScopeError):
        scope_advanced_call(hod, "plan_semester",
                            {"semester": "F24", "departments": ["OWN", "OTHER"]})


def test_hod_pattern_scope_is_department_only():
    hod = make_user("pattern-hod", department="OWN")
    scoped = scope_advanced_call(hod, "detect_scheduling_patterns", {})
    assert scoped["scope"] == "department" and scoped["department"] == "OWN"
    with pytest.raises(AiScopeError):
        scope_advanced_call(hod, "detect_scheduling_patterns", {"scope": "full"})


def test_hod_cannot_target_a_foreign_session():
    hod = make_user("session-hod", department="OWN")
    week("OWN", code="OWN-1")
    week("OTHER", code="OTHER-1", room="R-B")
    assert scope_advanced_call(
        hod, "find_optimal_slots", {"session_id": "OWN-1"})["session_id"] == "OWN-1"
    with pytest.raises(AiScopeError):
        scope_advanced_call(hod, "find_optimal_slots", {"session_id": "OTHER-1"})
    with pytest.raises(AiScopeError):
        scope_advanced_call(hod, "auto_assign_rooms",
                            {"sessions": [{"session_id": "OTHER-1"}]})


def test_unassigned_writer_is_refused():
    nobody = make_user("no-dept", department="")
    with pytest.raises(AiScopeError):
        scope_advanced_call(nobody, "predict_resource_usage", {})


# --- endpoint enforcement -----------------------------------------------------

@pytest.fixture
def hod_client():
    user = make_user("endpoint-hod", department="OWN")
    week("OWN", code="OWN-1")
    week("OTHER", code="OTHER-1", room="R-B")
    client = Client()
    client.force_login(user)
    return client


@pytest.mark.parametrize("url", ["/ai/advanced/execute/", "/ai/advanced/api/tools/"])
def test_advanced_endpoints_refuse_a_foreign_plan(hod_client, url):
    payload = {"tool_name": "plan_semester",
               "args": {"semester": "F24", "departments": ["OWN", "OTHER"]}}
    with mock.patch("ai.advanced_scheduling.execute_advanced_tool_by_name") as run:
        response = hod_client.post(url, json.dumps(payload), content_type="application/json")
    assert response.status_code == 403
    assert "only plan" in response.json()["error"].lower()
    assert not run.called


def test_advanced_endpoint_pins_a_hod_plan_to_their_department(hod_client):
    payload = {"tool_name": "plan_semester", "args": {"semester": "F24"}}
    with mock.patch("ai.advanced_scheduling.execute_advanced_tool_by_name",
                    return_value={"ok": True}) as run:
        response = hod_client.post("/ai/advanced/execute/", json.dumps(payload),
                                   content_type="application/json")
    assert response.status_code == 200
    assert run.call_args.args[1]["departments"] == ["OWN"]


def test_legacy_ai_endpoint_refuses_foreign_advanced_plan(hod_client):
    payload = {"action": "execute_advanced_tool", "tool_name": "plan_semester",
               "args": {"semester": "F24", "departments": ["OTHER"]}}
    with mock.patch("ai.advanced_scheduling.execute_advanced_tool_by_name") as run:
        response = hod_client.post("/ai/ai/", json.dumps(payload),
                                   content_type="application/json")
    assert response.status_code == 403
    assert not run.called


def test_detect_and_predict_results_are_department_filtered():
    from ai.advanced_scheduling import detect_scheduling_patterns, predict_resource_usage

    week("OWN", code="OWN-1", room="R-OWN")
    week("OTHER", code="OTHER-1", room="R-OTHER")
    patterns = detect_scheduling_patterns(scope="department", department="OWN")
    assert "R-OWN" in json.dumps(patterns) and "R-OTHER" not in json.dumps(patterns)
    usage = predict_resource_usage(department="OWN")
    assert "R-OWN" in json.dumps(usage)
    assert "OTHER-1" not in json.dumps(usage)


# --- legacy tool context ------------------------------------------------------

def test_legacy_tool_context_uses_real_profile_values():
    hod = make_user("context-hod", department="OWN")
    week("OWN", code="OWN-1")
    request = RequestFactory().post("/")
    request.user = hod
    with mock.patch.object(views_ai, "execute_tool",
                           return_value={"success": True, "proposal_id": 1}) as run:
        response = views_ai.execute_tool_handler(
            request, {"tool_name": "list_rooms", "tool_args": {}})
    assert response.status_code == 200
    context = run.call_args.kwargs["user_context"]
    assert context["department"] == "OWN"
    assert context["semester"] == "F24"
    assert context["role"] == "hod"
    assert "Unknown" not in context.values() and "Fall 2024" not in context.values()


def test_legacy_tool_context_refuses_foreign_session_ids():
    hod = make_user("legacy-hod", department="OWN")
    week("OWN", code="OWN-1")
    week("OTHER", code="OTHER-1", room="R-B")
    request = RequestFactory().post("/")
    request.user = hod
    with mock.patch.object(views_ai, "execute_tool") as run:
        response = views_ai.execute_tool_handler(
            request, {"tool_name": "check_clash",
                      "tool_args": {"session_id": "OTHER-1", "day": 0, "start": "09:00",
                                    "duration_min": 60}})
    assert response.status_code == 403
    assert not run.called


# --- review dispatcher --------------------------------------------------------

def _proposal(owner):
    return Proposal.objects.create(
        tool_name="propose_move", tool_args={"session_id": "S-1"}, ai_result={},
        execution_time=0, user_id=owner.pk,
        expires_at=timezone.now() + timedelta(hours=1))


def test_dispatcher_review_uses_the_decision_field_over_http():
    owner = make_user("review-owner", superuser=True)
    proposal = _proposal(owner)
    client = Client()
    client.force_login(owner)
    payload = {"action": "review_proposal", "proposal_id": proposal.pk, "decision": "approve"}
    response = client.post("/ai/ai/", json.dumps(payload), content_type="application/json")
    assert response.status_code == 200
    proposal.refresh_from_db()
    assert proposal.status == "approved"


def test_review_refuses_a_foreign_proposal():
    owner = make_user("proposal-owner", department="OWN")
    other = make_user("proposal-other", department="OTHER")
    proposal = _proposal(owner)
    request = RequestFactory().post("/")
    request.user = other
    response = views_ai.review_proposal_handler(
        request, {"proposal_id": proposal.pk, "decision": "approve"})
    assert response.status_code == 403
    proposal.refresh_from_db()
    assert proposal.status == "pending_review"


def test_review_requires_decision_and_valid_state():
    owner = make_user("review-state", superuser=True)
    proposal = _proposal(owner)
    request = RequestFactory().post("/")
    request.user = owner
    assert views_ai.review_proposal_handler(
        request, {"proposal_id": proposal.pk}).status_code == 400
    assert views_ai.review_proposal_handler(
        request, {"proposal_id": proposal.pk, "decision": "maybe"}).status_code == 400
    assert views_ai.review_proposal_handler(
        request, {"proposal_id": 999999, "decision": "approve"}).status_code == 404

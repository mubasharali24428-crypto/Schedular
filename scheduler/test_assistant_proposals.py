"""Assistant proposals: validated, owner-scoped, and never a timetable write."""
from datetime import timedelta

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.utils import timezone

from ai.proposal_manager import Proposal
from scheduler.models import Assignment, Room, Session
from scheduler.models_version import AppUser, TimetableVersion

pytestmark = pytest.mark.django_db


def week(department="OWN", *, code="OWN-1", teacher="T-1", publish=True):
    Room.objects.get_or_create(code="R-1", defaults={"capacity": 40, "type": "theory"})
    Room.objects.get_or_create(code="R-2", defaults={"capacity": 40, "type": "theory"})
    Session.objects.get_or_create(code=code, defaults={
        "course": f"Course {code}", "duration_min": 60, "combined_strength": 20,
        "section_ids": ["SEC-1"], "dept": department, "teacher": teacher,
        "required_room_type": "theory",
    })
    version = TimetableVersion.objects.create(semester="F24", department=department)
    Assignment.objects.create(version=version, session_id=code, room_id="R-1",
                              day=0, start="09:00", end="10:00")
    if publish:
        version.state = "published"
        version.save(update_fields=["state"])
    return version


@pytest.fixture
def writer():
    user = User.objects.create_superuser("proposal-writer", password="test")
    client = Client()
    client.force_login(user)
    return client, user


def _proposal_count():
    return Proposal.objects.count()


def test_propose_move_creates_a_pending_proposal_with_alternatives(writer):
    client, user = writer
    week()
    response = client.post("/assistant/", {
        "action": "propose_move", "session_id": "OWN-1",
        "reason": "teacher reported a clash",
    })
    assert response.status_code == 302
    proposal = Proposal.objects.get(user_id=user.pk)
    assert proposal.status == "pending_review"
    assert proposal.tool_args["session_id"] == "OWN-1"
    change = proposal.ai_result["change_request"]
    assert change["proposed_day"] == 0
    assert change["proposed_room"] in {"R-1", "R-2"}
    assert proposal.ai_result["same_day"] is True
    # The proposal is a record, not a write.
    assert Assignment.objects.filter(session_id="OWN-1").count() == 1
    page = client.get("/assistant/").content.decode()
    assert "Proposed changes" in page and "OWN-1" in page


def test_approval_records_the_decision_without_applying_it(writer):
    client, user = writer
    week()
    client.post("/assistant/", {"action": "propose_move", "session_id": "OWN-1"})
    proposal = Proposal.objects.get(user_id=user.pk)
    response = client.post("/assistant/", {
        "action": "decide", "proposal_id": proposal.pk, "decision": "approve",
    })
    assert response.status_code == 302
    proposal.refresh_from_db()
    assert proposal.status == "approved"
    assert proposal.reviewer_id == user.pk
    assert Assignment.objects.filter(session_id="OWN-1").count() == 1
    page = client.get("/assistant/").content.decode()
    assert "Approved" in page
    assert "Apply in Reschedule" in page


def test_a_hod_cannot_propose_for_another_department():
    user = User.objects.create_user("proposal-hod")
    user.groups.add(Group.objects.get_or_create(name="hod")[0])
    AppUser.objects.create(user=user, name="proposal-hod", department="OWN")
    week("OWN", code="OWN-1")
    week("OTHER", code="OTHER-1")
    client = Client()
    client.force_login(user)
    before = _proposal_count()
    response = client.post("/assistant/", {
        "action": "propose_move", "session_id": "OTHER-1",
    }, follow=True)
    assert "not available to you" in response.content.decode()
    assert _proposal_count() == before


def test_another_writer_cannot_decide_your_proposal():
    owner = User.objects.create_superuser("proposal-owner", password="test")
    other = User.objects.create_user("proposal-peer")
    other.groups.add(Group.objects.get_or_create(name="hod")[0])
    AppUser.objects.create(user=other, name="proposal-peer", department="OWN")
    proposal = Proposal.objects.create(
        tool_name="propose_move", tool_args={"session_id": "OWN-1"}, ai_result={},
        execution_time=0, user_id=owner.pk,
        expires_at=timezone.now() + timedelta(hours=1))
    client = Client()
    client.force_login(other)
    week()
    response = client.post("/assistant/", {
        "action": "decide", "proposal_id": proposal.pk, "decision": "reject",
    }, follow=True)
    assert "own proposals" in response.content.decode()
    proposal.refresh_from_db()
    assert proposal.status == "pending_review"


def test_proposal_requires_a_published_timetable(writer):
    client, _ = writer
    week(publish=False)
    before = _proposal_count()
    response = client.post("/assistant/", {
        "action": "propose_move", "session_id": "OWN-1",
    }, follow=True)
    assert "Publish a timetable" in response.content.decode()
    assert _proposal_count() == before


def test_teacher_cannot_reach_the_assistant_or_proposals():
    teacher = User.objects.create_user("plain-teacher")
    client = Client()
    client.force_login(teacher)
    assert client.get("/assistant/").status_code == 403
    assert client.post("/assistant/", {"action": "propose_move",
                                       "session_id": "OWN-1"}).status_code == 403

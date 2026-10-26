"""R1.5 -- a forced failure at every AI/API JSON site returns the envelope: a request_id and
no exception text (the text goes to the log, where an operator can find it by id)."""
import json
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory


pytestmark = pytest.mark.django_db
SECRET = "SECRET-INTERNAL-DETAIL"
ADV = {"tool_name": "detect_scheduling_patterns", "args": {"scope": "room"}}


def _boom(*a, **k):
    raise RuntimeError(SECRET)


def _assert_envelope(response):
    body = response.content.decode()
    assert response.status_code == 500 and SECRET not in body
    data = json.loads(body)
    assert data["success"] is False and "request_id" in data


@pytest.fixture
def admin_client():
    client = Client()
    client.force_login(get_user_model().objects.create_superuser("r15-admin"))
    return client


@pytest.mark.parametrize("url", ["/ai/advanced/execute/", "/ai/advanced/api/tools/"])
def test_advanced_views(admin_client, url):
    with mock.patch("ai.advanced_scheduling.execute_advanced_tool_by_name", _boom):
        _assert_envelope(admin_client.post(url, json.dumps(ADV), content_type="application/json"))


@pytest.mark.parametrize("payload,patch_target", [
    ({"action": "execute_tool", "tool_name": "list_rooms"}, "scheduler.views_ai.execute_tool"),
    ({"action": "execute_advanced_tool", **ADV}, "ai.advanced_scheduling.execute_advanced_tool_by_name"),
])
def test_assistant_view_actions(admin_client, payload, patch_target):
    with mock.patch(patch_target, _boom):
        resp = admin_client.post("/ai/ai/", json.dumps(payload), content_type="application/json")
    _assert_envelope(resp)


def test_review_handler(admin_client):
    from ai.proposal_manager import Proposal
    from django.utils import timezone
    from datetime import timedelta
    from scheduler import views_ai
    reviewer = get_user_model().objects.get(username="r15-admin")
    proposal = Proposal.objects.create(
        tool_name="propose_move", tool_args={}, ai_result={}, execution_time=0,
        user_id=reviewer.pk, expires_at=timezone.now() + timedelta(hours=1))
    rf = RequestFactory().post("/")
    rf.user = reviewer
    with mock.patch.object(views_ai, "review_proposal", _boom):
        _assert_envelope(views_ai.review_proposal_handler(
            rf, {"proposal_id": proposal.pk, "decision": "approve"}))


def test_chat_handler(admin_client):
    from scheduler import views_ai
    rf = RequestFactory().post("/")
    rf.user = get_user_model().objects.get(username="r15-admin")
    with mock.patch("scheduler.chat_service.LLMCredential") as cred:
        cred.objects.filter.side_effect = RuntimeError(SECRET)
        _assert_envelope(views_ai.chat_handler(rf, {"question": "hi"}))


def test_unparseable_request_body(admin_client):
    _assert_envelope(admin_client.post("/ai/ai/", "{not json", content_type="application/json"))

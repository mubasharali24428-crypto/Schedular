"""R3.1 -- behaviour tests for the AI assistant surface (tool executor, AI views,
advanced-AI views). The LLM is always a stub: `complete` is patched, nothing leaves the process."""
import json
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory

from ai.proposal_manager import Proposal
from ai.tool_executor import ToolExecutionError, ToolExecutor, execute_tool, get_execution_history, get_tool_status
from scheduler.models import ToolUsageLog
from scheduler.models_llm import LLMCredential

pytestmark = pytest.mark.django_db
GOOD = json.dumps({"rooms": ["R1"]})


@pytest.fixture
def user(settings):
    settings.SCHED_CREDENTIAL_KEY = "k" * 40
    return get_user_model().objects.create_superuser("r3-admin")


@pytest.fixture
def cred(user):
    c = LLMCredential(user=user, label="main", model="m", provider="openai", is_default=True)
    c.set_api_key("sk-test-1234567890")
    c.save()
    return c


@pytest.fixture
def client(user):
    c = Client()
    c.force_login(user)
    return c


def _post(client, payload, url="/ai/ai/"):
    return client.post(url, json.dumps(payload), content_type="application/json")


# --- tool executor -----------------------------------------------------------------------------

def test_execute_tool_success_makes_a_pending_proposal_and_a_usage_row(user, cred):
    with mock.patch("ai.tool_executor.complete", return_value=" " + GOOD + " "):
        result = execute_tool("list_rooms", {}, {"user_id": user.id})
    assert result["success"] and result["result"]["rooms"] == ["R1"]
    proposal = Proposal.objects.get(id=result["proposal_id"])
    assert proposal.status == "pending_review" and proposal.user_id == user.id
    log = ToolUsageLog.objects.latest("pk")
    assert log.tool_name == "list_rooms" and log.success and log.user_id == user.id
    assert get_tool_status()["execution_count"] >= 1 and get_execution_history(1)


@pytest.mark.parametrize("llm_reply, why", [("not json", "invalid json"), ("[1, 2]", "not an object")])
def test_bad_model_output_is_a_clean_failure(user, cred, llm_reply, why):
    with mock.patch("ai.tool_executor.complete", return_value=llm_reply):
        result = execute_tool("list_rooms", {}, {"user_id": user.id})
    assert result["success"] is False and result["errors"] == ["Execution failed"], why
    assert not Proposal.objects.exists()


def test_provider_failure_and_missing_key_and_bad_tool(user, cred):
    with mock.patch("ai.tool_executor.complete", side_effect=RuntimeError("boom")):
        assert execute_tool("list_rooms", {}, {"user_id": user.id})["success"] is False
    LLMCredential.objects.all().delete()
    assert execute_tool("list_rooms", {}, {"user_id": user.id})["success"] is False
    bad = execute_tool("no_such_tool", {}, {"user_id": user.id})
    assert bad["success"] is False and bad["errors"]
    assert ToolExecutor()._calculate_success_rate() == 0.0
    with pytest.raises(ToolExecutionError):
        ToolExecutor()._parse_ai_response("{", {})


# --- AI views (POST /ai/ai/) ----------------------------------------------------------------------

def test_view_actions(client, user, cred):
    assert _post(client, {"action": "nope"}).status_code == 400
    assert _post(client, {"action": "execute_tool"}).status_code == 400
    with mock.patch("ai.tool_executor.complete", return_value=GOOD):
        ok = _post(client, {"action": "execute_tool", "tool_name": "list_rooms", "tool_args": {}})
    assert ok.status_code == 200 and ok.json()["proposal_id"]
    with mock.patch("ai.tool_executor.complete", return_value="junk"):
        assert _post(client, {"action": "execute_tool", "tool_name": "list_rooms"}).status_code == 400
    assert _post(client, {"action": "list_advanced_tools"}).json()["names"]
    assert _post(client, {"action": "execute_advanced_tool"}).status_code == 400
    assert _post(client, {"action": "execute_advanced_tool", "tool_name": "detect_scheduling_patterns",
                          "args": {"scope": "bogus"}}).status_code in (200, 400)
    assert _post(client, {"action": "execute_advanced_tool", "tool_name": "nope", "args": {}}).status_code == 400
    ok = _post(client, {"action": "execute_advanced_tool", "tool_name": "detect_scheduling_patterns",
                        "args": {"scope": "room"}})
    assert ok.status_code == 200 and ok.json()["success"]


def test_review_actions(client, user, cred):
    with mock.patch("ai.tool_executor.complete", return_value=GOOD):
        pid = _post(client, {"action": "execute_tool", "tool_name": "list_rooms"}).json()["proposal_id"]
    assert _post(client, {"action": "review_proposal"}).status_code == 400
    assert _post(client, {"action": "review_proposal", "proposal_id": pid}).status_code == 400
    # The dispatcher reads `action`; the review decision is its own field.
    from scheduler import views_ai
    rf = RequestFactory().post("/")
    rf.user = user
    assert views_ai.review_proposal_handler(rf, {"proposal_id": pid, "decision": "bogus"}).status_code == 400
    ok = views_ai.review_proposal_handler(rf, {"proposal_id": pid, "decision": "approve", "comments": "ok"})
    assert ok.status_code == 200 and json.loads(ok.content)["proposal"]["status"] == "approved"
    # A second decision is a refused state transition, not a 500.
    assert views_ai.review_proposal_handler(rf, {"proposal_id": pid, "decision": "reject"}).status_code == 400


def test_chat(client, user, cred):
    assert _post(client, {"action": "chat_with_ai"}).status_code == 400
    with mock.patch("scheduler.views_ai.complete", return_value="hello"):
        reply = _post(client, {"action": "chat_with_ai", "question": "hi"})
    assert reply.json() == {"success": True, "response": "hello"}
    LLMCredential.objects.all().delete()
    assert _post(client, {"action": "chat_with_ai", "question": "hi"}).status_code == 400


# --- advanced-AI views ---------------------------------------------------------------------------

@pytest.mark.parametrize("url", ["/ai/advanced/execute/", "/ai/advanced/api/tools/"])
def test_advanced_execute_views(client, url):
    assert _post(client, {}, url).status_code == 400
    assert _post(client, {"tool_name": "nope", "args": {}}, url).status_code == 400
    ok = _post(client, {"tool_name": "detect_scheduling_patterns", "args": {"scope": "room"}}, url)
    assert ok.status_code == 200 and ok.json()["success"]


def test_advanced_pages(client):
    assert client.get("/ai/advanced/").status_code == 200
    assert client.get("/ai/advanced/api/list/").json()["names"]

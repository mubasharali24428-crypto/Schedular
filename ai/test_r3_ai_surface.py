"""R3.1 -- behaviour tests for the AI assistant surface (tool executor, assistant API, AI views,
advanced-AI views). The LLM is always a stub: `complete` is patched, nothing leaves the process."""
import json
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from django.test import Client, RequestFactory

from ai import assistant_api as api
from ai.proposal_manager import Proposal, ProposalStatus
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

def test_assistant_page_renders(client, cred):
    response = client.get("/ai/ai/")
    assert response.status_code == 200 and response.context["pending_proposals_count"] == 0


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


def test_review_actions_and_context(client, user, cred):
    with mock.patch("ai.tool_executor.complete", return_value=GOOD):
        pid = _post(client, {"action": "execute_tool", "tool_name": "list_rooms"}).json()["proposal_id"]
    assert _post(client, {"action": "review_proposal"}).status_code == 400
    assert _post(client, {"action": "review_proposal", "proposal_id": pid}).status_code == 400
    # the dispatcher reads one "action"; reviews go through the handler directly
    from scheduler import views_ai
    rf = RequestFactory().post("/")
    rf.user = user
    assert views_ai.review_proposal_handler(rf, {"proposal_id": pid, "action": "bogus"}).status_code == 400
    ok = views_ai.review_proposal_handler(rf, {"proposal_id": pid, "action": "approve", "comments": "ok"})
    assert ok.status_code == 200 and json.loads(ok.content)["proposal"]["status"] == "approved"
    assert views_ai.get_assistant_stats(user.id)["total_proposals"] == 1
    assert views_ai.review_proposal_handler(rf, {"proposal_id": pid, "action": "reject"}).status_code == 500


def test_chat(client, user, cred):
    assert _post(client, {"action": "chat_with_ai"}).status_code == 400
    with mock.patch("scheduler.views_ai.complete", return_value="hello"):
        reply = _post(client, {"action": "chat_with_ai", "question": "hi"})
    assert reply.json() == {"success": True, "response": "hello"}
    LLMCredential.objects.all().delete()
    assert _post(client, {"action": "chat_with_ai", "question": "hi"}).status_code == 400


# --- assistant_api views (called directly: their urls are not routed, see risk_log item 9) ----------

def _call(view, method, path="/", payload=None, **kwargs):
    rf = getattr(RequestFactory(), method)(
        path, data=json.dumps(payload) if payload is not None else None, content_type="application/json")
    return view(rf, **kwargs)


def _data(response):
    return json.loads(response.content)


def test_tools_endpoint():
    assert _data(_call(api.ai_assistant_tools, "get"))["total"] >= 5
    assert _call(api.ai_assistant_tools, "post", payload={}).status_code == 400
    assert _call(api.ai_assistant_tools, "post", payload={"tool": "x", "args": {}}).status_code in (200, 400)
    bad = _call(api.ai_assistant_tools, "post", payload={"tool": "detect_scheduling_patterns", "args": {"scope": 9}})
    assert bad.status_code == 400
    ok = _call(api.ai_assistant_tools, "post", payload={"tool": "detect_scheduling_patterns", "args": {"scope": "room"}})
    assert _data(ok)["phase"] == 2
    with mock.patch("ai.assistant_api.execute_tool", return_value={"success": True, "result": {"a": 1}}):
        p1 = _call(api.ai_assistant_tools, "post", payload={"tool": "list_rooms", "args": {}})
    assert _data(p1)["phase"] == 1


def test_proposals_endpoint_lifecycle(user):
    body = {"tool_name": "list_rooms", "args": {}, "result": {"r": 1}, "user_context": {"user_id": user.id}}
    created = _data(_call(api.ai_assistant_proposals, "post", payload=body))["proposal"]
    pid = created["id"]
    listing = _data(_call(api.ai_assistant_proposals, "get"))
    assert [p["id"] for p in listing["proposals"]] == [pid]
    detail = _data(_call(api.ai_assistant_proposals, "get", proposal_id=pid))
    assert detail["proposal"]["status"] == "pending_review"
    assert _call(api.ai_assistant_proposals, "get", path="/?status=bogus").status_code == 400
    assert _call(api.ai_assistant_proposals, "put", payload={}).status_code == 400
    assert _call(api.ai_assistant_proposals, "put",
                 payload={"proposal_id": pid, "status": "bogus", "reviewer_id": user.id}).status_code == 400
    done = _call(api.ai_assistant_proposals, "put",
                 payload={"proposal_id": pid, "status": "approved", "reviewer_id": user.id})
    assert _data(done)["proposal"]["status"] == "approved"
    assert _call(api.ai_assistant_proposals, "delete", proposal_id=pid).status_code == 200
    assert not Proposal.objects.filter(id=pid).exists()


def test_status_cleanup_and_profile_endpoints(user):
    assert _data(_call(api.ai_assistant_status, "get"))["success"]
    assert _data(_call(api.ai_assistant_cleanup, "post"))["cleaned_count"] == 0
    assert _data(_call(api.ai_assistant_profile, "get"))["success"]
    assert ProposalStatus("approved")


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

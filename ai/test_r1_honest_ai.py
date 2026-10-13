"""R1 -- the AI surface stops pretending.

* The advanced-AI POST views were `@csrf_exempt`; they now enforce CSRF (a logged-in admin's
  browser could be driven by any other site).
* Approving a proposal records the decision and nothing else: no fake "completed", no default
  reviewer/user id 1, expiry enforced, and a review can only approve or reject.
* The in-process async-job mode and result cache are gone (per-worker state under gunicorn).
"""
import json
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.test import Client, override_settings
from django.utils import timezone

from ai import advanced_scheduling as adv
from ai.proposal_manager import Proposal, ProposalStatus, create_proposal, review_proposal

pytestmark = pytest.mark.django_db


def _proposal(**over):
    data = {"tool_name": "propose_move", "args": {"teacher": "t1"}, "result": {"x": 1},
            "user_context": {"user_id": 7}}
    data.update(over)
    return create_proposal(data)


@pytest.mark.parametrize("url", ["/ai/advanced/execute/", "/ai/advanced/api/tools/"])
def test_advanced_ai_post_enforces_csrf(url):
    admin = get_user_model().objects.create_superuser("r1-admin")
    client = Client(enforce_csrf_checks=True)
    client.force_login(admin)
    body = json.dumps({"tool_name": "detect_scheduling_patterns", "args": {"scope": "room"}})
    assert client.post(url, body, content_type="application/json").status_code == 403


def test_create_requires_a_real_user():
    with pytest.raises(KeyError):
        _proposal(user_context={})


def test_approve_records_decision_only():
    p = review_proposal(_proposal().id, 9, ProposalStatus.APPROVED, "ok")
    assert (p.status, p.reviewer_id) == ("approved", 9)
    assert p.approved_at and p.execution_result is None  # nothing was applied


def test_review_cannot_set_arbitrary_status():
    with pytest.raises(ValueError):
        review_proposal(_proposal().id, 9, ProposalStatus.COMPLETED)


def test_expired_proposal_cannot_be_reviewed():
    p = _proposal()
    Proposal.objects.filter(id=p.id).update(expires_at=timezone.now() - timedelta(minutes=1))
    with pytest.raises(ValueError):
        review_proposal(p.id, 9, ProposalStatus.APPROVED)
    assert Proposal.objects.get(id=p.id).status == "expired"


def test_async_and_cache_removed():
    for name in ("async_execute_tool", "get_async_status", "_ASYNC_JOBS", "clear_cache", "_CACHE"):
        assert not hasattr(adv, name)
    first = adv.execute_advanced_tool_by_name("detect_scheduling_patterns", {"scope": "room"})
    second = adv.execute_advanced_tool_by_name("detect_scheduling_patterns", {"scope": "room"})
    assert not first.get("from_cache") and not second.get("from_cache")

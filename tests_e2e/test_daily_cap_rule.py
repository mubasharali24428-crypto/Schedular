"""Council F10 (rule-builder v1) — the daily teaching-hours cap as the first
built rule beyond the buffer. Default 0 = off, so solver goldens stay
byte-identical; validation is fail-loud exactly like the buffer's; the
weights panel exposes it with its explanation.
"""
from __future__ import annotations

import pytest

from solver.soft import (
    DAILY_CAP_DEFAULT, DAILY_CAP_KEY, DAILY_CAP_PENALTY,
    daily_cap_cost, reset_weights, runtime_weights, set_weights, validate_weights,
)
from solver.types import ContractError

from django.test import Client
from django.contrib.auth.models import Group, User
from django.urls import reverse

from scheduler import services
from scheduler.models_version import TimetableVersion


class _FakeState:
    """Just the busy map `_teacher_blocks` reads."""

    def __init__(self, blocks):
        self.busy = {"teacher": {("Prof One", 0): list(blocks)}}


def _cost(cap, blocks, start, end):
    set_weights({DAILY_CAP_KEY: cap})
    try:
        session = {"teacher_id": "Prof One"}
        return daily_cap_cost(_FakeState(blocks), session, 0, start, end)
    finally:
        reset_weights()


def test_default_is_off_and_runtime_dict_carries_it():
    weights = runtime_weights()
    assert weights[DAILY_CAP_KEY] == DAILY_CAP_DEFAULT == 0
    set_weights({DAILY_CAP_KEY: 180})
    try:
        assert runtime_weights()[DAILY_CAP_KEY] == 180
    finally:
        reset_weights()


def test_cap_zero_and_within_cap_cost_nothing():
    blocks = [(540, 600), (600, 660)]  # 120 minutes already taught
    assert _cost(0, blocks, 660, 720) == 0          # off = historical behavior
    assert _cost(180, blocks, 660, 720) == 0        # exactly at the cap
    assert _cost(181, blocks, 660, 720) == 0        # under the cap


def test_overrun_costs_per_full_half_hour():
    blocks = [(540, 600), (600, 660)]
    assert _cost(150, blocks, 660, 720) == DAILY_CAP_PENALTY          # 30 over
    assert _cost(100, blocks, 660, 720) == 3 * DAILY_CAP_PENALTY      # 80 over -> 3 slots
    assert _cost(240, blocks, 660, 720) == 0                          # cap above the day


def test_validate_weights_fail_loud():
    for bad in (True, -5, 601, "300", 2.5):
        with pytest.raises(ContractError):
            validate_weights({DAILY_CAP_KEY: bad})
    assert validate_weights({DAILY_CAP_KEY: 300})[DAILY_CAP_KEY] == 300


def test_resolve_weights_fails_safe_per_key():
    _seed = pytest.importorskip("scheduler.assignments_api")
    # covered in the DB test below; kept here to document the intent


@pytest.mark.django_db
def test_resolve_weights_and_panel_persist_the_rule():
    from scheduler.assignments_api import resolve_weights
    version = TimetableVersion.objects.create(semester="F10-SEM", department="F10-DEPT",
                                              state="draft", weights={"teacher_daily_cap_min": 300})
    assert resolve_weights(version)[DAILY_CAP_KEY] == 300
    version.weights = {"teacher_daily_cap_min": 700}
    version.save()
    assert resolve_weights(version)[DAILY_CAP_KEY] == 0  # out of range -> pinned default

    user = User.objects.create_user("f10-admin", password="x")
    user.groups.add(Group.objects.get_or_create(name="admin")[0])
    user.is_staff = True
    user.save()
    client = Client()
    client.force_login(user)
    response = client.post(reverse("ui:draft_weights", args=[version.pk]), {
        "teacher_daily_cap_min": "240"})
    assert response.status_code == 200
    version.refresh_from_db()  # the view re-fetched and saved its own copy
    assert resolve_weights(version)[DAILY_CAP_KEY] == 240
    teacher = User.objects.create_user("f10-teacher", password="x")
    from scheduler.models_version import AppUser
    AppUser.objects.create(name="f10-teacher", role="teacher", user=teacher,
                           department="F10-DEPT")  # in-scope, so the gate is the role, not the 404
    client2 = Client()
    client2.force_login(teacher)
    assert client2.post(reverse("ui:draft_weights", args=[version.pk]),
                        {"teacher_daily_cap_min": "120"}).status_code == 403


def test_panel_explains_the_rule():
    explanation = dict(services.WEIGHT_EXPLANATIONS).get(DAILY_CAP_KEY)
    assert explanation and "minutes per day" in explanation and "0 = no cap" in explanation

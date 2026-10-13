"""R0.5 -- OfficialLabWindow.to_contract() used `timezone` without importing it, so it raised
NameError whenever valid_from or valid_until was set; the `is None or` short-circuit hid it
for undated rows, which is all any earlier test built."""
import datetime

import pytest
from django.utils import timezone

from scheduler.models import OfficialLabWindow, Room

pytestmark = pytest.mark.django_db

TODAY = timezone.now().date()
DAY = datetime.timedelta(days=1)


def _window(**overrides):
    room, _ = Room.objects.get_or_create(
        code="OLW-R1", defaults={"capacity": 30, "type": "lab", "home_dept": "CSE"})
    fields = dict(room=room, department="CSE", semester="Fall 2026", day=0,
                  start="09:00", end="11:00", purpose="lab")
    return OfficialLabWindow.objects.create(**{**fields, **overrides})


@pytest.mark.parametrize("overrides, valid", [
    ({}, True),
    ({"valid_from": TODAY - DAY}, True),
    ({"valid_from": TODAY + DAY}, False),
    ({"valid_until": TODAY + DAY}, True),
    ({"valid_until": TODAY - DAY}, False),
    ({"valid_from": TODAY - DAY, "valid_until": TODAY + DAY}, True),
    ({"is_active": False, "valid_from": TODAY - DAY}, False),
], ids=["undated", "started", "not-yet-started", "not-yet-ended", "ended", "inside-range", "inactive"])
def test_to_contract_reports_validity(overrides, valid):
    assert _window(**overrides).to_contract()["valid"] is valid

"""P16 — OFFICIAL timings drill: MOCK->OFFICIAL replacement through the editor write path."""
from __future__ import annotations

import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.messages.storage.fallback import FallbackStorage  # noqa: E402
from django.contrib.sessions.backends.db import SessionStore  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import RequestFactory  # noqa: E402

from scheduler import views_ui  # noqa: E402  (SAME fn the ui:windows POST route calls)
from scheduler.models import Room  # noqa: E402
from scheduler.models_audit import AuditLog  # noqa: E402
from scheduler.models_windows import RoomWindow  # noqa: E402

CODE = "DRILL-P16"


def _post(data):
    req = RequestFactory().post("/windows/", data)
    req.session = SessionStore()
    req._messages = FallbackStorage(req)
    return req


def test_official_replacement_through_editor_write_path():
    call_command("migrate", verbosity=0)
    rooms_before = Room.objects.count()
    Room.objects.filter(code__startswith="DRILL-").delete()
    AuditLog.objects.filter(note__contains=CODE).delete()
    old_pks: list = []
    try:
        room = Room.objects.create(code=CODE, capacity=40, type="lab", home_dept="CSE")
        for label, start, end in (("MOCK:freshers", "11:00", "14:00"), ("MOCK:seniors", "14:30", "17:30")):
            RoomWindow.objects.create(room=room, days=[0, 1, 2, 3, 4], start=start, end=end, applies_to=label)
        before = {w.pk: (w.start, w.end, w.applies_to) for w in RoomWindow.objects.filter(room=room)}
        assert len(before) == 2 and all(v[2].startswith("MOCK:") for v in before.values())
        old_pks = list(before)
        for pk, (start, end, label) in before.items():
            suffix = label.split(":", 1)[1]
            assert views_ui.windows(_post({"room_id": CODE, "days": "0,1,2,3,4", "start": start,
                "end": end, "applies_to": f"OFFICIAL:{suffix}"})).status_code == 200
            assert RoomWindow.objects.filter(room=room, applies_to=f"OFFICIAL:{suffix}").exists()
            assert views_ui.window_delete(_post({}), pk).status_code == 200
            assert not RoomWindow.objects.filter(pk=pk).exists()
        after = [w.applies_to for w in RoomWindow.objects.filter(room=room)]
        assert len(after) == 2 and all(v.startswith("OFFICIAL:") for v in after)
        for pk, (start, end, label) in before.items():
            suffix = label.split(":", 1)[1]
            created = AuditLog.objects.filter(action="create", entity="RoomWindow",
                note__contains=f"{CODE} {start}-{end} OFFICIAL:{suffix}").first()
            deleted = AuditLog.objects.filter(action="delete", entity="RoomWindow", entity_id=str(pk)).first()
            assert created and created.actor and deleted and deleted.actor
    finally:
        Room.objects.filter(code__startswith="DRILL-").delete()
        AuditLog.objects.filter(note__contains=CODE).delete()
        AuditLog.objects.filter(entity="RoomWindow", entity_id__in=[str(p) for p in old_pks]).delete()
        assert not Room.objects.filter(code__startswith="DRILL-").exists()
        assert Room.objects.count() == rooms_before  # scratch reversed, seed untouched

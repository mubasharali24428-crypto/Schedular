"""P16 — OFFICIAL timings drill: MOCK->OFFICIAL replacement through the editor write path."""
import pytest
from django.contrib.auth.models import User
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.db import SessionStore
from django.test import RequestFactory

from scheduler import views_ui
from scheduler.models import Room
from scheduler.models_audit import AuditLog
from scheduler.models_windows import RoomWindow

CODE = "DRILL-P16"


def _post(data):
    req = RequestFactory().post("/windows/", data)
    req.session = SessionStore()
    req._messages = FallbackStorage(req)
    # The editor's write path is role-gated at the view since the live run found a
    # teacher could add and delete windows (H-5); this drill exercises it as the
    # operator who actually would, so the request carries a writer.
    req.user = User.objects.filter(is_superuser=True).first() or \
        User.objects.create_superuser("drill-operator", password="Drill-Op-2026!")
    return req


@pytest.mark.django_db
def test_official_replacement_through_editor_write_path():
    rooms_before = Room.objects.count()
    Room.objects.filter(code__startswith="DRILL-").delete()
    AuditLog.objects.for_retention().filter(note__contains=CODE).delete()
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
        AuditLog.objects.for_retention().filter(note__contains=CODE).delete()
        AuditLog.objects.for_retention().filter(entity="RoomWindow", entity_id__in=[str(p) for p in old_pks]).delete()
        assert not Room.objects.filter(code__startswith="DRILL-").exists()
        assert Room.objects.count() == rooms_before  # scratch reversed, seed untouched

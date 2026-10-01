"""A1 S3 — runtime-editable room windows. Times are DATA, never code."""
from django.db import models


class RoomWindow(models.Model):
    room = models.ForeignKey("scheduler.Room", on_delete=models.CASCADE, related_name="window_rows")
    days = models.JSONField(default=list)  # 0=Mon..6=Sun
    start = models.CharField(max_length=5)  # HH:MM
    end = models.CharField(max_length=5)
    applies_to = models.CharField(max_length=32, default="MOCK:freshers")

    def to_contract(self) -> dict:
        return {"days": list(self.days), "start": self.start, "end": self.end, "applies_to": self.applies_to}

    def __str__(self) -> str:
        return f"{self.room_id}:{self.start}-{self.end}"


def windows_for(room_code: str, rows) -> list[dict]:
    """Build frozen Room.windows[] from DB rows (pure, no solver import)."""
    return [r.to_contract() for r in rows if str(r.room_id) == str(room_code) or getattr(r.room, "code", None) == room_code]

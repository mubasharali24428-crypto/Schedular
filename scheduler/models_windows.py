"""A1 S3 — runtime-editable room windows. Times are DATA, never code.

Enhanced to support both MOCK and official lab schedules with department/semester specificity.
"""
from django.db import models
from django.utils import timezone
class RoomWindow(models.Model):
    room = models.ForeignKey("scheduler.Room", on_delete=models.CASCADE, related_name="window_rows")
    days = models.JSONField(default=list)  # 0=Mon..6=Sun
    start = models.CharField(max_length=5)  # HH:MM
    end = models.CharField(max_length=5)
    applies_to = models.CharField(max_length=32, default="MOCK:freshers")
    
    # Enhanced fields for official lab tracking
    is_official = models.BooleanField(default=False)
    source = models.CharField(max_length=32, choices=[("MOCK", "MOCK"), ("official", "official"), ("manual", "manual")], default="MOCK")
    department = models.CharField(max_length=32, null=True, blank=True)  # Department-specific windows
    semester = models.CharField(max_length=16, null=True, blank=True)  # Semester specificity
    last_updated = models.DateTimeField(auto_now=True)
    last_updated_by = models.CharField(max_length=128, blank=True)  # Who made the change
    
    def to_contract(self) -> dict:
        return {"days": list(self.days), "start": self.start, "end": self.end, "applies_to": self.applies_to}
    
    def to_official_contract(self) -> dict:
        """Contract for official lab windows with full metadata."""
        contract = self.to_contract()
        contract.update({
            "is_official": self.is_official,
            "source": self.source,
            "department": self.department,
            "semester": self.semester,
            "last_updated": self.last_updated.isoformat(),
            "last_updated_by": self.last_updated_by,
        })
        return contract
    
    def __str__(self) -> str:
        if self.is_official:
            dept_sem = f"{self.department}/{self.semester}" if self.department and self.semester else ""
            return f"{self.room_id}:{self.start}-{self.end} [{dept_sem}]".strip()
        return f"{self.room_id}:{self.start}-{self.end}"


def windows_for(room_code: str, rows) -> list[dict]:
    """Build frozen Room.windows[] from DB rows (pure, no solver import)."""
    return [r.to_contract() for r in rows if str(r.room_id) == str(room_code) or getattr(r.room, "code", None) == room_code]


def official_windows_for(room_code: str, department: str = None, semester: str = None, rows=None) -> list[dict]:
    """Build official Room.windows[] from DB rows with department/semester filtering."""
    if rows is None:
        rows = RoomWindow.objects.all()
    
    filtered = rows.filter(is_official=True)
    if department:
        filtered = filtered.filter(department=department)
    if semester:
        filtered = filtered.filter(semester=semester)
    
    return [r.to_official_contract() for r in filtered 
            if str(r.room_id) == str(room_code) or getattr(r.room, "code", None) == room_code]


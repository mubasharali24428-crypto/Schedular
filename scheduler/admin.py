"""A1 S6 — admin registrations (Admin/HR full edit; teacher zero edit)."""
from django.contrib import admin

from .models import ChangeRequest, Room, Session
from .models_assignments import Assignment
from .models_version import AppUser, TimetableVersion
from .models_windows import RoomWindow


@admin.register(Room)
class RoomAdmin(admin.ModelAdmin):
    list_display = ("code", "capacity", "type", "home_dept", "erp_id")


@admin.register(Session)
class SessionAdmin(admin.ModelAdmin):
    list_display = ("code", "course", "duration_min", "is_merged", "combined_strength")


@admin.register(RoomWindow)
class RoomWindowAdmin(admin.ModelAdmin):
    list_display = ("room", "start", "end", "applies_to")


@admin.register(Assignment)
class AssignmentAdmin(admin.ModelAdmin):
    list_display = ("version", "session_id", "day_name", "start", "end", "room_id")

    @admin.display(description="Day")
    def day_name(self, obj) -> str:
        return obj.day_name()


admin.site.register(ChangeRequest)
admin.site.register(TimetableVersion)
admin.site.register(AppUser)

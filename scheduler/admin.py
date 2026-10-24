"""A1 S6 — admin registrations (Admin/HR full edit; teacher zero edit)."""
from django.contrib import admin
from django import forms

from .models import ChangeRequest, Room, Session
from .models_assignments import Assignment
from .models_notify import WebhookEndpoint
from .models_publish import PublishEvent, WebhookDelivery
from .models_recurrence import MeetingException, RecurringMeeting, Term, TermEvent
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


@admin.register(Term)
class TermAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "start_date", "end_date", "timezone")


@admin.register(RecurringMeeting)
class RecurringMeetingAdmin(admin.ModelAdmin):
    list_display = ("code", "term", "session", "room", "days", "start", "end")
    list_filter = ("term",)


@admin.register(MeetingException)
class MeetingExceptionAdmin(admin.ModelAdmin):
    list_display = ("meeting", "date", "kind", "new_date", "new_day", "new_room")
    list_filter = ("kind",)


@admin.register(TermEvent)
class TermEventAdmin(admin.ModelAdmin):
    list_display = ("code", "title", "term", "kind", "start_date", "end_date")
    list_filter = ("term", "kind")


# --- 2.7: the webhook registry + outbox viewer --------------------------------


class WebhookEndpointForm(forms.ModelForm):
    """The secret is write-only: admins set it, nobody reads it back (the
    row stores the encrypted envelope; the plain value never re-renders)."""
    secret = forms.CharField(
        required=False, widget=forms.PasswordInput(render_value=False),
        help_text="HMAC signing secret for this endpoint. Leave blank to keep the current one.",
    )

    class Meta:
        model = WebhookEndpoint
        fields = ("label", "url", "active", "secret")

    def save(self, commit=True):
        endpoint = super().save(commit=False)
        plaintext = self.cleaned_data.get("secret") or ""
        if plaintext:
            endpoint.set_secret(plaintext)  # fails closed with no master key
        if commit:
            endpoint.save()
        return endpoint


@admin.register(WebhookEndpoint)
class WebhookEndpointAdmin(admin.ModelAdmin):
    form = WebhookEndpointForm
    list_display = ("label", "url", "active", "has_secret", "created_at")
    list_editable = ("active",)

    @admin.display(boolean=True, description="Secret set")
    def has_secret(self, obj) -> bool:
        return bool(obj._secret_encrypted)


@admin.register(PublishEvent)
class PublishEventAdmin(admin.ModelAdmin):
    """The outbox viewer: one row per successful publish, payload readable."""
    list_display = ("event_id", "version", "created_at")
    search_fields = ("event_id",)
    readonly_fields = ("event_id", "version", "idempotency_key", "payload_pretty", "created_at")

    @admin.display(description="Payload")
    def payload_pretty(self, obj) -> str:
        import json

        return json.dumps(obj.payload, indent=2, sort_keys=True)

    def has_add_permission(self, request) -> bool:
        return False  # events are written by the publish transaction, not by hand

    def has_change_permission(self, request, obj=None) -> bool:
        return False  # the outbox is append-only; the viewer reads


@admin.register(WebhookDelivery)
class WebhookDeliveryAdmin(admin.ModelAdmin):
    list_display = ("delivery_id", "event", "url", "ok", "status_code",
                    "attempts", "next_attempt_at", "delivered_at")
    list_filter = ("ok",)
    search_fields = ("delivery_id", "url")

    def has_add_permission(self, request) -> bool:
        return False  # deliveries are minted by the dispatcher

"""A1 backend app config (S1 scaffold, no models yet)."""
from django.apps import AppConfig


class SchedulerConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "scheduler"

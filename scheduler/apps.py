"""A1 backend app config (S1 scaffold, no models yet)."""
from django.apps import AppConfig
from django.conf import settings


class SchedulerConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "scheduler"

    def ready(self):
        # `ai/` is Django-free by contract (tests_e2e/test_import_boundaries.py),
        # so the one outbound-policy switch it needs is injected here. The check
        # reads settings lazily, which is also why `override_settings` works.
        from ai import providers

        providers.set_private_base_url_policy(
            lambda: getattr(settings, "ALLOW_PRIVATE_LLM_BASE_URL", False)
        )

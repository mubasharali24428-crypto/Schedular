"""Project URLs — FaceScope parity: auth flow + health probes + UI routes.

Was `urlpatterns = []` (A1 S1 stub) until the A0 reachability unblock; this
session adds the `/accounts/` login/logout pair and the `/healthz`+`/readyz`
probes modelled on FaceScope's `/api/health`+`/api/ready`.
"""
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path, reverse_lazy

from scheduler import health
from scheduler.api import api
from scheduler.auth_views import PasswordResetView
from scheduler.views_ai import ai_assistant_patterns
from scheduler.views_student_api import student_api_urls
from scheduler.views_advanced_ai import advanced_ai_scheduling, execute_advanced_tool
from scheduler.views_advanced_ai_api import list_advanced_tools, execute_advanced_tool as api_execute_advanced_tool

urlpatterns = [
    path("admin/", admin.site.urls),
    # Session auth (stack-locked equivalent of FaceScope's JWT flow).
    path(
        "accounts/login/",
        auth_views.LoginView.as_view(template_name="login.html"),
        name="login",
    ),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    # Self-service password change. Mounted under /accounts/ so the middleware's
    # write-role gate does not require a roster role to change one's own password.
    path(
        "accounts/password/",
        auth_views.PasswordChangeView.as_view(
            template_name="password_change.html",
            success_url=reverse_lazy("ui:settings"),
        ),
        name="settings_password",
    ),
    # Self-service recovery. Django's token is single-use and expires; the
    # custom view refuses quietly when SMTP is unconfigured and caps requests.
    path("accounts/password-reset/", PasswordResetView.as_view(), name="password_reset"),
    path(
        "accounts/password-reset/done/",
        auth_views.PasswordResetDoneView.as_view(template_name="password_reset_done.html"),
        name="password_reset_done",
    ),
    path(
        "accounts/reset/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(
            template_name="password_reset_confirm.html",
            success_url=reverse_lazy("password_reset_complete"),
        ),
        name="password_reset_confirm",
    ),
    path(
        "accounts/reset/done/",
        auth_views.PasswordResetCompleteView.as_view(
            template_name="password_reset_complete.html"),
        name="password_reset_complete",
    ),
    # Health probes: liveness vs readiness (FaceScope pattern).
    path("healthz/", health.healthz, name="healthz"),
    path("readyz/", health.readyz, name="readyz"),
    path("metrics/", health.metrics, name="metrics"),
    path("metrics/db_size/", health.db_size_estimate, name="db_size_estimate"),
    # Published-read API v1 (P49): token auth, published-only (ERP lane).
    path("api/", api.urls),
    # Student API (Phase 2) — student-facing timetable access.
    path("api/v1/", include(student_api_urls)),
    # AI Assistant (A4 lane) — tool execution, proposal review, AI chat.
    path("ai/", include(ai_assistant_patterns)),
    # Advanced AI scheduling (Phase 2 Enhancement) — conflict resolution, optimization, semester planning.
    path("ai/advanced/", advanced_ai_scheduling, name="advanced_ai_scheduling"),
    path("ai/advanced/execute/", execute_advanced_tool, name="execute_advanced_tool"),
    path("ai/advanced/api/tools/", api_execute_advanced_tool, name="api_execute_advanced_tool"),
    path("ai/advanced/api/list/", list_advanced_tools, name="list_advanced_tools"),
    path("", include("scheduler.views_ui_urls")),
]
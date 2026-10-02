"""Project URLs — FaceScope parity: auth flow + health probes + UI routes.

Was `urlpatterns = []` (A1 S1 stub) until the A0 reachability unblock; this
session adds the `/accounts/` login/logout pair and the `/healthz`+`/readyz`
probes modelled on FaceScope's `/api/health`+`/api/ready`.
"""
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from scheduler import health
from scheduler.api import api

urlpatterns = [
    path("admin/", admin.site.urls),
    # Session auth (stack-locked equivalent of FaceScope's JWT flow).
    path(
        "accounts/login/",
        auth_views.LoginView.as_view(template_name="login.html"),
        name="login",
    ),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    # Health probes: liveness vs readiness (FaceScope pattern).
    path("healthz/", health.healthz, name="healthz"),
    path("readyz/", health.readyz, name="readyz"),
    # Published-read API v1 (P49): token auth, published-only (ERP lane).
    path("api/", api.urls),
    path("", include("scheduler.views_ui_urls")),
]

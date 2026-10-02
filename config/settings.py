"""Django settings — FaceScope-parity hardening (A0 unblock, 2026-09-30).

Security alignment with FaceScope v2, stack-locked (no new libraries):
* secrets and hosts come from the environment (FaceScope `.env` pattern);
  the scaffold default key is only tolerated while DEBUG=True.
* cookie/header hardening + prod TLS flags.
* NIST-style password validators (FaceScope `services/password_policy.py`):
  min length 10, common-password denylist, no 4-runs, no sequences, numeric.
* `SecurityMiddleware` (scheduler.security) adds the login/role gate, the
  audit actor/IP context and the 10/min login throttle.
* `SCHED_REQUIRE_LOGIN` defaults to `not DEBUG`: enforced in production,
  open in development so the pilot loop and existing tests stay unchanged.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name, "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


# --- Core ------------------------------------------------------------------
DEBUG = _env_bool("DJANGO_DEBUG", True)
SECRET_KEY = _env(
    "DJANGO_SECRET_KEY",
    # Insecure scaffold key: refused once DEBUG is off (FaceScope refuses a
    # missing/short JWT secret the same way).
    "" if not DEBUG else "django-insecure-scaffold-only-change-me",
)
if not DEBUG and (not SECRET_KEY or len(SECRET_KEY) < 32):
    raise ValueError(
        "DJANGO_SECRET_KEY must be set to >=32 chars when DEBUG=0. "
        "Generate one with: openssl rand -hex 32"
    )

ALLOWED_HOSTS = [
    host.strip()
    for host in _env("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "scheduler",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "scheduler.security.SecurityMiddleware",  # audit ctx + login/role gate + throttle
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "scheduler.security.current_role",  # role shown in the sidebar card
            ]
        },
    }
]

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]

# --- Security (FaceScope parity) -------------------------------------------
# Cookie/header hardening — always on.
SESSION_COOKIE_HTTPONLY = True
CSRF_COOKIE_HTTPONLY = True
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"

# TLS flags only in production (DEBUG=0); opt out with DJANGO_SSL_REDIRECT=0
# for a plain-HTTP internal pilot.
if not DEBUG:
    SECURE_SSL_REDIRECT = _env_bool("DJANGO_SSL_REDIRECT", True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(_env("DJANGO_HSTS_SECONDS", "0"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = SECURE_HSTS_SECONDS > 0
    SECURE_HSTS_PRELOAD = SECURE_HSTS_SECONDS > 0

# NIST SP 800-63B style policy — ported from FaceScope
# services/password_policy.py: length is primary; denylist + no-runs +
# no-sequences + similarity/numeric guards reject trivially guessable secrets.
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
    {"NAME": "scheduler.security.NoRepeatRunValidator"},
    {"NAME": "scheduler.security.NoSequenceValidator"},
]

# Auth flow — session auth is the stack-locked equivalent of FaceScope's JWT.
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "ui:dashboard"
LOGOUT_REDIRECT_URL = "login"

# Access gate: enforced in production, off while DEBUG so the pilot/dev loop
# and the existing suite behave exactly as before. Env can force either way.
SCHED_REQUIRE_LOGIN = _env_bool("SCHED_REQUIRE_LOGIN", not DEBUG)
# Published-read API v1 (P49 A0 wiring): bearer token for ERP callers.
# Empty default = fail-closed (every API request 401s until configured).
SCHED_API_TOKEN = _env("SCHED_API_TOKEN", "")
# FaceScope RATE_LIMIT_DISABLED escape hatch (tests / trusted networks).
SCHED_RATE_LIMIT_DISABLED = _env_bool("SCHED_RATE_LIMIT_DISABLED", False)

# Cache backing the login throttle (Django built-in locmem; Redis is a
# documented S11 step when the pilot scales beyond one process).
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "scheduler-security",
    }
}

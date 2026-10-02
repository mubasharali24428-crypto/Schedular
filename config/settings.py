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


def _env_int(name: str, default: int) -> int:
    raw = _env(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _csrf_trusted_origins(hosts: list) -> list:
    """https origins derived from ALLOWED_HOSTS (local/test names skipped)."""
    origins = []
    for host in (h.strip() for h in hosts):
        if not host or "://" in host or host in ("localhost", "127.0.0.1", "testserver", "*"):
            continue
        if host.startswith("."):
            origins.append("https://*" + host)
        else:
            origins.append("https://" + host)
    return origins


def _admin_list(raw: str) -> list:
    """Parse 'a@x.edu, Name <b@x.edu>' into [(name, email)] (ADMINS shape)."""
    out = []
    for chunk in (c.strip() for c in raw.split(",")):
        if "<" in chunk and chunk.endswith(">"):
            name, email = chunk.rsplit("<", 1)
            email = email[:-1].strip()
            if "@" in email:
                out.append((name.strip() or email, email))
        elif "@" in chunk:
            out.append((chunk, chunk))
    return out


def _hsts_flags(seconds: int) -> tuple:
    """Subdomains+preload follow HSTS on/off (never half-enabled)."""
    on = seconds > 0
    return (on, on)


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

# TLS flags only in production (DEBUG=0). HSTS defaults to 1yr (W004-clean);
# DJANGO_HSTS_SECONDS=0 opts out (subdomains/preload follow automatically).
if not DEBUG:
    SECURE_SSL_REDIRECT = _env_bool("DJANGO_SSL_REDIRECT", True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = _env_int("DJANGO_HSTS_SECONDS", 31536000)
    SECURE_HSTS_INCLUDE_SUBDOMAINS, SECURE_HSTS_PRELOAD = _hsts_flags(SECURE_HSTS_SECONDS)

# Explicit env wins, else https per host (dev hosts derive to [] = default).
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in _env("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
] or _csrf_trusted_origins(ALLOWED_HOSTS)

# Explicit pins of Django defaults (dev-effective behavior unchanged).
SESSION_COOKIE_AGE = _env_int("DJANGO_SESSION_COOKIE_AGE", 1209600)
DATA_UPLOAD_MAX_NUMBER_OF_FIELDS = _env_int("DJANGO_DATA_UPLOAD_MAX_NUMBER_OF_FIELDS", 1000)

# Error-mail recipients ("a@x.edu, Name <b@x.edu>"); empty = unset (default).
ADMINS = _admin_list(_env("DJANGO_ADMINS", ""))
MANAGERS = _admin_list(_env("DJANGO_MANAGERS", ""))

# Minimal logging (P67 owns structured): console at INFO, level env-tunable.
_LOG_LEVEL = _env("DJANGO_LOG_LEVEL", "INFO").strip().upper()
if _LOG_LEVEL not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
    _LOG_LEVEL = "INFO"
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": _LOG_LEVEL},
}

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

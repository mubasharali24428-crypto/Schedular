"""Django settings — FaceScope-parity hardening (A0 unblock, 2026-09-30).

Security alignment with FaceScope v2, stack-locked (no new libraries):
* secrets and hosts come from the environment (FaceScope `.env` pattern);
  the scaffold default key is only tolerated while DEBUG=True.
* cookie/header hardening + prod TLS flags.
* NIST-style password validators (FaceScope `services/password_policy.py`):
  min length 10, common-password denylist, no 4-runs, no sequences, numeric.
* `SecurityMiddleware` (scheduler.security) adds the login/role gate, the
  audit actor/IP context and the 10/min login throttle.
* `DEBUG` defaults to OFF: this module is the production posture (login gate on,
  TLS flags, a real DJANGO_SECRET_KEY required), and it is what `gunicorn
  config.wsgi` loads. `config.settings_dev` turns DEBUG on for `manage.py` and
  pytest, so local work needs no environment.
* `SCHED_REQUIRE_LOGIN` defaults to `not DEBUG`: enforced in production,
  open in development so the pilot loop and existing tests stay unchanged.
* Postgres opt-in via DATABASE_URL (dj-database-url); SQLite default with WAL.
"""
import logging
import os
import sys
from pathlib import Path

import dj_database_url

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
DEBUG = _env_bool("DJANGO_DEBUG", False)
SECRET_KEY = _env(
    "DJANGO_SECRET_KEY",
    # Insecure scaffold key: refused once DEBUG is off (FaceScope refuses a
    # missing/short JWT secret the same way).
    "" if not DEBUG else "django-insecure-scaffold-only-change-me",
)
if not DEBUG and (not SECRET_KEY or len(SECRET_KEY) < 32):
    raise ValueError(
        "DJANGO_SECRET_KEY must be set to >=32 chars when DEBUG=0. "
        "Generate one with: openssl rand -hex 32. "
        "For local development use manage.py (config.settings_dev) or export DJANGO_DEBUG=1."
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
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "scheduler.security.SecurityMiddleware",  # audit ctx + login/role gate + throttle
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

# --- Database ----------------------------------------------------------------
# DATABASE_URL opt-in for Postgres (dj-database-url). Default = local SQLite with WAL.
# TEST block: SQLite gets :memory:; Postgres uses Django's default test_ prefix.
_db_url = _env("DATABASE_URL", "")
if _db_url:
    DATABASES = {"default": dj_database_url.parse(_db_url, conn_max_age=60)}
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
            "OPTIONS": {
                "init_command": "PRAGMA journal_mode=WAL; PRAGMA busy_timeout=5000; PRAGMA synchronous=NORMAL;",
                # Take the write lock at BEGIN (waiting up to busy_timeout) instead of failing on a
                # read->write upgrade; this is also what serialises the audit hash chain (R4.1).
                "transaction_mode": "IMMEDIATE",
            },
            "TEST": {
                "NAME": ":memory:",
            },
        }
    }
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
                "scheduler.context_processors.breadcrumbs",
                "scheduler.security.current_role",  # role shown in the sidebar card
                "scheduler.notify_context.unread_notifications",  # 2.1 bell badge
            ]
        },
    }
]

STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"
# Hashed (manifest) names need `collectstatic` to have run, so they are production-only.
# A fresh checkout has no manifest, and the test runner forces DEBUG off when rendering
# {% static %}, so every template test would raise "Missing staticfiles manifest entry".
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}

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

# SMTP configuration must reach the actual container process, not just tests
# using override_settings. Defaults match Django; credentials stay in the env.
EMAIL_BACKEND = _env("EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = _env("EMAIL_HOST", "localhost")
EMAIL_PORT = _env_int("EMAIL_PORT", 25)
EMAIL_HOST_USER = _env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = _env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = _env_bool("EMAIL_USE_TLS", False)
EMAIL_USE_SSL = _env_bool("EMAIL_USE_SSL", False)
EMAIL_TIMEOUT = _env_int("EMAIL_TIMEOUT", 30) if _env("EMAIL_TIMEOUT") else None
DEFAULT_FROM_EMAIL = _env("DEFAULT_FROM_EMAIL", "webmaster@localhost")
SERVER_EMAIL = _env("SERVER_EMAIL", "root@localhost")

# --- Trusted Proxy Configuration (Fix #40) -----------------------------------
# Proxies whose X-Forwarded-* headers this app is allowed to believe: a
# comma-separated list of IPs or CIDRs, e.g.
#   SCHED_TRUSTED_PROXIES=10.0.0.7,172.16.0.0/12
# DEFAULT IS EMPTY = TRUST NOTHING. X-Forwarded-For and X-Real-IP are set by the
# caller, so with no entry configured `client_ip()` records REMOTE_ADDR instead —
# the one address the client cannot forge. Populate this ONLY with the real
# reverse-proxy addresses; see scheduler/security.py::client_ip, which walks the
# chain right-to-left and stops at the first hop outside this list.
SCHED_TRUSTED_PROXIES = _env("SCHED_TRUSTED_PROXIES", "")

# Uncomment when Django itself should honour the proxy's scheme/host/port:
# SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# USE_X_FORWARDED_HOST = True
# USE_X_FORWARDED_PORT = True

# --- BYOK Credential Encryption (Fix #43) -------------------------------------
# Master key for the envelope encryption of stored provider credentials
# (scheduler/crypto.py, whose SETTING constant is this name). Mint one with
# `manage.py generate_credential_key`, which only PRINTS it; putting the value in
# the environment is a deployment decision (secret store, .env, compose
# `environment:`) - never in the image or CI. Minimum 32 bytes, the same floor as
# DJANGO_SECRET_KEY: a shorter value is refused, not stretched.
# SECURITY CONSEQUENCE when unset (the default): the app still checks, migrates and
# serves everything that is not a provider credential; reading or writing one
# raises MasterKeyMissing, and save() refuses plaintext besides - so no key can
# be stored at all. That is fail-closed by design, not a fallback to cleartext.
SCHED_CREDENTIAL_KEY = _env("SCHED_CREDENTIAL_KEY", "")

# --- Logging (P52 — structured JSON, rotation, ADMINS mail) -----------------
# Env (all optional; no code change needed to retune):
#   DJANGO_LOG_LEVEL        DEBUG|INFO|WARNING|ERROR|CRITICAL  (default INFO)
#   DJANGO_LOG_DIR          log directory       (default BASE_DIR/logs)
#   DJANGO_LOG_FILE         file name or path   (default scheduler.log)
#   DJANGO_LOG_MAX_BYTES    rotate at           (default 5 MiB)
#   DJANGO_LOG_BACKUP_COUNT rotated files kept  (default 5)
#   DJANGO_LOG_TO_FILE      0 drops the file handler (console only)
#   DJANGO_LOG_MAIL         0 drops ADMINS mail (prod-only by construction)
_LOG_LEVEL = _env("DJANGO_LOG_LEVEL", "INFO").strip().upper()
if _LOG_LEVEL not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
    _LOG_LEVEL = "INFO"
_LOG_DIR = _env("DJANGO_LOG_DIR", str(BASE_DIR / "logs"))
_LOG_FILE = _env("DJANGO_LOG_FILE", "scheduler.log")
_LOG_PATH = _LOG_FILE if os.path.isabs(_LOG_FILE) else os.path.join(_LOG_DIR, _LOG_FILE)
_LOG_MAX_BYTES = max(4096, _env_int("DJANGO_LOG_MAX_BYTES", 5 * 1024 * 1024))
_LOG_BACKUP_COUNT = max(1, _env_int("DJANGO_LOG_BACKUP_COUNT", 5))
_LOG_TO_FILE = _env_bool("DJANGO_LOG_TO_FILE", True)
# ADMINS mail needs DEBUG=0 (Django's RequireDebugFalse), a non-empty ADMINS
# (AdminEmailHandler no-ops otherwise) and DJANGO_LOG_MAIL=1 (default), so an
# unset DJANGO_ADMINS stays silent exactly as docs/error_reporting.md decides.
_LOG_MAIL = _env_bool("DJANGO_LOG_MAIL", True) and not DEBUG and bool(ADMINS)


def _log_dir_ready(path: str) -> bool:
    """Create + probe the log dir. False = drop the file handler, never raise."""
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        return False
    return os.access(path, os.W_OK | os.X_OK)


def _build_logging(log_path, level, max_bytes, backup_count,
                   file_enabled=True, mail_enabled=False) -> dict:
    """JSON lines on console + a rotating file + ADMINS mail, all id-filtered.

    Built as a function, not a dict literal, so the failure mode is testable:
    an unwritable log directory drops the file handler and the app still starts
    and still logs to console. A broken logging config must never be a
    startup outage.
    """
    filters = {
        "request_id": {"()": "scheduler.logfields.RequestIdFilter"},
        "require_debug_false": {"()": "django.utils.log.RequireDebugFalse"},
    }
    formatters = {
        "json": {"()": "scheduler.logfields.JsonFormatter"},
        # Readable body for the operator's inbox; %(request_id)s resolves
        # because the request_id filter is attached to that handler.
        "mail": {"format": "{levelname} {name} {request_id} {message}", "style": "{"},
    }
    handlers = {
        # stderr, as before — but structured JSON, so log aggregation works.
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "filters": ["request_id"],
        },
    }
    file_ok = bool(file_enabled) and _log_dir_ready(os.path.dirname(log_path) or ".")
    if file_ok:
        handlers["file"] = {
            "class": "logging.handlers.RotatingFileHandler",
            "formatter": "json",
            "filters": ["request_id"],
            "filename": log_path,
            "maxBytes": max_bytes,
            "backupCount": backup_count,
            "encoding": "utf-8",
        }
    mail = []
    if mail_enabled:
        mail = ["mail_admins"]
        handlers["mail_admins"] = {
            "class": "django.utils.log.AdminEmailHandler",
            "level": "ERROR",
            "formatter": "mail",
            "filters": ["request_id", "require_debug_false"],
        }
    # 5.3: ERROR+ records on the app's loggers become ErrorEvent rows,
    # correlated by the same request_id filter every other handler runs.
    # Never fatal by construction (error_report.ErrorReportHandler swallows).
    handlers["error_report"] = {
        "class": "scheduler.error_report.ErrorReportHandler",
        "level": "ERROR",
        "filters": ["request_id"],
    }
    # django.request and django.security are NOT on by default in Django, so
    # they are pinned here; propagate=False stops one record being emitted
    # twice on its way up to root.
    base = ["console"] + (["file"] if file_ok else [])
    captured = ["error_report"]
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": filters,
        "formatters": formatters,
        "handlers": handlers,
        "loggers": {
            "django": {"level": "INFO", "propagate": True},  # no handlers -> root
            "django.server": {"handlers": base, "level": "INFO", "propagate": False},
            "django.request": {"handlers": base + mail + captured, "level": "ERROR", "propagate": False},
            "django.security": {"handlers": base + mail, "level": "WARNING", "propagate": False},
            "scheduler": {"level": level, "handlers": captured, "propagate": True},
        },
        "root": {"handlers": base, "level": level},
    }


LOGGING = _build_logging(
    _LOG_PATH, _LOG_LEVEL, _LOG_MAX_BYTES, _LOG_BACKUP_COUNT,
    file_enabled=_LOG_TO_FILE, mail_enabled=_LOG_MAIL,
)


def _safe_logging_config(logging_settings) -> None:
    """dictConfig that can never take the process down (Django LOGGING_CONFIG).

    A bad formatter path, an unwritable/rotated-away log file or a malformed
    LOGGING dict degrades to plain stderr logging instead of killing startup —
    losing JSON lines is recoverable, a dead service is not.
    """
    from logging.config import dictConfig

    try:
        dictConfig(logging_settings)
    except Exception:  # noqa: BLE001 — logging must never break the app
        detail = logging_settings.get("formatters") if isinstance(logging_settings, dict) else None
        sys.stderr.write(
            f"[scheduler] LOGGING config failed ({detail!r}); "
            "falling back to plain stderr logging\n"
        )
        root = logging.getLogger()
        for handler in list(root.handlers):
            root.removeHandler(handler)
        logging.basicConfig(
            level=logging.INFO, format="%(levelname)s %(name)s %(message)s", stream=sys.stderr
        )


LOGGING_CONFIG = "config.settings._safe_logging_config"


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
# Read-only maintenance mode (4.10): unsafe methods get 503, health/exports/
# login stay up. Read per-request so flipping the env + restart takes effect.
SCHED_READ_ONLY = _env_bool("SCHED_READ_ONLY", False)
SCHED_API_RATE_LIMIT = int(_env("SCHED_API_RATE_LIMIT", "120"))
SCHED_API_RATE_WINDOW = int(_env("SCHED_API_RATE_WINDOW", "60"))
# External audit anchor file (4.8): where anchor_audit appends the chain head.
# Empty = <BASE_DIR>/var/audit_anchor.jsonl.
SCHED_AUDIT_ANCHOR_PATH = _env("SCHED_AUDIT_ANCHOR_PATH", "")
# Published-read API v1 (P49 A0 wiring): bearer token for ERP callers.
# Empty default = fail-closed (every API request 401s until configured).
SCHED_API_TOKEN = _env("SCHED_API_TOKEN", "")
# Publish webhook (P53): URL + secret = HMAC-signed POST on publish; URL set
# without a secret refuses to send (fail-closed); blank URL = no sends. Read
# from the environment like every other deploy value (they were settings-only,
# so no deployment could actually configure the webhook).
SCHED_WEBHOOK_URL = _env("SCHED_WEBHOOK_URL", "")
# C2 web push (self-hosted VAPID). Delivery is skipped (never an error) when
# these are unset or pywebpush is not installed — the inbox/email channels stand.
SCHED_VAPID_PRIVATE_KEY = _env("SCHED_VAPID_PRIVATE_KEY", "")
SCHED_VAPID_PUBLIC_KEY = _env("SCHED_VAPID_PUBLIC_KEY", "")
SCHED_VAPID_SUBJECT = _env("SCHED_VAPID_SUBJECT", "mailto:ops@example.edu")
SCHED_WEBHOOK_SECRET = _env("SCHED_WEBHOOK_SECRET", "")
# P1.10: API v1 deprecation. Empty = no Sunset header (Deprecation header still
# emitted); an ISO date like "2027-04-30" is emitted as an RFC 8594 HTTP-date.
SCHED_API_V1_SUNSET = _env("SCHED_API_V1_SUNSET", "")
# FaceScope RATE_LIMIT_DISABLED escape hatch (tests / trusted networks).
SCHED_RATE_LIMIT_DISABLED = _env_bool("SCHED_RATE_LIMIT_DISABLED", False)
# 1.6: per-user throttle on the mutating AI tool endpoints (/ai/ai/,
# /ai/advanced/execute/, /ai/advanced/api/tools/) — 30 calls per 5 minutes,
# fail-open like the login throttle. Refusals are free; only authorized
# write-role calls consume the budget.
SCHED_AI_TOOL_RATE_LIMIT = _env_int("SCHED_AI_TOOL_RATE_LIMIT", 30)
SCHED_AI_TOOL_RATE_WINDOW = _env_int("SCHED_AI_TOOL_RATE_WINDOW", 300)
# Per-account daily model-call budget shared by every chat surface
# (assistant workspace, BYOK console, legacy /ai/ai/). 0 = unlimited. Calls,
# not tokens, are the counter: token accounting is provider-specific and would
# need a new dependency, while a call cap already bounds runaway spend.
SCHED_LLM_DAILY_CALLS = _env_int("SCHED_LLM_DAILY_CALLS", 200)
# Archived assistant conversations older than this many days are eligible for
# `manage.py prune_conversations`. 0 = keep forever (the default; deletion is
# opt-in). Active conversations are never eligible.
SCHED_CONVERSATION_RETENTION_DAYS = _env_int("SCHED_CONVERSATION_RETENTION_DAYS", 0)

# BYOK outbound policy (ai/providers.py + ai/netguard.py), read by
# scheduler/views_ui.py. Default off (strict): a stored `base_url` that is not a
# public https endpoint is refused at save time.
# SECURITY CONSEQUENCE when enabled: permits LOOPBACK ONLY -- http or https, any
# port, `localhost`/127.0.0.1/::1 -- for a model server on this same host
# (Ollama, LM Studio, vLLM). It deliberately does NOT relax anything else:
# cloud metadata (169.254.169.254) and the RFC1918/link-local ranges still go
# through ai/netguard.validate_url() and are still refused. Enabling it means
# trusting that only this host's own loopback service answers there, which is
# the operator's call, not a default.
ALLOW_PRIVATE_LLM_BASE_URL = _env_bool("ALLOW_PRIVATE_LLM_BASE_URL", False)

# Cache backing the login throttle. File-backed (not locmem) so the 10/min
# login throttle is shared across gunicorn workers on one box; Redis is the
# documented S11 step when scaling past one host.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.filebased.FileBasedCache",
        "LOCATION": str(BASE_DIR / ".cache" ),
    }
}

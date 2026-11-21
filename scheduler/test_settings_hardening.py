"""P63 (A1) — prod hardening pass 2: helpers + secure-shaped defaults."""


from django.conf import settings

from config import settings as live


def test_smtp_configuration_reaches_a_fresh_process():
    import json
    import os
    import subprocess
    import sys

    defaults = {
        "EMAIL_BACKEND": "django.core.mail.backends.smtp.EmailBackend",
        "EMAIL_HOST": "localhost", "EMAIL_PORT": 25,
        "EMAIL_HOST_USER": "", "EMAIL_HOST_PASSWORD": "",
        "EMAIL_USE_TLS": False, "EMAIL_USE_SSL": False, "EMAIL_TIMEOUT": None,
        "DEFAULT_FROM_EMAIL": "webmaster@localhost", "SERVER_EMAIL": "root@localhost",
    }
    configured = dict(defaults, EMAIL_HOST="mailpit", EMAIL_PORT=1025,
                      EMAIL_HOST_USER="local-user", EMAIL_HOST_PASSWORD="test-only",
                      EMAIL_USE_TLS=True, EMAIL_TIMEOUT=12,
                      DEFAULT_FROM_EMAIL="scheduler@example.test",
                      SERVER_EMAIL="errors@example.test")
    code = ("import json; from config import settings as s; "
            f"print(json.dumps({{k: getattr(s, k) for k in {list(defaults)!r}}}))")
    env = {k: v for k, v in os.environ.items() if k not in defaults}
    env.update(DJANGO_DEBUG="1", DJANGO_LOG_TO_FILE="0")
    for values in (defaults, configured):
        process_env = env.copy()
        if values is configured:
            process_env.update({k: str(v) for k, v in values.items()})
        result = subprocess.run([sys.executable, "-c", code], env=process_env,
                                capture_output=True, text=True, check=True)
        assert json.loads(result.stdout) == values


def test_env_helpers(monkeypatch):
    monkeypatch.setenv("T63_I", "42")
    monkeypatch.setenv("T63_BAD", "nope")
    assert live._env_int("T63_I", 0) == 42
    assert live._env_int("T63_BAD", 7) == 7
    assert live._env_int("T63_MISSING", 7) == 7
    assert live._env_bool("T63_MISSING", True) is True


def test_pure_helpers():
    assert live._csrf_trusted_origins(["example.edu"]) == ["https://example.edu"]
    assert live._csrf_trusted_origins([".example.edu"]) == ["https://*.example.edu"]
    assert live._csrf_trusted_origins(["localhost", "127.0.0.1", "testserver"]) == []
    assert live._admin_list("") == []
    assert live._admin_list("a@x.edu") == [("a@x.edu", "a@x.edu")]
    assert live._admin_list("Ops <b@x.edu>, nope") == [("Ops", "b@x.edu")]
    assert live._hsts_flags(31536000) == (True, True) and live._hsts_flags(0) == (False, False)


def test_secure_shaped_defaults():
    assert settings.X_FRAME_OPTIONS == "DENY"
    assert settings.SESSION_COOKIE_HTTPONLY and settings.CSRF_COOKIE_HTTPONLY
    assert settings.SECURE_CONTENT_TYPE_NOSNIFF
    assert settings.SECURE_REFERRER_POLICY == "same-origin"
    assert (settings.SESSION_COOKIE_AGE, settings.DATA_UPLOAD_MAX_NUMBER_OF_FIELDS) == (1209600, 1000)
    assert settings.CSRF_TRUSTED_ORIGINS == []
    assert settings.ADMINS == [] and settings.MANAGERS == []
    assert settings.LOGGING["root"]["handlers"] == ["console", "file"]
    assert settings.LOGGING["root"]["level"] == "INFO"


# --- P52: logging is no longer 5 lines (the old pin was the bug) -----------


def test_logging_shape_is_wired():
    cfg = settings.LOGGING
    assert cfg["formatters"]["json"]["()"] == "scheduler.logfields.JsonFormatter"
    assert cfg["filters"]["request_id"]["()"] == "scheduler.logfields.RequestIdFilter"
    assert cfg["handlers"]["console"]["formatter"] == "json"
    for name in ("django", "django.request", "django.security"):
        assert name in cfg["loggers"], f"{name} must be configured explicitly"
    # request_id/django.security are NOT on by default in Django.
    assert cfg["loggers"]["django.request"]["level"] == "ERROR"
    assert cfg["loggers"]["django.security"]["level"] == "WARNING"
    # No record may be emitted twice on its way up to root.
    for name in ("django.server", "django.request", "django.security"):
        assert cfg["loggers"][name]["propagate"] is False


def test_every_logging_handler_carries_the_request_id_filter():
    cfg = settings.LOGGING
    for name, handler in cfg["handlers"].items():
        assert "request_id" in handler.get("filters", []), name


def test_root_logger_keeps_the_console_handler_and_env_level():
    assert settings.LOGGING["root"]["handlers"][0] == "console"
    assert settings.LOGGING["root"]["level"] == "INFO"


def test_logging_dir_and_rotation_are_env_tunable(tmp_path, monkeypatch):
    monkeypatch.setenv("DJANGO_LOG_DIR", str(tmp_path / "nested"))
    monkeypatch.setenv("DJANGO_LOG_MAX_BYTES", "4096")
    monkeypatch.setenv("DJANGO_LOG_BACKUP_COUNT", "3")
    path = str(tmp_path / "nested" / "scheduler.log")
    cfg = live._build_logging(path, "WARNING", live._env_int("DJANGO_LOG_MAX_BYTES", 0),
                              live._env_int("DJANGO_LOG_BACKUP_COUNT", 0))
    file_handler = cfg["handlers"]["file"]
    assert (tmp_path / "nested").is_dir(), "the log dir must be created, not assumed"
    assert file_handler["class"] == "logging.handlers.RotatingFileHandler"
    assert (file_handler["filename"], file_handler["maxBytes"], file_handler["backupCount"]) == (
        path, 4096, 3)
    assert cfg["root"]["level"] == "WARNING"
    assert cfg["handlers"]["file"]["formatter"] == "json"


def test_bad_rotation_env_falls_back_to_the_defaults():
    assert live._env_int("DJANGO_LOG_MAX_BYTES", 1234) == 1234
    assert max(4096, live._env_int("DJANGO_LOG_MAX_BYTES", 0)) == 4096  # clamped
    assert max(1, live._env_int("DJANGO_LOG_BACKUP_COUNT", 0)) == 1


def test_unwritable_log_dir_drops_the_file_handler_and_still_logs_to_console():
    # /dev/null is a file, so makedirs under it always fails.
    cfg = live._build_logging("/dev/null/nope/scheduler.log", "INFO", 1024, 1)
    assert "file" not in cfg["handlers"]
    assert cfg["handlers"]["console"]["formatter"] == "json"
    assert cfg["root"]["handlers"] == ["console"]
    # 5.3: error capture rides with the base handlers wherever they go, and
    # never enters root (only the app's error-class loggers carry it).
    assert cfg["loggers"]["django.request"]["handlers"] == ["console", "error_report"]
    assert "error_report" not in cfg["root"]["handlers"]


def test_file_handler_can_be_switched_off_by_env(tmp_path):
    cfg = live._build_logging(str(tmp_path / "logs" / "scheduler.log"), "INFO", 1024, 1,
                              file_enabled=False)
    assert "file" not in cfg["handlers"]
    assert not (tmp_path / "logs").exists(), "disabled file logging must not even mkdir"


def test_mail_admins_is_gated_on_debug_zero_admins_and_the_env_switch():
    on = live._build_logging("/tmp", "INFO", 1024, 1, mail_enabled=True)
    assert on["handlers"]["mail_admins"]["class"] == "django.utils.log.AdminEmailHandler"
    assert on["handlers"]["mail_admins"]["filters"] == ["request_id", "require_debug_false"]
    assert on["handlers"]["mail_admins"]["level"] == "ERROR"
    # only the error-class loggers mail; access lines must not (the trailing
    # handler since 5.3 is the error capturer, so membership is the claim)
    assert "mail_admins" in on["loggers"]["django.request"]["handlers"]
    assert "mail_admins" in on["loggers"]["django.security"]["handlers"]
    assert "mail_admins" not in on["loggers"]["django.server"]["handlers"]

    off = live._build_logging("/tmp", "INFO", 1024, 1, mail_enabled=False)
    assert "mail_admins" not in off["handlers"]
    assert off["loggers"]["django.request"]["handlers"] == ["console", "error_report"]


def test_admins_mail_is_silent_when_django_admins_is_unset():
    # pytest-django forces DEBUG=False for the suite, so ADMINS is the gate under
    # test here: empty DJANGO_ADMINS must keep mail_admins out of the config.
    assert settings.ADMINS == []
    assert "mail_admins" not in settings.LOGGING["handlers"]
    assert live._LOG_MAIL is False


def test_django_wires_logging_through_the_safe_wrapper():
    assert settings.LOGGING_CONFIG == "config.settings._safe_logging_config"


def test_a_broken_logging_config_cannot_crash_startup(capsys):
    import logging

    root = logging.getLogger()
    saved_handlers, saved_level = list(root.handlers), root.level
    try:
        for broken in (
            {"version": 1, "formatters": {"json": {"()": "nope.NoSuchFormatter"}},
             "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "json"}},
             "root": {"handlers": ["console"]}},
            # The realistic one: a RotatingFileHandler on an unopenable path.
            {"version": 1,
             "handlers": {"file": {"class": "logging.handlers.RotatingFileHandler",
                                   "filename": "/dev/null/nope/app.log"}},
             "root": {"handlers": ["file"], "level": "INFO"}},
        ):
            live._safe_logging_config(broken)  # must not raise
            assert root.handlers, "the fallback still logs somewhere"
            root.warning("app survived a broken log config")
        assert "falling back to plain stderr logging" in capsys.readouterr().err
    finally:
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)

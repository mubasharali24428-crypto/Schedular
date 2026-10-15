"""generate_credential_key: prints a usable master key, never writes, --check reports status."""
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from scheduler import crypto

pytestmark = pytest.mark.skipif(crypto.backend_name() == "none", reason="no AEAD backend installed")


def _run(*args):
    out = StringIO()
    call_command("generate_credential_key", *args, stdout=out)
    return out.getvalue()


def _key_from(output: str) -> str:
    line = next(ln for ln in output.splitlines() if ln.startswith(f"{crypto.SETTING}="))
    return line.split("=", 1)[1]


@override_settings(**{crypto.SETTING: ""})
def test_prints_a_key_that_round_trips_through_crypto():
    key = _key_from(_run())
    assert len(key) >= crypto.MIN_KEY_BYTES
    assert crypto.decrypt(crypto.encrypt("secret", master=key), master=key) == "secret"


@override_settings(**{crypto.SETTING: ""})
def test_every_run_mints_a_different_key():
    assert _key_from(_run()) != _key_from(_run())


@override_settings(**{crypto.SETTING: ""})
def test_too_few_bytes_is_refused():
    with pytest.raises(CommandError, match="at least"):
        _run("--bytes", str(crypto.MIN_KEY_BYTES - 1))


@override_settings(**{crypto.SETTING: "x" * 40})
def test_warns_when_a_key_is_already_configured():
    assert "already configured" in _run()


@override_settings(**{crypto.SETTING: ""})
def test_check_fails_when_key_missing_and_prints_no_secret():
    out = StringIO()
    with pytest.raises(CommandError, match="not set"):
        call_command("generate_credential_key", "--check", stdout=out)
    assert "MISSING" in out.getvalue() and f"{crypto.SETTING}=" not in out.getvalue()


@override_settings(**{crypto.SETTING: "x" * 40})
def test_check_passes_when_configured():
    assert "credential store ready" in _run("--check")

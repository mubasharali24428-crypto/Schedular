"""R4.2 -- rotating the BYOK master key re-encrypts every stored credential."""
from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError

from scheduler import crypto
from scheduler.models_llm import LLMCredential

pytestmark = pytest.mark.django_db
OLD, NEW = "o" * 40, "n" * 40
KEYS = ["sk-alpha-1111", "sk-beta-2222", "sk-gamma-3333"]


def _run(*args):
    out = StringIO()
    call_command("rotate_credential_key", *args, stdout=out)
    return out.getvalue()


@pytest.fixture
def creds():
    user = get_user_model().objects.create_user("r42")
    rows = []
    for i, key in enumerate(KEYS):
        rows.append(LLMCredential.objects.create(
            user=user, label=f"k{i}", model="m", api_key=crypto.encrypt(key, master=OLD),
            key_fingerprint=crypto.fingerprint(key, master=OLD)))
    return rows


def test_rotates_all_rows_old_key_stops_working_new_key_reads(creds):
    assert _run("--old", OLD, "--new", NEW) == "rotated 3, already on new key 0\n"
    for row, key in zip(creds, KEYS):
        row.refresh_from_db()
        assert crypto.decrypt(row.api_key, master=NEW) == key
        assert row.key_fingerprint == crypto.fingerprint(key, master=NEW)
        with pytest.raises(crypto.AuthenticationFailed):
            crypto.decrypt(row.api_key, master=OLD)


def test_rerun_is_idempotent(creds):
    _run("--old", OLD, "--new", NEW)
    assert _run("--old", OLD, "--new", NEW) == "rotated 0, already on new key 3\n"


def test_a_row_neither_key_opens_aborts_and_changes_nothing(creds):
    LLMCredential.objects.filter(pk=creds[2].pk).update(api_key=crypto.encrypt("x", master="z" * 40))
    before = list(LLMCredential.objects.order_by("pk").values_list("api_key", flat=True))
    with pytest.raises(CommandError, match="neither key"):
        _run("--old", OLD, "--new", NEW)
    assert list(LLMCredential.objects.order_by("pk").values_list("api_key", flat=True)) == before


def test_env_keys_and_bad_input(creds, monkeypatch):
    monkeypatch.setenv("K_OLD", OLD)
    monkeypatch.setenv("K_NEW", NEW)
    assert "rotated 3" in _run("--old-env", "K_OLD", "--new-env", "K_NEW")
    with pytest.raises(CommandError):
        _run("--old", OLD)
    with pytest.raises(CommandError):
        _run("--old", OLD, "--new", OLD)
    with pytest.raises(CommandError):
        _run("--old", "short", "--new", NEW)

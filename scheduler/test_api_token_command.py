"""R1.4 -- operators can issue / list / revoke API tokens without a Django shell."""
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from scheduler.api import ApiTokenAuth
from scheduler.models_token import ApiToken, hash_token

pytestmark = pytest.mark.django_db


def _run(*args):
    out = StringIO()
    call_command("api_token", *args, stdout=out)
    return out.getvalue()


def test_issue_prints_plaintext_once_and_stores_only_the_hash():
    out = _run("issue", "--label", "erp-sync")
    plaintext = out.split("token (shown once): ")[1].strip()
    row = ApiToken.objects.get(label="erp-sync")
    assert row.token_hash == hash_token(plaintext) and plaintext not in row.token_hash
    assert plaintext not in _run("list")
    assert ApiTokenAuth._db_principal(plaintext) is not None


def test_revoked_token_stops_authenticating():
    out = _run("issue", "--label", "x")
    plaintext = out.split("token (shown once): ")[1].strip()
    _run("revoke", str(ApiToken.objects.get(label="x").id))
    assert ApiTokenAuth._db_principal(plaintext) is None
    assert "revoked" in _run("list")


def test_bad_input_is_an_error():
    with pytest.raises(CommandError):
        _run("issue", "--label", "x", "--scopes", "root")
    with pytest.raises(CommandError):
        _run("issue", "--label", "x", "--user", "nobody")
    with pytest.raises(CommandError):
        _run("revoke", "999")

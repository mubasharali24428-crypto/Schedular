"""fix #43 - BYOK provider credentials are encrypted at rest.

The property this file exists to protect is not "the value is scrambled"; it is
**"a tampered or wrongly-keyed row raises, and never returns something that
looks like a key."** An AEAD that silently yields garbage turns a database edit
into an outbound request with a bogus bearer token, which is harder to notice
than plaintext and no safer. So the tamper tests below are the load-bearing
ones, and the round-trip test is the one that would be easiest to fake.

Also pinned here: the fail-closed boundary (no `SCHED_CREDENTIAL_KEY` means
`migrate`, `check` and the whole suite still run, and only credential access
raises); the legacy-row strategy chosen in migration 0016 - a pre-0016
plaintext row is detected, read, and re-keyed in place on first use; and the
migration's own guarantee that running it with no key configured is a *warning*
and a no-op, never a failed migration and never a destroyed credential.

The two halves:

* `scheduler/crypto.py` is pure, so most of this file needs no database and
  passes the master key explicitly (`master=...`) rather than through settings.
  The tests that DO care about the settings lookup use `KEYED`/`UNKEYED`.
* `scheduler/models_llm.py` is where the column meets the API, so the write
  guard, the legacy path and `masked_key()` are tested through the real model.
"""
from __future__ import annotations

import hashlib
import importlib
import secrets

import pytest

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.migrations.loader import MigrationLoader
from django.test import override_settings

from scheduler import crypto
from scheduler.models_llm import API_KEY_MAX_LENGTH, LLMCredential

#: `0016_encrypt_llm_apikey` starts with a digit, so no `import` statement can
#: name it. importlib has no such restriction - which is how Django's own loader
#: reaches it, so this is the same object `migrate` runs.
migration_0016 = importlib.import_module("scheduler.migrations.0016_encrypt_llm_apikey")

#: Any value of >= 32 bytes. The real one is minted by `manage.py
#: generate_credential_key` and lives in the environment; these are test values,
#: and `OTHER_KEY` is the "wrong host / key was rotated" case.
MASTER_KEY = "test-master-key-" + "x" * 40
OTHER_KEY = "other-master-key-" + "y" * 40

#: Ends in four distinctive characters so the stored hint is checkable.
PLAIN = "sk-live-0123456789abcdefghij-WXYZ"
HINT = "WXYZ"
#: Too short to hint at: 4 characters of a 4-character key would BE the key.
SHORT = "abc"

#: A configured key / no configured key, as decorators. Both are ordinary
#: `override_settings` instances, so `crypto`'s `getattr(settings, ...)` lookup is
#: exercised the way production reads it - not bypassed with `master=`. Neither is
#: ever nested inside itself (Django refuses to enable an override twice).
KEYED = override_settings(SCHED_CREDENTIAL_KEY=MASTER_KEY)
UNKEYED = override_settings(SCHED_CREDENTIAL_KEY="")

pytestmark = pytest.mark.django_db


# --- helpers ------------------------------------------------------------------


def _rebuild(envelope: str, **overrides) -> str:
    """The same envelope with named fields swapped, still exactly five fields.

    Everything below mutates a REAL envelope rather than hand-typing hex, so a
    rejection can only be about the one thing under test - not about a typo.
    """
    version, suite, salt, nonce, ct = envelope.split(":")
    parts = {"version": version, "suite": suite, "salt": salt, "nonce": nonce, "ct": ct}
    parts.update(overrides)
    return ":".join(parts[name] for name in ("version", "suite", "salt", "nonce", "ct"))


def _flip(text: str, index: int = -1) -> str:
    """Replace one hex digit in place, leaving every length untouched.

    That matters: a length change would be caught by `_split()` and the test would
    pass for the wrong reason. The only thing left to object is the AEAD tag.
    """
    at = index if index >= 0 else len(text) + index
    return text[:at] + ("0" if text[at] != "0" else "1") + text[at + 1:]


def _migration_apps():
    """The `apps` handle a migration is handed, for the state after 0016.

    Not a stub: this is the historical `LLMCredential` as Django reconstructed it
    from the migration files, so it writes `api_key` with no `save()` guard and
    no `set_api_key()` - the only way to reproduce a row that predates fix #43.
    """
    state = MigrationExecutor(connection).loader.project_state(
        ("scheduler", "0015_apitoken")
    )
    return state.apps


def _historical_row(**fields):
    return _migration_apps().get_model("scheduler", "LLMCredential").objects.create(**fields)


def _historical_get(pk):
    return _migration_apps().get_model("scheduler", "LLMCredential").objects.get(pk=pk)


def _owner():
    """A throwaway user. The password is irrelevant: nothing here logs in."""
    return User.objects.create_user(f"LC-{secrets.token_hex(6)}")


def _stored(user, key: str = PLAIN, label: str = "LC-1", **extra) -> LLMCredential:
    """A row on the real encrypted path."""
    credential = LLMCredential(user=user, label=label, model="gpt-4o-mini", **extra)
    credential.set_api_key(key)
    credential.save()
    return credential


def _as_legacy(credential: LLMCredential, plaintext: str = PLAIN) -> LLMCredential:
    """Put a row back into its pre-0016 shape: a bare key, no hint, no fingerprint.

    `update()` rather than `save()` - `save()` is the guard under test here, and
    it would refuse exactly what this helper exists to create.
    """
    LLMCredential.objects.filter(pk=credential.pk).update(
        api_key=plaintext, key_hint="", key_fingerprint=""
    )
    credential.refresh_from_db()
    return credential


# --- the master key -----------------------------------------------------------


def test_an_unset_or_short_master_key_is_refused_not_stretched():
    """The input is a machine-generated 32-byte secret, so a short one means a
    misconfigured deployment, not a weak password to be stretched."""
    with UNKEYED:
        assert crypto.has_master_key() is False
        with pytest.raises(crypto.MasterKeyMissing) as caught:
            crypto.master_key()
    assert "generate_credential_key" in str(caught.value), "the error must name the fix"

    with override_settings(SCHED_CREDENTIAL_KEY="x" * (crypto.MIN_KEY_BYTES - 1)):
        with pytest.raises(crypto.MasterKeyMissing) as caught:
            crypto.master_key()
    assert f"{crypto.MIN_KEY_BYTES - 1} bytes" in str(caught.value)
    assert crypto.MIN_KEY_BYTES == 32, "the documented minimum"


def test_has_master_key_never_raises():
    """The probe exists so callers can branch without a try/except."""
    assert crypto.has_master_key(MASTER_KEY) is True
    assert crypto.has_master_key(OTHER_KEY) is True
    for unusable in ("", b"", "short", "x" * 31):
        assert crypto.has_master_key(unusable) is False


def test_the_explicit_key_short_circuits_the_settings_lookup():
    """`explicit` is the test/rotation affordance; bytes are accepted too, so a
    key read out of a file never has to be round-tripped through str."""
    assert crypto.master_key(MASTER_KEY) == MASTER_KEY.encode("utf-8")
    assert crypto.master_key(MASTER_KEY.encode("utf-8")) == MASTER_KEY.encode("utf-8")
    assert crypto.master_key(OTHER_KEY) != crypto.master_key(MASTER_KEY)


@KEYED
def test_the_key_is_read_from_settings_when_none_is_passed():
    assert crypto.master_key() == MASTER_KEY.encode("utf-8")


@UNKEYED
def test_and_a_missing_setting_is_refused_through_the_same_path():
    with pytest.raises(crypto.MasterKeyMissing):
        crypto.master_key()


# --- the envelope -------------------------------------------------------------


def test_encrypt_produces_a_self_describing_v1_envelope():
    envelope = crypto.encrypt(PLAIN, master=MASTER_KEY)
    version, suite, salt, nonce, ct = envelope.split(":")
    assert len(envelope.split(":")) == crypto._FIELDS
    assert version == "v1"
    kdf, _, aead = suite.partition("-")
    assert kdf in (crypto.KDF_SCRYPT, crypto.KDF_PBKDF2)
    assert aead == crypto.backend_name(), "the tag must name the AEAD that wrote the row"
    assert len(bytes.fromhex(salt)) == crypto.SALT_BYTES
    assert len(bytes.fromhex(nonce)) == crypto.nonce_bytes(aead)
    assert len(bytes.fromhex(ct)) >= crypto.TAG_BYTES, "the tag travels with the ciphertext"
    assert PLAIN not in envelope, "no plaintext in the stored row"


def test_decrypt_inverts_encrypt():
    envelope = crypto.encrypt(PLAIN, master=MASTER_KEY)
    assert crypto.decrypt(envelope, master=MASTER_KEY) == PLAIN


def test_a_v1_envelope_fits_the_model_column():
    """The column is the limit, so the length arithmetic is pinned here rather than
    only in prose: an envelope is a fixed prefix (version, kdf, aead, salt, nonce
    and the AEAD tag) plus 2 hex bytes per plaintext byte. Measured rather than
    assumed, so a change to the KDF or the AEAD cannot quietly eat the headroom."""
    overhead = len(crypto.encrypt("", master=MASTER_KEY))
    longest = (API_KEY_MAX_LENGTH - overhead) // 2
    assert 400 < longest < 500, f"the bound moved: a {longest}-byte key now fits"

    key = "x" * longest
    envelope = crypto.encrypt(key, master=MASTER_KEY)
    assert len(envelope) <= API_KEY_MAX_LENGTH
    assert crypto.decrypt(envelope, master=MASTER_KEY) == key
    assert len(crypto.encrypt("x" * (longest + 1), master=MASTER_KEY)) > API_KEY_MAX_LENGTH


def test_salt_and_nonce_are_fresh_per_record():
    """Two encryptions of the same key must not share a nonce. The KDF output is
    the encryption key, so a repeat under it is catastrophic reuse."""
    first = crypto.encrypt(PLAIN, master=MASTER_KEY)
    second = crypto.encrypt(PLAIN, master=MASTER_KEY)
    assert first != second, "a fresh salt and nonce per record"
    assert first.split(":")[2] != second.split(":")[2], "fresh salt"
    assert first.split(":")[3] != second.split(":")[3], "fresh nonce"
    # ...and both still read back, which is the only proof no reuse happened.
    assert crypto.decrypt(first, master=MASTER_KEY) == PLAIN
    assert crypto.decrypt(second, master=MASTER_KEY) == PLAIN


def test_encrypt_refuses_a_non_string():
    for bad in (b"sk-bytes", 42, None, ["sk"]):
        with pytest.raises(crypto.CredentialCryptoError):
            crypto.encrypt(bad, master=MASTER_KEY)


@UNKEYED
def test_encrypt_needs_a_key():
    with pytest.raises(crypto.MasterKeyMissing):
        crypto.encrypt(PLAIN)


# --- the load-bearing tests: tampering raises --------------------------------


def test_a_wrong_master_key_raises_rather_than_returning_garbage():
    envelope = crypto.encrypt(PLAIN, master=MASTER_KEY)
    with pytest.raises(crypto.AuthenticationFailed):
        crypto.decrypt(envelope, master=OTHER_KEY)


@pytest.mark.parametrize("field", ("salt", "nonce", "ct"))
def test_a_tampered_field_fails_the_tag_check(field):
    """Each of the three fields is load-bearing. A modified salt derives the wrong
    key; a modified nonce or ciphertext body fails authentication. All three must
    RAISE - a reader that returned anything here would be the bug this file exists
    to prevent."""
    envelope = crypto.encrypt(PLAIN, master=MASTER_KEY)
    at = {"salt": 2, "nonce": 3, "ct": 4}[field]
    tampered = _rebuild(envelope, **{field: _flip(envelope.split(":")[at])})
    with pytest.raises(crypto.AuthenticationFailed):
        crypto.decrypt(tampered, master=MASTER_KEY)


def test_a_bit_flipped_anywhere_in_the_ciphertext_is_caught():
    envelope = crypto.encrypt(PLAIN, master=MASTER_KEY)
    body = envelope.split(":")[4]
    for index in (0, len(body) // 2, len(body) - 1):
        with pytest.raises(crypto.AuthenticationFailed):
            crypto.decrypt(_rebuild(envelope, ct=_flip(body, index)), master=MASTER_KEY)


def test_a_truncated_ciphertext_is_caught():
    envelope = crypto.encrypt(PLAIN, master=MASTER_KEY)
    body = envelope.split(":")[4]
    with pytest.raises(crypto.AuthenticationFailed):
        crypto.decrypt(_rebuild(envelope, ct=body[:-2]), master=MASTER_KEY)


# --- the reader refuses what it cannot understand ----------------------------


@pytest.mark.parametrize(
    "envelope, why",
    (
        ("", "empty"),
        ("sk-live-abc", "plaintext"),
        ("v1:scrypt-aesgcm:salt:nonce", "too few fields"),
        ("v1:scrypt-aesgcm:salt:nonce:ct:extra:more", "too many fields"),
        ("v2:scrypt-aesgcm:s:s", "unknown version"),
        ("v1x:scrypt-aesgcm:s:s", "version is not a number"),
        ("av1:scrypt-aesgcm:s:s", "not anchored at the start"),
        (" v1:scrypt-aesgcm:s:s", "leading whitespace is not a version"),
        ("v1:magic-aesgcm:s:s", "unknown KDF"),
        ("v1:scrypt-rot13:s:s", "unknown AEAD"),
        ("v1:-aesgcm:s:s", "no KDF"),
        ("v1:aesgcm:s:s", "no KDF separator"),
        ("v1:scrypt-aesgcm:zzzz:00:00", "salt is not hex"),
        ("v1:scrypt-aesgcm:0011:zz:00", "nonce is not hex"),
        ("v1:scrypt-aesgcm:0011:00:zz", "ciphertext is not hex"),
        ("v1:scrypt-aesgcm:0011:00:", "empty ciphertext field"),
    ),
)
def test_anything_this_build_cannot_read_is_refused(envelope, why):
    """Never best-effort parsed. A `v2` written by a future release must not be
    misread by this reader, and a malformed row must not be handed back as a key."""
    with pytest.raises(crypto.UnsupportedFormat):
        crypto.decrypt(envelope, master=MASTER_KEY)


def test_structural_lengths_are_enforced():
    """Hex that decodes is not automatically the right SHAPE - a 15-byte salt or a
    15-byte ciphertext is a broken row, not a weak key."""
    envelope = crypto.encrypt(PLAIN, master=MASTER_KEY)
    _v, _suite, salt, nonce, ct = envelope.split(":")

    with pytest.raises(crypto.UnsupportedFormat, match="salt is 15 bytes"):
        crypto.decrypt(_rebuild(envelope, salt=salt[:-2]), master=MASTER_KEY)
    with pytest.raises(crypto.UnsupportedFormat, match="salt is 17 bytes"):
        crypto.decrypt(_rebuild(envelope, salt=salt + "00"), master=MASTER_KEY)
    with pytest.raises(crypto.UnsupportedFormat, match="nonce"):
        crypto.decrypt(_rebuild(envelope, nonce=nonce[:-2]), master=MASTER_KEY)
    with pytest.raises(crypto.UnsupportedFormat, match="nonce"):
        crypto.decrypt(_rebuild(envelope, nonce=nonce + "00"), master=MASTER_KEY)
    with pytest.raises(crypto.UnsupportedFormat, match="shorter than"):
        crypto.decrypt(_rebuild(envelope, ct="00" * (crypto.TAG_BYTES - 1)), master=MASTER_KEY)
    with pytest.raises(crypto.UnsupportedFormat, match="shorter than"):
        crypto.decrypt(_rebuild(envelope, ct=""), master=MASTER_KEY)
    assert len(bytes.fromhex(ct)) >= crypto.TAG_BYTES


def test_a_row_written_by_the_other_aead_is_refused_not_decrypted():
    """Both suites are valid `v1` rows. A host with only one library installed must
    say so rather than hand back bytes derived from the wrong primitive - which
    is why the suite name travels in the row."""
    parts = crypto.encrypt(PLAIN, master=MASTER_KEY).split(":")
    other = "xchacha20poly1305" if parts[1].endswith("aesgcm") else "aesgcm"
    foreign = _rebuild(
        ":".join(parts),
        suite=f"scrypt-{other}",
        nonce="00" * crypto.nonce_bytes(other),
        ct="00" * len(bytes.fromhex(parts[4])),
    )
    with pytest.raises(crypto.AEADUnavailable) as caught:
        crypto.decrypt(foreign, master=MASTER_KEY)
    assert other in str(caught.value), "the error names the library to install"


def test_a_kdf_tag_this_host_does_not_derive_with_is_refused():
    """The KDF travels in the row because the two derive different keys from the
    same secret. A mismatch means the OpenSSL build changed under the data - the
    row is unreadable, not tampered, and must not surface as an auth failure."""
    envelope = crypto.encrypt(PLAIN, master=MASTER_KEY)
    _v, suite, salt, nonce, ct = envelope.split(":")
    kdf, _, aead = suite.partition("-")
    if kdf == crypto.KDF_PBKDF2:
        pytest.skip("this host derives with pbkdf2, so there is no mismatch to construct")
    mislabelled = _rebuild(envelope, suite=f"{crypto.KDF_PBKDF2}-{aead}")
    with pytest.raises(crypto.UnsupportedFormat, match="OpenSSL"):
        crypto.decrypt(mislabelled, master=MASTER_KEY)


@UNKEYED
def test_decrypt_needs_a_key_before_it_touches_the_stored_value():
    with pytest.raises(crypto.MasterKeyMissing):
        crypto.decrypt(crypto.encrypt(PLAIN, master=MASTER_KEY))


# --- the backend registry -----------------------------------------------------


def test_the_backend_registry_reports_the_aead_in_use():
    name = crypto.backend_name()
    assert name in crypto.CIPHER_SUITES
    assert crypto.backend().name == name
    assert crypto.nonce_bytes(name) == crypto.NONCE_BYTES[name]


def test_nonce_bytes_refuses_a_suite_it_does_not_know():
    with pytest.raises(crypto.UnsupportedFormat):
        crypto.nonce_bytes("rot13")


def test_no_importable_aead_is_an_error_naming_the_fix_not_a_fallback(monkeypatch):
    """There is no hand-rolled cipher on the bottom of this stack, and that is the
    property. If neither AEAD library is importable, credentials fail loudly
    instead of degrading to something that merely looks like encryption."""

    def unavailable():
        raise ImportError("No module named 'nothing'")

    monkeypatch.setattr(
        crypto, "_BACKEND_LOADERS", (("aesgcm", unavailable), ("xchacha20poly1305", unavailable))
    )
    monkeypatch.setattr(crypto, "_backend_cache", None)

    with pytest.raises(crypto.AEADUnavailable) as caught:
        crypto.backend(refresh=True)
    message = str(caught.value)
    assert "aesgcm" in message and "xchacha20poly1305" in message, "both attempts named"
    assert "requirements.txt" in message, "the error must name the fix"
    assert crypto.backend_name() == "none"


def test_derive_key_is_deterministic_and_names_the_kdf_it_used():
    salt = b"0123456789abcdef"
    first, kdf = crypto.derive_key(b"secret", salt)
    second, again = crypto.derive_key(b"secret", salt)
    assert first == second and kdf == again
    assert len(first) == crypto.DKLEN
    assert crypto.derive_key(b"secret", b"fedcba9876543210")[0] != first, "the salt is an input"
    assert kdf in (crypto.KDF_SCRYPT, crypto.KDF_PBKDF2)
    assert crypto._scrypt_available() is (kdf == crypto.KDF_SCRYPT), (
        "the availability probe must agree with what derive_key actually used"
    )


# --- looks_like_envelope ------------------------------------------------------


def test_looks_like_envelope_gates_the_ciphertext_column():
    assert crypto.looks_like_envelope(crypto.encrypt(PLAIN, master=MASTER_KEY))
    assert crypto.looks_like_envelope("v9:whatever:a:b:c:d:e"), "version-agnostic on purpose"


@pytest.mark.parametrize(
    "value",
    (None, "", 0, 42, b"v1:a:b:c:d", [], {}, "sk-live-abc", "v1:only:three:fields",
     "av1:a:b:c:d", " v1:a:b:c:d", "xv1:a:b:c:d", "prefix v1:a:b:c:d"),
)
def test_anything_that_is_not_an_envelope_is_not_an_envelope(value):
    assert crypto.looks_like_envelope(value) is False


# --- the fingerprint ----------------------------------------------------------


def test_the_fingerprint_is_a_keyed_32_hex_digest():
    fingerprint = crypto.fingerprint(PLAIN, master=MASTER_KEY)
    assert len(fingerprint) == 32
    int(fingerprint, 16)  # pure hex
    assert fingerprint == crypto.fingerprint(PLAIN, master=MASTER_KEY), "deterministic"
    assert fingerprint != crypto.fingerprint(PLAIN + "x", master=MASTER_KEY)
    assert fingerprint != crypto.fingerprint(PLAIN, master=OTHER_KEY), "keyed, so not portable"
    # Keyed means HMAC under the master key, NOT a bare hash of the secret: a
    # stolen DB must not let anyone confirm a guessed key offline.
    assert fingerprint != hashlib.sha256(PLAIN.encode()).hexdigest()[:32]
    unkeyed = hashlib.sha256(b"momentum.llm-credential.fingerprint\x00" + PLAIN.encode())
    assert fingerprint != unkeyed.hexdigest()[:32]
    assert HINT not in fingerprint, "no plaintext fragment in the stored tag"


@UNKEYED
def test_the_fingerprint_needs_the_key():
    with pytest.raises(crypto.MasterKeyMissing):
        crypto.fingerprint(PLAIN)


# --- the model: the write guard -----------------------------------------------


@KEYED
def test_a_key_written_through_the_api_is_stored_as_an_envelope():
    credential = _stored(_owner())
    credential.refresh_from_db()
    assert crypto.looks_like_envelope(credential.api_key)
    assert PLAIN not in credential.api_key
    assert credential.key_hint == HINT
    assert credential.key_fingerprint == crypto.fingerprint(PLAIN)
    assert credential.get_api_key() == PLAIN, "the round trip is the easy one; it must still work"


@KEYED
def test_the_saved_column_never_holds_the_plaintext():
    credential = _stored(_owner())
    stored = LLMCredential.objects.values_list("api_key", flat=True).get(pk=credential.pk)
    assert stored == credential.api_key
    assert PLAIN not in stored


@KEYED
def test_assigning_the_column_directly_is_refused_at_save_time():
    """The exact mistake the guard exists for: `api_key=` still reads like the
    obvious way to store a key, and it would put cleartext into every nightly
    backup. It must raise, and it must raise BEFORE the row is written."""
    credential = LLMCredential(user=_owner(), label="LC-direct", model="m", api_key="sk-plaintext")
    with pytest.raises(crypto.PlaintextRejected) as caught:
        credential.save()
    assert "set_api_key" in str(caught.value), "the error must say what to do instead"
    assert not LLMCredential.objects.filter(label="LC-direct").exists()


@KEYED
def test_objects_create_with_a_plaintext_key_is_refused_too():
    with pytest.raises(crypto.PlaintextRejected):
        LLMCredential.objects.create(user=_owner(), label="LC-create", model="m", api_key="sk-plaintext")
    assert not LLMCredential.objects.filter(label="LC-create").exists()


@KEYED
def test_an_empty_column_is_storable_because_it_holds_no_secret():
    """`api_key` is NOT NULL but there is nothing to protect in an empty string,
    and the service layer constructs rows that way before `set_api_key()`."""
    credential = LLMCredential.objects.create(user=_owner(), label="LC-empty", model="m", api_key="")
    assert credential.pk is not None
    assert credential.get_api_key() == ""


@KEYED
def test_a_future_format_is_not_mistaken_for_plaintext_and_overwritten():
    """`looks_like_envelope` is version-agnostic precisely so a row written by a
    NEWER build is never "migrated over the top of itself". The save guard uses
    the same predicate, so an unknown `v9:` row is left alone, not refused."""
    future = "v9:hypothetical:0011:00:deadbeef"
    credential = LLMCredential.objects.create(user=_owner(), label="LC-future", model="m", api_key=future)
    credential.refresh_from_db()
    assert credential.api_key == future, "stored verbatim, not rewritten"
    assert credential.is_legacy_plaintext is False, "and not legacy either"


@KEYED
def test_set_api_key_refuses_to_store_a_secret_it_cannot_protect():
    """No key configured means the secret is not storable. The write fails rather
    than silently degrading to the cleartext column this change exists to remove."""
    with UNKEYED:
        credential = LLMCredential(user=_owner(), label="LC-nokey", model="m", api_key="")
        with pytest.raises(crypto.MasterKeyMissing):
            credential.set_api_key(PLAIN)
        assert not credential.api_key, "nothing half-written"
        # The guard is `if self.api_key and ...`, so the row it leaves behind is
        # storable and stores NOTHING. That is the safe outcome: the refused write
        # leaves an empty column rather than the cleartext it refused to protect.
        credential.save()
    assert credential.pk is not None
    assert LLMCredential.objects.get(pk=credential.pk).api_key == "", "no cleartext column"


# --- the model: reading it back -----------------------------------------------


@KEYED
def test_get_api_key_fails_closed_with_no_master_key_on_both_row_shapes():
    """The fail-closed boundary. Handing back the cleartext of a legacy row
    because the operator has not configured a key yet would be exactly the
    behaviour #43 removed."""
    encrypted = _stored(_owner())
    legacy = _as_legacy(_stored(_owner(), label="LC-legacy-unkeyed"))

    with UNKEYED:
        assert crypto.has_master_key() is False
        with pytest.raises(crypto.MasterKeyMissing):
            encrypted.get_api_key()
        with pytest.raises(crypto.MasterKeyMissing):
            legacy.get_api_key()

    legacy.refresh_from_db()
    assert legacy.api_key == PLAIN, "not returned, and not destroyed either"


@KEYED
def test_a_tampered_row_raises_through_the_model_too():
    credential = _stored(_owner())
    body = credential.api_key.split(":")[4]
    LLMCredential.objects.filter(pk=credential.pk).update(
        api_key=_rebuild(credential.api_key, ct=_flip(body))
    )
    credential.refresh_from_db()
    with pytest.raises(crypto.AuthenticationFailed):
        credential.get_api_key()


@KEYED
def test_verify_api_key_answers_without_decrypting():
    credential = _stored(_owner())
    assert credential.verify_api_key(PLAIN) is True
    assert credential.verify_api_key(PLAIN + "x") is False
    assert credential.verify_api_key("") is False
    assert credential.key_fingerprint != ""
    # Wrong master key -> False here, rather than a confusing auth failure later.
    with override_settings(SCHED_CREDENTIAL_KEY=OTHER_KEY):
        assert credential.verify_api_key(PLAIN) is False
    with UNKEYED:
        assert credential.verify_api_key(PLAIN) is False, "never raises"


@KEYED
def test_verify_api_key_is_false_without_a_stored_fingerprint():
    credential = _as_legacy(_stored(_owner()))
    assert credential.key_fingerprint == ""
    assert credential.verify_api_key(PLAIN) is False, "nothing to compare against"


@KEYED
def test_rewriting_the_key_invalidates_the_old_fingerprint():
    credential = _stored(_owner())
    assert credential.verify_api_key(PLAIN)
    credential.set_api_key("sk-replaced-9999")
    credential.save()
    assert credential.verify_api_key(PLAIN) is False
    assert credential.verify_api_key("sk-replaced-9999") is True
    assert credential.key_hint == "9999"


# --- masked_key ---------------------------------------------------------------


@KEYED
def test_the_mask_renders_the_stored_hint_and_needs_no_master_key():
    """The list view must render with NO credential key configured - that is the
    whole reason `key_hint` exists. It reads only stored, non-reversible material,
    so it can neither require the key nor use it."""
    credential = _stored(_owner())
    with UNKEYED:
        assert crypto.has_master_key() is False
        assert credential.masked_key() == f"...{HINT}"
    assert credential.masked_key() == f"...{HINT}"
    assert PLAIN not in credential.masked_key()


@KEYED
def test_the_mask_shows_the_four_characters_the_ui_has_always_shown():
    """Regression guard for the dead branch this file's P1 fixed: the mask tested
    `len(hint) > 4` while `set_api_key` stores at most 4, so `...1234` was
    unreachable and /llm-keys/ rendered "****" for every key that had one."""
    user = _owner()
    for n, (key, expected) in enumerate(
        (("sk-live-1234", "...1234"), ("abcd1234WXYZ", "...WXYZ"), ("x" * 40, "...xxxx"))
    ):
        credential = _stored(user, key=key, label=f"LC-mask-{n}")
        assert credential.key_hint == key[-4:], "at most the last four characters"
        assert credential.masked_key() == expected, key


@KEYED
def test_the_mask_discloses_at_most_four_characters_even_from_an_oversized_hint():
    """`key_hint` is an 8-character column, so the four-character disclosure
    contract is enforced at the display boundary, not only at the writer."""
    credential = _stored(_owner())
    # 8 characters is the most the column holds (Postgres enforces the length; SQLite does not)
    LLMCredential.objects.filter(pk=credential.pk).update(key_hint="SECRETVL")
    credential.refresh_from_db()
    assert credential.masked_key() == "...ETVL"


@KEYED
def test_the_mask_shows_nothing_when_there_is_nothing_safe_to_show():
    """A key of four characters or fewer has no tail to reveal - the hint would BE
    the key - so the column stays empty and the mask degrades to a fixed blob."""
    credential = _stored(_owner(), key=SHORT, label="LC-short")
    assert credential.key_hint == ""
    assert credential.masked_key() == "****"
    assert credential.get_api_key() == SHORT, "it still round-trips; it is just not displayed"


@KEYED
def test_the_mask_falls_back_to_a_legacy_rows_plaintext_tail():
    """A pre-0016 row has no hint. The settings page must keep rendering for rows
    that have not been re-keyed yet, so the tail of the cleartext stands in."""
    credential = _as_legacy(_stored(_owner()))
    assert credential.is_legacy_plaintext is True
    with UNKEYED:
        assert credential.masked_key() == f"...{HINT}", "no master key needed to display it"


@KEYED
def test_a_legacy_row_too_short_to_hint_masks_entirely():
    assert _as_legacy(_stored(_owner()), plaintext=SHORT).masked_key() == "****"


def test_an_empty_row_masks_entirely():
    credential = LLMCredential(user=_owner(), label="LC-blank", model="m", api_key="")
    assert credential.is_legacy_plaintext is False
    assert credential.masked_key() == "****"


# --- legacy rows: re-keyed on first read --------------------------------------


@KEYED
def test_a_legacy_plaintext_row_is_detected_by_the_absence_of_an_envelope():
    assert _stored(_owner()).is_legacy_plaintext is False
    assert _as_legacy(_stored(_owner())).is_legacy_plaintext is True
    empty = LLMCredential(user=_owner(), label="LC-empty-legacy", model="m", api_key="")
    assert empty.is_legacy_plaintext is False


@KEYED
def test_reading_a_legacy_row_returns_the_key_and_re_keys_it_in_place():
    """Strategy (b) from migration 0016: the migration encrypts what it can and
    anything left over is converted on first use. So the user never re-enters a
    key because we changed a column, and no permanent plaintext tail survives."""
    credential = _as_legacy(_stored(_owner()))
    assert credential.get_api_key() == PLAIN

    credential.refresh_from_db()
    assert crypto.looks_like_envelope(credential.api_key), "the read converted the row"
    assert PLAIN not in credential.api_key
    assert credential.key_hint == HINT
    assert credential.key_fingerprint == crypto.fingerprint(PLAIN)
    assert credential.is_legacy_plaintext is False
    assert credential.get_api_key() == PLAIN, "and it reads back from the envelope too"


@KEYED
def test_rekey_is_a_no_op_for_a_row_that_is_already_encrypted_or_unsaved():
    assert _stored(_owner()).rekey() is False
    unsaved = LLMCredential(user=_owner(), label="LC-unsaved", model="m", api_key=PLAIN)
    assert unsaved.rekey() is False, "no pk, nothing to re-key"
    assert unsaved.api_key == PLAIN


@KEYED
def test_a_read_survives_a_re_key_that_cannot_be_persisted(monkeypatch):
    """`rekey()` swallows a failed write on purpose: the caller already holds the
    plaintext, and turning a read into a 500 over an un-persistable upgrade would
    be worse than leaving one row to be converted on its next read. Django's own
    `check_password` upgrade sets this precedent."""
    credential = _as_legacy(_stored(_owner()))
    real_encrypt = crypto.encrypt
    failing = {"now": True}

    def flaky(plaintext, **kwargs):
        if failing["now"]:
            raise crypto.MasterKeyMissing("simulated: this write side cannot encrypt")
        return real_encrypt(plaintext, **kwargs)

    monkeypatch.setattr(crypto, "encrypt", flaky)
    assert credential.get_api_key() == PLAIN, "the read still returns the key"
    assert credential.rekey() is False, "the failed upgrade is reported, not raised"
    credential.refresh_from_db()
    assert credential.api_key == PLAIN, "and it did not destroy the key"

    failing["now"] = False
    assert credential.rekey() is True, "the next attempt converts it"
    credential.refresh_from_db()
    assert crypto.looks_like_envelope(credential.api_key)
    assert credential.get_api_key() == PLAIN


# --- the fail-closed boundary and the migration graph -------------------------


@UNKEYED
def test_the_app_still_checks_with_no_credential_key_configured():
    """The boundary the whole design rests on: a missing key breaks exactly one
    thing - reading or writing a provider credential - and nothing else. If this
    raised, CI, the Docker build stage and every operator who has not set up BYOK
    would be broken by a feature they do not use."""
    assert crypto.has_master_key() is False
    call_command("check", verbosity=0)


def test_the_migration_graph_is_a_chain_and_django_sees_no_conflict():
    """0016 landed before 0015, so the FILENAMES read 0014 -> 0015 -> 0016 while
    the graph reads 0014 -> 0016 -> 0015. Django orders on the graph, not the name.
    Re-pointing 0016 at 0015 to tidy the numbering would be a cycle, which is why
    it is left alone; what must hold is that the graph is consistent and
    conflict-free, because `migrate` refuses outright otherwise."""
    assert migration_0016.Migration.dependencies == [("scheduler", "0014_session_dept")]
    migration_0015 = importlib.import_module("scheduler.migrations.0015_apitoken")
    assert ("scheduler", "0016_encrypt_llm_apikey") in migration_0015.Migration.dependencies

    loader = MigrationLoader(connection)
    assert loader.detect_conflicts() == {}, "migrate refuses to run on a conflicting graph"

    plan = loader.graph.forwards_plan(("scheduler", "0015_apitoken"))
    names = [name for app, name in plan if app == "scheduler"]
    assert names.index("0016_encrypt_llm_apikey") < names.index("0015_apitoken"), (
        f"the plan must apply 0016 before 0015 even though the filenames sort the "
        f"other way; got {names}"
    )


def test_the_migration_width_matches_the_model_it_narrows():
    """`api_key` is widened by the migration and bounded by the model. If the two
    drift, `makemigrations --check` fails the CI gate, so pin the pairing here
    with the reason attached."""
    assert migration_0016.WIDTH == API_KEY_MAX_LENGTH
    assert LLMCredential._meta.get_field("api_key").max_length == API_KEY_MAX_LENGTH


# --- migration 0016: the conversion --------------------------------------------


@KEYED
def test_the_migration_encrypts_the_rows_that_already_existed(capsys):
    legacy = _historical_row(user_id=_owner().pk, label="LC-hist", model="gpt-4o-mini",
                             api_key=PLAIN)
    assert not crypto.looks_like_envelope(legacy.api_key), "written as a pre-0016 row"

    migration_0016.encrypt_existing(_migration_apps(), None)

    stored = _historical_get(pk=legacy.pk)
    assert crypto.looks_like_envelope(stored.api_key)
    assert PLAIN not in stored.api_key
    assert stored.key_hint == HINT
    assert stored.key_fingerprint == crypto.fingerprint(PLAIN)
    assert crypto.decrypt(stored.api_key) == PLAIN, "the user's key survived the upgrade"
    assert "encrypted 1" in capsys.readouterr().err


@KEYED
def test_the_migration_is_idempotent_and_never_re_encrypts_an_envelope(capsys):
    """Re-running `migrate` must be a no-op. This is why `looks_like_envelope` is
    version-agnostic: a row that already looks like a ciphertext is skipped, so a
    retry can never "migrate a ciphertext over itself"."""
    credential = _stored(_owner(), label="LC-already")
    envelope = credential.api_key

    migration_0016.encrypt_existing(_migration_apps(), None)

    credential.refresh_from_db()
    assert credential.api_key == envelope, "byte-identical, so nothing was double-encrypted"
    assert credential.get_api_key() == PLAIN
    assert "encrypted 0" not in capsys.readouterr().err


@KEYED
def test_the_reverse_migration_restores_readability_for_pre_0016_code(capsys):
    """A rollback has to leave code that predates fix #43 with data it can still
    read - it has no `get_api_key()`."""
    credential = _stored(_owner())

    migration_0016.decrypt_existing(_migration_apps(), None)

    credential.refresh_from_db()
    assert credential.api_key == PLAIN, "back to what pre-0016 code expects"
    assert "reverted 1" in capsys.readouterr().err


@UNKEYED
def test_the_migration_with_no_credential_key_is_a_warning_and_loses_nothing(capsys):
    """`manage.py migrate` has to work with no key configured - CI, the Docker
    build stage and the test suite all run that way - so an absent key cannot fail
    the migration. The other half matters just as much: the row must come out the
    other side BYTE-IDENTICAL. Destroying it would be unrecoverable, since
    `get_api_key()` refuses to hand back plaintext with no key configured."""
    legacy = _historical_row(user_id=_owner().pk, label="LC-nokey-hist",
                             model="gpt-4o-mini", api_key=PLAIN)

    migration_0016.encrypt_existing(_migration_apps(), None)  # must not raise

    stored = _historical_get(pk=legacy.pk)
    assert stored.api_key == PLAIN, "untouched: not blanked, not hashed, not truncated"
    assert stored.key_hint == "" and stored.key_fingerprint == ""

    warning = capsys.readouterr().err
    assert crypto.SETTING in warning and "re-run" in warning, (
        f"the operator must be told the window is still open; got {warning!r}"
    )


def test_the_reverse_migration_with_no_credential_key_refuses_rather_than_losing_the_data(capsys):
    """The dangerous direction. `decrypt_existing` cannot decrypt, so it leaves
    every envelope in place and says the rollback will leave them unreadable by
    the old code. That warning is the operator's only signal, which is why the
    wording is asserted here."""
    with KEYED:
        credential = _stored(_owner(), label="LC-reverse-nokey")
    envelope = credential.api_key

    with UNKEYED:
        migration_0016.decrypt_existing(_migration_apps(), None)  # must not raise
        credential.refresh_from_db()
        assert credential.api_key == envelope, "not blanked: still readable once a key is set"
        warning = capsys.readouterr().err
    assert "UNREADABLE" in warning and "backup" in warning


@KEYED
def test_the_migration_skips_empty_rows(capsys):
    user = _owner()
    _historical_row(user_id=user.pk, label="LC-empty-hist", model="m", api_key="")
    credential = _stored(user, label="LC-done")

    migration_0016.encrypt_existing(_migration_apps(), None)

    credential.refresh_from_db()
    assert credential.get_api_key() == PLAIN, "the encrypted row was left alone"
    assert "encrypted 0" not in capsys.readouterr().err


# --- model bookkeeping ---------------------------------------------------------


@KEYED
def test_the_credential_labels_itself_for_the_audit_trail():
    credential = _stored(_owner(), label="LC-str")
    assert str(credential) == f"{credential.user_id}:LC-str:gpt-4o-mini"


@KEYED
def test_a_label_is_unique_per_user():
    user = _owner()
    _stored(user, label="LC-dup")
    with transaction.atomic():
        with pytest.raises(IntegrityError):
            _stored(user, key="sk-other", label="LC-dup")
        transaction.set_rollback(True)
    # Counted outside the inner atomic block: an IntegrityError leaves the savepoint
    # broken, and no query may run until it is released.
    assert LLMCredential.objects.filter(user=user, label="LC-dup").count() == 1

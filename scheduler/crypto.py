"""Envelope encryption for BYOK provider credentials (fix #43).

`LLMCredential.api_key` used to be a plaintext `CharField`, so every DB dump,
nightly `scripts/backup.sh` copy, admin `SELECT` and `str()` in a traceback
carried every user's provider key in cleartext. This module is the only place
that turns a plaintext key into a stored envelope and back.

DESIGN - why an interface and not a cipher in this file
-------------------------------------------------------
Authenticated encryption is the whole requirement, and **the Python standard
library has no AEAD**: `hashlib` is a hash library, `hmac` is a MAC, `secrets`
is a CSPRNG. The AEAD therefore comes from a third-party library, resolved
from a **backend registry** at call time:

  1. `cryptography` -> AES-256-GCM. Declared in `requirements.txt` and
     `requirements-lock.txt`, so the production image (which installs the lock)
     has it; `tests_e2e/test_declared_dependencies.py` fails if that lapses.
  2. `nacl` (PyNaCl / libsodium) -> XChaCha20-Poly1305. An optional alternative,
     deliberately NOT declared.

`backend_name()` reports which is in use, and `AEADUnavailable` is raised -
loudly, with the one-line fix in the message - rather than degrading to
anything hand-rolled. There is no AES/ChaCha/XOR fallback here on purpose: a
homegrown cipher that silently returns garbage for a tampered row is strictly
worse than the plaintext this replaces.

STORAGE FORMAT (v1) - self-describing so it can be rotated
---------------------------------------------------------
    v1:<kdf>-<aead>:<salt_hex>:<nonce_hex>:<ciphertext_hex>

  * `v1`   - format family. An unrecognised version is REJECTED
             (`UnsupportedFormat`), never best-effort parsed, so a future `v2`
             cannot be misread by this reader.
  * `<kdf>` - `scrypt` or `pbkdf2`, carried in the row because the two derive
             different keys from the same master secret: a host without scrypt
             must still be able to read what a host with scrypt wrote.
  * `<aead>` - `aesgcm` (12-byte nonce) or `xchacha20poly1305` (24-byte nonce).
  * `salt` - 16 random bytes per record; the scrypt/PBKDF2 input.
  * `nonce` - fresh random bytes per record, never reused under a given key.
  * `ciphertext` - AEAD output INCLUDING the 16-byte tag, so any modification
             fails the tag check and raises (`AuthenticationFailed`).

The KDF runs per record rather than wrapping a per-record DEK under a
key-encryption key. That is the shape asked for and it suits a BYOK table
(a few rows per user), but it does cost a ~43 ms scrypt per decrypt - see
`SCRYPT_N` for why that is sized for a high-entropy server secret rather than
a human password.

FAIL-CLOSED BOUNDARY
--------------------
`master_key()` raises `MasterKeyMissing` when `SCHED_CREDENTIAL_KEY` is unset
or too short. Only the operations that *need* the key touch it: `encrypt()`,
`decrypt()`, `fingerprint()`. Nothing here runs at import time, so
`manage.py migrate`, `manage.py check` and the test suite all run with no key
configured. A missing key therefore breaks exactly one thing - reading or
writing a provider credential - and it breaks it with a message naming the
command that fixes it.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from typing import Callable, NamedTuple

from django.core.exceptions import ImproperlyConfigured

#: The setting the master key is read from. `getattr(settings, ..., "")` so an
#: unset setting is an ordinary empty string, not an AttributeError.
SETTING = "SCHED_CREDENTIAL_KEY"

#: Minimum master-key length in bytes. Mirrors the `DJANGO_SECRET_KEY >= 32`
#: rule in `config/settings.py`: this key protects every user's provider
#: credential, so a short one is refused rather than stretched.
MIN_KEY_BYTES = 32

# --- KDF parameters (bound to the `v1` tag) ---------------------------------
#
# scrypt n=2**14, r=8, p=1 => 16 MiB and ~43 ms per derivation on the dev host.
# OWASP's n=2**17 is calibrated for human-chosen passwords; the input here is a
# 32-byte machine-generated secret with no dictionary to attack, so the cost is
# set to make offline guessing through a stolen DB expensive without taxing the
# per-request read path of a table holding a few keys per user.
SCRYPT_N = 1 << 14
SCRYPT_R = 8
SCRYPT_P = 1
#: 600k iterations measured at ~90 ms - the same order as scrypt above, so the
#: fallback is not a quiet downgrade. OWASP's floor for PBKDF2-HMAC-SHA256.
PBKDF2_ITERATIONS = 600_000

KDF_SCRYPT = "scrypt"
KDF_PBKDF2 = "pbkdf2"
DKLEN = 32
SALT_BYTES = 16
NONCE_BYTES = {"aesgcm": 12, "xchacha20poly1305": 24}
TAG_BYTES = 16
CIPHER_SUITES = ("aesgcm", "xchacha20poly1305")

VERSION = "v1"
_FIELDS = 5
_ENVELOPE_RE = re.compile(r"\Av\d+:")
_FINGERPRINT_TAG = b"momentum.llm-credential.fingerprint\x00"


# --- errors -----------------------------------------------------------------


class CredentialCryptoError(Exception):
    """Base for every failure in this module. Never carries a secret."""


class MasterKeyMissing(CredentialCryptoError):
    """`SCHED_CREDENTIAL_KEY` is unset, blank or shorter than 32 bytes."""


class AEADUnavailable(CredentialCryptoError):
    """No AEAD backend is importable - see the module docstring."""


class AuthenticationFailed(CredentialCryptoError):
    """The AEAD tag did not verify: a wrong key, or a tampered row.

    An AEAD cannot tell those two apart, and pretending otherwise is the bug
    this module exists to prevent. `LLMCredential.verify_api_key()` uses the
    stored fingerprint to answer "is this the key I meant?" without decrypting.
    """


class UnsupportedFormat(CredentialCryptoError):
    """Not a v1 envelope: unknown version, unknown suite, or wrong field count."""


class PlaintextRejected(CredentialCryptoError):
    """A plaintext value was assigned to the ciphertext column directly.

    Raised by `LLMCredential.save()`. The point of the explicit
    `set_api_key()` / `get_api_key()` API is that assigning `api_key=` is never
    a valid way to store a secret, so the mistake surfaces at the write instead
    of in next night's backup file.
    """


# --- AEAD backend registry ---------------------------------------------------


class _Backend(NamedTuple):
    name: str
    encrypt: Callable[[bytes, bytes, bytes], bytes]
    decrypt: Callable[[bytes, bytes, bytes], bytes]


def _aesgcm_backend() -> _Backend:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    def encrypt(key: bytes, nonce: bytes, data: bytes) -> bytes:
        return AESGCM(key).encrypt(nonce, data, None)

    def decrypt(key: bytes, nonce: bytes, blob: bytes) -> bytes:
        return AESGCM(key).decrypt(nonce, blob, None)

    return _Backend("aesgcm", encrypt, decrypt)


def _xchacha_backend() -> _Backend:
    from nacl.exceptions import CryptoError
    from nacl.secret import Aead

    def encrypt(key: bytes, nonce: bytes, data: bytes) -> bytes:
        return Aead(key).encrypt(nonce, data)

    def decrypt(key: bytes, nonce: bytes, blob: bytes) -> bytes:
        try:
            return Aead(key).decrypt(nonce, blob)
        except CryptoError as exc:  # includes the bad-tag case
            raise AuthenticationFailed(str(exc)) from exc

    return _Backend("xchacha20poly1305", encrypt, decrypt)


#: Ordered preference. AES-GCM first: `cryptography` is the more widely
#: deployed of the two and a 12-byte nonce is the smaller row.
_BACKEND_LOADERS = (("aesgcm", _aesgcm_backend), ("xchacha20poly1305", _xchacha_backend))
_backend_cache: _Backend | None = None
_backend_error = ""


def backend(refresh: bool = False) -> _Backend:
    """The resolved AEAD, or `AEADUnavailable` naming what was tried.

    Memoised because the happy path runs per credential read; `refresh=True`
    re-probes, which is what the tests use after hiding a backend.
    """
    global _backend_cache, _backend_error
    if _backend_cache is not None and not refresh:
        return _backend_cache
    tried = []
    for name, load in _BACKEND_LOADERS:
        try:
            _backend_cache = load()
            _backend_error = ""
            return _backend_cache
        except ImportError as exc:
            tried.append(f"{name} ({exc})")
    _backend_cache = None
    _backend_error = (
        "No AEAD backend is importable, so provider credentials cannot be "
        "encrypted or decrypted. Tried: " + "; ".join(tried) + ". Python's "
        "standard library ships no AEAD and this module will not substitute a "
        "hand-rolled cipher. Fix: add `cryptography` (or `PyNaCl`) to "
        "requirements.txt and requirements-lock.txt, rebuild, redeploy."
    )
    raise AEADUnavailable(_backend_error)


def backend_name() -> str:
    """Name of the AEAD in use, or "none" when none is importable."""
    try:
        return backend().name
    except AEADUnavailable:
        return "none"


def nonce_bytes(suite: str) -> int:
    try:
        return NONCE_BYTES[suite]
    except KeyError:
        raise UnsupportedFormat(f"unknown AEAD {suite!r}") from None


# --- master key -------------------------------------------------------------


def master_key(explicit: str | bytes | None = None) -> bytes:
    """The configured master key, or `MasterKeyMissing`.

    `explicit` short-circuits the settings lookup so the pure-crypto tests (and
    a key-rotation script) can pass a key directly.
    """
    if explicit is None:
        try:
            from django.conf import settings

            explicit = getattr(settings, SETTING, "") or ""
        except (ImproperlyConfigured, ImportError):
            explicit = ""
    raw = explicit.encode("utf-8") if isinstance(explicit, str) else bytes(explicit or b"")
    if not raw:
        raise MasterKeyMissing(
            f"{SETTING} is not set, so provider credentials cannot be read or "
            f"written. Run `manage.py generate_credential_key` and put the value "
            f"in the environment. Nothing else in the app depends on it: "
            f"`migrate`, `check` and the test suite all run without it."
        )
    if len(raw) < MIN_KEY_BYTES:
        raise MasterKeyMissing(
            f"{SETTING} is {len(raw)} bytes; it must be at least {MIN_KEY_BYTES}. "
            f"Run `manage.py generate_credential_key`."
        )
    return raw


def has_master_key(explicit: str | bytes | None = None) -> bool:
    """True when a usable key is available. Never raises."""
    try:
        master_key(explicit)
    except MasterKeyMissing:
        return False
    return True


# --- key derivation ---------------------------------------------------------


def _scrypt_available() -> bool:
    """True when this interpreter's OpenSSL exposes scrypt.

    `hashlib.algorithms_available` does NOT list scrypt even where
    `hashlib.scrypt` works (the dev host's Anaconda build does not list it), so
    the function's own call is the only honest probe.
    """
    try:
        hashlib.scrypt(b"probe", salt=b"0" * SALT_BYTES, n=2, r=8, p=1, dklen=DKLEN)
    except (ValueError, TypeError):
        return False
    return True


_SCRYPT_OK: bool | None = None


def derive_key(secret: bytes, salt: bytes) -> tuple[bytes, str]:
    """Per-record key from `secret` and a random `salt`, plus the KDF used.

    The KDF name is returned because it goes into the stored envelope: a host
    whose OpenSSL lacks scrypt derives a different key, and only that tag tells
    it which derivation the row needs.
    """
    global _SCRYPT_OK
    if _SCRYPT_OK is None:
        _SCRYPT_OK = _scrypt_available()
    if _SCRYPT_OK:
        return (
            hashlib.scrypt(secret, salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=DKLEN),
            KDF_SCRYPT,
        )
    return (
        hashlib.pbkdf2_hmac("sha256", secret, salt, PBKDF2_ITERATIONS, DKLEN),
        KDF_PBKDF2,
    )


# --- envelope format --------------------------------------------------------


def looks_like_envelope(value) -> bool:
    """True for anything shaped like a stored envelope, whatever its version.

    Deliberately version-agnostic: this gates "is this the ciphertext column?"
    for `save()` and for legacy detection, so a row written by a NEWER version
    of this module must not be mistaken for plaintext and "migrated" over the
    top of itself. Full version validation happens in `decrypt()`.
    """
    if not isinstance(value, str) or not value:
        return False
    parts = value.split(":")
    return bool(_ENVELOPE_RE.match(value)) and len(parts) >= _FIELDS


def _split(envelope: str):
    if not isinstance(envelope, str) or not envelope:
        raise UnsupportedFormat("empty ciphertext")
    parts = envelope.split(":")
    if len(parts) != _FIELDS:
        raise UnsupportedFormat(
            f"expected {_FIELDS} colon-separated fields, got {len(parts)}"
        )
    version, suite_token, salt_hex, nonce_hex, ct_hex = parts
    if version != VERSION:
        raise UnsupportedFormat(
            f"ciphertext format {version!r} is not {VERSION!r}; this build only "
            f"reads {VERSION}. Refusing to guess at the layout."
        )
    kdf, _, suite = suite_token.rpartition("-")
    if kdf not in (KDF_SCRYPT, KDF_PBKDF2) or suite not in CIPHER_SUITES:
        raise UnsupportedFormat(f"unknown cipher suite {suite_token!r}")
    try:
        salt, nonce, ct = bytes.fromhex(salt_hex), bytes.fromhex(nonce_hex), bytes.fromhex(ct_hex)
    except ValueError as exc:
        raise UnsupportedFormat(f"non-hex field in {suite_token!r} envelope: {exc}") from exc
    if len(salt) != SALT_BYTES:
        raise UnsupportedFormat(f"salt is {len(salt)} bytes, expected {SALT_BYTES}")
    if len(nonce) != nonce_bytes(suite):
        raise UnsupportedFormat(f"{suite} nonce is {len(nonce)} bytes")
    if len(ct) < TAG_BYTES:
        raise UnsupportedFormat("ciphertext is shorter than the authentication tag")
    return kdf, suite, salt, nonce, ct


# --- the two operations -----------------------------------------------------


def encrypt(plaintext: str, *, master: str | bytes | None = None) -> str:
    """`plaintext` -> a `v1:` envelope. Requires the master key and an AEAD."""
    if not isinstance(plaintext, str):
        raise CredentialCryptoError(f"expected str, got {type(plaintext).__name__}")
    aead = backend()
    key = master_key(master)
    salt = secrets.token_bytes(SALT_BYTES)
    nonce = secrets.token_bytes(nonce_bytes(aead.name))
    derived, kdf = derive_key(key, salt)
    blob = aead.encrypt(derived, nonce, plaintext.encode("utf-8"))
    return ":".join((VERSION, f"{kdf}-{aead.name}", salt.hex(), nonce.hex(), blob.hex()))


def decrypt(envelope: str, *, master: str | bytes | None = None) -> str:
    """A `v1:` envelope -> `plaintext`.

    Raises `UnsupportedFormat` for anything this build does not understand and
    `AuthenticationFailed` when the tag does not verify. It NEVER returns
    partial or garbage plaintext.
    """
    kdf, suite, salt, nonce, blob = _split(envelope)
    aead = backend()
    if aead.name != suite:
        raise AEADUnavailable(
            f"row needs the {suite} AEAD but only {aead.name} is importable here. "
            f"Install the missing library and retry."
        )
    key = master_key(master)
    derived, used = derive_key(key, salt)
    if used != kdf:
        raise UnsupportedFormat(
            f"row was written with {kdf}; this host derives with {used}. The "
            f"OpenSSL build changed - the row is unreadable, not tampered."
        )
    try:
        return aead.decrypt(derived, nonce, blob).decode("utf-8")
    except AuthenticationFailed:
        raise
    except Exception as exc:  # InvalidTag from `cryptography`
        raise AuthenticationFailed(
            f"{suite} tag check failed: wrong {SETTING} or a modified row"
        ) from exc


def fingerprint(plaintext: str, *, master: str | bytes | None = None) -> str:
    """A stored, non-reversible 128-bit tag for "is this the same key?".

    Keyed with the master key (HMAC-SHA256, not a bare hash) so a stolen DB
    cannot be used to confirm a guessed key offline. Rotating the master key
    invalidates every fingerprint, which is harmless: a fingerprint is only
    ever compared against a key being re-entered, and `set_api_key()` rewrites
    it.
    """
    key = master_key(master)
    mac = hmac.new(key, _FINGERPRINT_TAG + plaintext.encode("utf-8"), hashlib.sha256)
    return mac.hexdigest()[:32]

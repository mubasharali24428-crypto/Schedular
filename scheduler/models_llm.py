"""BYOK credentials: one row per user per key.

api_key is write-only in the UI (never rendered back); list views mask it. Since
migration `0016` it is **never stored in the clear** - see `scheduler/crypto.py`
for the envelope format and the AEAD backend registry. The stored value is a
`v1:<kdf>-<aead>:<salt>:<nonce>:<ciphertext>` envelope; the plaintext exists only
inside `set_api_key()` and `get_api_key()`.

The accessors are explicit methods, not a magic property, on purpose: assigning
`cred.api_key = "sk-..."` is rejected at save time with `PlaintextRejected`
rather than quietly writing a secret to a column that gets copied into every
nightly backup. `masked_key()` deliberately still works with **no master key**
configured, because rendering a settings page must not depend on one.

OUTBOUND URL POLICY (fix #33, `ai/netguard.py`) - read before choosing a
provider. `base_url` is user-supplied, so every URL is validated before the
socket opens: **https on port 443 only, and never an address that is loopback,
private, link-local (including cloud metadata) or otherwise non-global.** So:

- Public, internet-reachable, TLS endpoints work: OpenAI, Anthropic, Gemini,
  Groq, Together, OpenRouter, and a self-hosted Ollama / LM Studio / vLLM
  *published on such an address behind a TLS terminator*.
- `http://localhost:11434/v1` (Ollama), `http://<lan-ip>:1234/v1` (LM Studio)
  and every other plain-http or private/loopback address are **refused** with
  "blocked outbound URL" before any connection is attempted. This is the
  designed behaviour, not a bug or a misconfiguration: allowing it would make
  any authenticated user who can save a key an SSRF primitive against the
  server's own network and metadata endpoint (CWE-918).
- If you need a local model, reach it through a TLS-terminating gateway on a
  permitted address. The policy lives in `ai/netguard.py::validate_url` and is
  enforced in `ai/providers.py::_post`; the block list is readable there.

NOTE - the `PROVIDERS` labels below are baked into migration `0013`, so they
cannot be reworded without a new migration. `openai` still reads
"... OpenRouter, Ollama, ...", which is true only for a *published* Ollama as
described above; the un-published local case is the one this policy refuses.
"""
from __future__ import annotations

import hmac
import logging

from django.conf import settings
from django.db import models

from scheduler import crypto

log = logging.getLogger(__name__)

# Left byte-identical to migration 0013's choices on purpose: Django tracks
# `choices` in Field.deconstruct(), so rewording a label makes
# `makemigrations --check` emit an alter-provider migration. That would
# fail the CI gate (.github/workflows/ci.yml) and the makemigrations guard tests
# for a wording change. The policy that governs these endpoints is the module
# docstring above; rewording the labels needs its own migration.
PROVIDERS = (
    ("openai", "OpenAI-compatible (OpenAI, Groq, Together, OpenRouter, Ollama, ...)"),
    ("anthropic", "Anthropic"),
    ("gemini", "Google Gemini"),
    ("custom", "Custom OpenAI-compatible endpoint"),
)

#: Widened from 256 by migration 0016. A v1 envelope costs 75 bytes of fixed
#: text plus 2 hex bytes per plaintext byte (the AEAD tag included), so the
#: worst case for a 256-byte key is 619 bytes. 1024 keeps a 470-byte key
#: representable and leaves room for a v2 that adds a wrapping DEK.
API_KEY_MAX_LENGTH = 1024


class LLMCredential(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    label = models.CharField(max_length=64)
    provider = models.CharField(max_length=16, choices=PROVIDERS, default="openai")
    base_url = models.CharField(max_length=256, blank=True)
    model = models.CharField(max_length=128)
    #: The v1 envelope (see scheduler/crypto.py). NEVER a plaintext key: assign
    #: through `set_api_key()`, which `save()` enforces.
    api_key = models.CharField(max_length=API_KEY_MAX_LENGTH)
    #: Last 4 characters, stored so `masked_key()` can render a list view with
    #: no master key configured. Four characters of a 40+ character credential
    #: is identification, not disclosure - the same value the UI has always
    #: shown - and it is the only way to keep the display identical.
    key_hint = models.CharField(max_length=8, blank=True, default="")
    #: HMAC-SHA256(master key, key) truncated to 128 bits. Lets a re-entered
    #: key be checked without decrypting, and detects a wrong master key
    #: before it produces a confusing authentication failure.
    key_fingerprint = models.CharField(max_length=64, blank=True, default="")
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("user", "label")
        indexes = [models.Index(fields=("user",), name="llmcredential_user_idx")]

    def __str__(self) -> str:
        return f"{self.user_id}:{self.label}:{self.model}"

    # --- legacy plaintext rows ------------------------------------------------
    #
    # Rows written before 0016 hold a bare key. They are detected by the ABSENCE
    # of the `vN:` envelope prefix, read as-is, and re-keyed on first use.
    # `looks_like_envelope` is version-agnostic on purpose so a row written by a
    # future format is never mistaken for plaintext and overwritten.

    @property
    def is_legacy_plaintext(self) -> bool:
        """True for a pre-0016 row that still stores the key in the clear."""
        return bool(self.api_key) and not crypto.looks_like_envelope(self.api_key)

    def rekey(self) -> bool:
        """Encrypt this row's plaintext in place. True when it re-wrote the row.

        Called from `get_api_key()`. A failed write is logged and swallowed
        rather than raised: the caller already has the plaintext in hand, and
        turning a read into a 500 because the re-key could not be persisted
        would be a worse outcome than leaving one row to be re-keyed on its
        next read. This is Django's own `check_password` upgrade precedent.
        """
        if not self.is_legacy_plaintext or self.pk is None:
            return False
        plaintext = self.api_key
        try:
            self.set_api_key(plaintext)
            self.save(update_fields=["api_key", "key_hint", "key_fingerprint"])
        except Exception:  # noqa: BLE001 - a read must survive a failed upgrade
            log.warning(
                "LLMCredential %s is still stored as plaintext; re-keying failed",
                self.pk, exc_info=True,
            )
            return False
        return True

    # --- the explicit accessors ----------------------------------------------

    def set_api_key(self, plaintext: str) -> None:
        """Encrypt `plaintext` into this row. Does not save - call `save()`.

        Raises `MasterKeyMissing` when `SCHED_CREDENTIAL_KEY` is unset: a key we
        cannot protect is not a key we are willing to store in the clear, so the
        write fails rather than silently degrading to the old behaviour.
        """
        self.api_key = crypto.encrypt(plaintext)
        self.key_hint = plaintext[-4:] if len(plaintext) > 4 else ""
        self.key_fingerprint = crypto.fingerprint(plaintext)

    def get_api_key(self) -> str:
        """The plaintext provider key.

        Fails closed. With no master key configured this raises
        `MasterKeyMissing` - including for a legacy plaintext row, which is
        refused rather than handed back, because returning the cleartext is the
        exact behaviour this change exists to remove. A tampered row raises
        `AuthenticationFailed`; there is no path that returns "" or garbage.
        """
        crypto.master_key()  # fail closed before touching the stored value
        if not self.api_key:
            return ""
        if self.is_legacy_plaintext:
            plaintext = self.api_key
            self.rekey()
            return plaintext
        return crypto.decrypt(self.api_key)

    def verify_api_key(self, candidate: str) -> bool:
        """True when `candidate` is this row's key, without decrypting it.

        Compares the stored fingerprint, so a wrong master key answers False
        here instead of surfacing as an authentication failure later.
        """
        if not self.key_fingerprint:
            return False
        try:
            expected = crypto.fingerprint(candidate)
        except crypto.MasterKeyMissing:
            return False
        return hmac.compare_digest(expected, self.key_fingerprint)

    def masked_key(self) -> str:
        """Display form for a list view. **Needs no master key.**

        Reads `key_hint` - the four characters `set_api_key()` stored at write
        time, which is stored, non-reversible material, so no key is required to
        render it and the master key is never consulted here. A legacy row
        predating the hint falls back to its own plaintext tail, which keeps the
        settings page rendering for rows that have not been re-keyed yet.

        The tail is capped at four characters AT THE DISPLAY BOUNDARY rather than
        only at the writer: `key_hint` is an 8-character column, so a row written
        by anything other than `set_api_key()` could otherwise put more of the key
        on screen than the four-character disclosure contract allows. "****" is
        returned when there is genuinely nothing safe to show - no hint and no
        plaintext - which for a keyed row means a key of four characters or fewer,
        where a "hint" would BE the key.
        """
        hint = self.key_hint or ""
        if not hint and self.is_legacy_plaintext:
            stored = self.api_key or ""
            hint = stored if len(stored) > 4 else ""
        return f"...{hint[-4:]}" if hint else "****"

    # --- the write guard ------------------------------------------------------

    def save(self, *args, **kwargs):
        """Refuse to persist a plaintext key.

        `objects.create(api_key=...)` is the mistake this catches: it still
        reads like the obvious way to save a key and would put cleartext back
        into the backup file. The fix is `cred.set_api_key(k); cred.save()`.
        """
        if self.api_key and not crypto.looks_like_envelope(self.api_key):
            raise crypto.PlaintextRejected(
                f"LLMCredential.api_key holds a plaintext value; assign through "
                f"set_api_key() (which encrypts it) instead of writing the column "
                f"directly. See scheduler/crypto.py."
            )
        return super().save(*args, **kwargs)

"""Per-caller API tokens for /api/ — identity + scopes (fixes #36, #37).

Before this, `ApiTokenAuth` compared the bearer token to one shared static
secret (`SCHED_API_TOKEN`). Every caller was the same principal: a leaked token
was unlimited full read on every published timetable, nobody could tell who
used it, and there was no way to cut off one caller without rotating the
secret for everyone. Each row here is one caller instead — named, scoped,
attributable, individually revocable, optionally expiring.

**The plaintext exists only in the `generate()` return value.** What is stored
is `sha256(plaintext)`; `token_hash` is `unique=True`, so the lookup in
`ApiTokenAuth` is one indexed equality, and a database read cannot recover the
secret (the token is 48 chars of CSPRNG output — there is nothing to brute
force). This is the same posture as `LLMCredential` (`models_llm.py`): a
credential column that gets copied into every nightly backup must not hold
cleartext.

Scopes are enforced per endpoint in `scheduler/api.py::scoped`, NOT by the
middleware: `SecurityMiddleware.EXEMPT_PREFIXES` contains `/api/`, so nothing
mounted there gets the session gate or its `WRITE_ROLES` check. `ApiTokenAuth`
is the only thing in front of an /api/ view, which is exactly why "has_scope"
cannot live in the model alone. `ALL_SCOPES` is the vocabulary; `generate()`
refuses an unknown scope name rather than minting a token that would then be
silently denied on every call.
"""
from __future__ import annotations

import hashlib
import logging
import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone

log = logging.getLogger(__name__)

# The scope vocabulary. Callers must use these names (see `generate`): a
# typo'd scope is a token that authenticates and then 403s on every call,
# which reads like an outage and is not debuggable from the outside.
SCOPE_READ = "read"
SCOPE_WRITE = "write"
ALL_SCOPES: tuple[str, ...] = (SCOPE_READ, SCOPE_WRITE)
#: What `generate()` mints when the caller says nothing. The API is read-only
#: by design (`docs/integration_contract.md`), so a read token is the only
#: useful default; pass `scopes=` explicitly for anything else. Note this is
#: the *factory* default — the column default below is the empty list, so a row
#: created straight through the ORM with no scopes has none and is denied all.
DEFAULT_SCOPES: tuple[str, ...] = (SCOPE_READ,)

#: Recognisable prefix so a leaked token is identifiable in a log or a paste.
TOKEN_PREFIX = "schd_"
TOKEN_ENTROPY_BYTES = 32
TOKEN_PLAINTEXT_LEN = len(TOKEN_PREFIX) + 43  # token_urlsafe(32) is 43 chars
#: sha256 hex is exactly 64, which is why `token_hash` is max_length=64.
HASH_LEN = 64

#: `last_used_at` is stamped at most this often, so "is this token still in
#: use?" stays answerable without taking SQLite's write lock on every call.
LAST_USED_REFRESH_SECONDS = 300


def hash_token(plaintext: str) -> str:
    """sha256 hex of the plaintext. The only thing that is ever stored."""
    return hashlib.sha256(plaintext.encode("utf-8")).hexdigest()


def normalize_scopes(scopes) -> list[str]:
    """Validate + de-duplicate `scopes`, preserving the caller's order.

    Raises `ValueError` on an unknown name. Failing loudly at mint time is the
    whole point: a typo must not become a permanently, invisibly denied token.
    """
    out: list[str] = []
    for name in scopes or ():
        if name not in ALL_SCOPES:
            raise ValueError(
                f"unknown API scope {name!r}; allowed: {', '.join(ALL_SCOPES)}"
            )
        if name not in out:
            out.append(name)
    return out


class ApiToken(models.Model):
    """One named API credential. Mint with `generate()`; cut off with `revoke()`."""

    #: Operator-facing name for the caller this token belongs to ("erp-sync",
    #: "hod-cs"). This is the string that lands in the access log and in an
    #: audit row, so it is what replaces "one shared secret".
    label = models.CharField(max_length=64)
    #: sha256 hex of the token — NEVER the token. See the module docstring.
    token_hash = models.CharField(max_length=HASH_LEN, unique=True)
    #: Optional owner. NULL for a machine/integration credential with no login;
    #: a row with a user is attributable in the audit log by name.
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.CASCADE, related_name="api_tokens",
    )
    #: JSON list drawn from `ALL_SCOPES`. Empty = nothing is permitted.
    scopes = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)
    #: NULL = never expires. A non-null value in the past means `is_valid()` False.
    expires_at = models.DateTimeField(null=True, blank=True)
    #: Set by `revoke()`. A revoked row is kept, not deleted, so an operator can
    #: still see which caller a token belonged to after cutting it off.
    revoked_at = models.DateTimeField(null=True, blank=True)
    #: Throttled stamp — see `LAST_USED_REFRESH_SECONDS`.
    last_used_at = models.DateTimeField(null=True, blank=True)
    #: 5.2: lifetime authenticated-request counter (rate limiting lives in the
    #: sliding window; this is the attributable total an operator reads).
    request_count = models.BigIntegerField(default=0)

    class Meta:
        indexes = [
            models.Index(fields=("user",), name="apitoken_user_idx"),
        ]
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"{self.label}:{self.user_id or '-'}"

    # -- minting --------------------------------------------------------------

    @classmethod
    def generate(
        cls, *, label: str, user=None, scopes=None, expires_at=None,
    ) -> tuple[ApiToken, str]:
        """Create a token and return `(row, plaintext)`.

        The plaintext is returned ONCE and is not recoverable afterwards — it
        exists in this tuple and nowhere else. Losing it means revoking this
        row and minting another; there is no reset endpoint, by design.

        `scopes=None` mints `DEFAULT_SCOPES` (read — the only thing the
        read-only API accepts today). An unknown scope name raises `ValueError`.
        """
        plaintext = TOKEN_PREFIX + secrets.token_urlsafe(TOKEN_ENTROPY_BYTES)
        if scopes is None:
            scopes = DEFAULT_SCOPES
        row = cls(
            label=label,
            token_hash=hash_token(plaintext),
            user=user,
            scopes=normalize_scopes(scopes),
            expires_at=expires_at,
        )
        row.save()
        return row, plaintext

    # -- state ----------------------------------------------------------------

    def is_expired(self) -> bool:
        """True once `expires_at` has passed. A NULL expiry never expires."""
        if self.expires_at is None:
            return False
        return self.expires_at <= timezone.now()

    def is_revoked(self) -> bool:
        return self.revoked_at is not None

    def is_valid(self) -> bool:
        """The single "may this token authenticate?" answer (fail closed)."""
        return not self.is_revoked() and not self.is_expired()

    def has_scope(self, name: str) -> bool:
        return name in (self.scopes or [])

    def revoke(self, *, now=None) -> None:
        """Cut this token off. Idempotent; never cascades to another row."""
        if self.revoked_at is not None:
            return
        self.revoked_at = now or timezone.now()
        self.save(update_fields=["revoked_at"])

    def touch_last_used(self, *, now=None) -> bool:
        """Stamp `last_used_at`, at most once per `LAST_USED_REFRESH_SECONDS`.

        Returns True if it wrote. Skipping the write inside the window is what
        keeps this off SQLite's single write lock on every authenticated API
        call; a token stamped four minutes ago still reads as "in use". A failed
        stamp is logged and swallowed — the request authenticated already, and
        turning that into a 500 would be worse than a stale timestamp (same
        posture as `LLMCredential.rekey`).
        """
        now = now or timezone.now()
        last = self.last_used_at
        if last is not None and (now - last).total_seconds() < LAST_USED_REFRESH_SECONDS:
            return False
        self.last_used_at = now
        try:
            self.save(update_fields=["last_used_at"])
        except Exception:  # noqa: BLE001 — never fail a served request over a stamp
            log.warning("ApiToken %s: last_used_at stamp failed", self.pk, exc_info=True)
            return False
        return True

    def masked_token(self) -> str:
        """Display form for a list view. Reveals no part of the secret.

        Prefix plus the last 4 characters of the *hash*, the same
        "identification, not disclosure" trade `LLMCredential.masked_key()`
        makes: the hash is one-way over 48 characters of CSPRNG output, so its
        tail cannot be walked back to a token. Stable per row, which is what
        makes it useful for "is this the token I think it is?".
        """
        return f"{TOKEN_PREFIX}...{(self.token_hash or '')[-4:]}"


class ApiVersionUsage(models.Model):
    """1.9 — durable per-version API usage, one row per (version, day).

    The v1 freeze decision must be measured, not guessed: this counter totals
    authenticated requests per API version per local day, across both lanes —
    the token-auth ninja API (`V1AwareNinjaAPI.create_temporal_response`) and
    the session-auth student API (`views_student_api`). Best-effort by the
    same contract as `ApiToken.request_count`: a counting failure is logged
    and swallowed, never fails the call. v1's row is the freeze input; v2's
    row is the migration signal — the consumer inventory decides, not hope.
    """

    version = models.CharField(max_length=8)
    day = models.DateField()
    count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("version", "day"),
                                    name="unique_apiusage_version_day"),
        ]

    def __str__(self) -> str:
        return f"api {self.version} {self.day.isoformat()}: {self.count}"

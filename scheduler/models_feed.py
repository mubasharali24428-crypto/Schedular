"""Revocation for the sessionless feed tokens (M-5 open item, closed 2026-10-30).

Three URLs authenticate by signed token alone and bypass the login middleware
(`security.EXEMPT_PREFIXES` covers `/my/ics/`, `/room/ics/`, `/widget/`): a
teacher's whole-term ICS, one room's ICS, and the lock-screen JSON widget. They
are `TimestampSigner` values, so they carry no state — once a link escapes there is
no way to cut it off. M-1 narrowed who can *see* a room link, and the TTL bounds
the exposure at a year, but "a year of someone else reading that teacher's
timetable" is not a control. The only real lever was rotating `DJANGO_SECRET_KEY`,
which invalidates every credential, session and API token in the installation.

One row per cut-off link closes that. The posture copies `ApiToken`
(`models_token.py`): store `sha256(plaintext)` only, never the token, so a nightly
backup of this table cannot hand out live feed URLs; `unique=True` makes the check
one indexed equality. The cutoff is keyed on the **token**, not the subject, because
`TimestampSigner` stamps with second granularity: the next minted link for the same
room is a different string, so cutting one leaked URL down does not take the room's
feed with it. Inside the same second the two strings are identical and a re-mint
stays blocked — pinned in `scheduler/test_feed_revocation.py`.

The check lives inside the unsign helpers (`ics_tokens.teacher_from`,
`ics_tokens.room_from`, `widget_tokens.feed_for`) rather than in the views: those
three functions are the only way a feed token resolves at all, so a consumer cannot
forget to enforce it.
"""
from __future__ import annotations

from django.conf import settings
from django.db import models

from scheduler.models_token import HASH_LEN, hash_token

#: The three credential families that resolve without a session. `kind` is a label
#: for the operator reading this table; the cutoff itself is the digest.
KINDS: tuple[str, ...] = ("teacher", "room", "widget")

#: A real signed feed token is ~60-90 characters. Anything much longer is a paste
#: artefact or an attack payload, and hashing it buys nothing, so `revoke` refuses.
MAX_TOKEN_LEN = 2048


class FeedRevocation(models.Model):
    """One cut-off feed link. Kept forever: a revoked credential stays revoked."""

    #: sha256 hex of the token as it was presented. NEVER the token (see module docstring).
    token_hash = models.CharField(max_length=HASH_LEN, unique=True)
    #: Which family it came from — one of `KINDS`.
    kind = models.CharField(max_length=16)
    #: The decoded subject (teacher name, room code, roll number) kept for the operator.
    #: Deliberately not the credential: this column is searchable context, not a secret.
    subject = models.CharField(max_length=128, blank=True, default="")
    #: Who took it down. NULL for a CLI/manual revocation with no login behind it.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="feed_revocations",
    )
    reason = models.CharField(max_length=200, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"{self.kind}:{self.subject or '-'}"

    def masked_token(self) -> str:
        """Identification, not disclosure — the hash tail, as `ApiToken` does it."""
        return f"{self.kind} ...{(self.token_hash or '')[-4:]}"


def revoke(token, *, kind: str = "", subject: str = "", by_user=None,
           reason: str = "") -> FeedRevocation:
    """Cut one feed link off. Idempotent: re-revoking returns the original row.

    Raises `ValueError` on a token that identifies nothing (blank, non-string,
    absurdly long) or an unknown `kind`. A revocation call that could store a
    non-specific record would be a way to deny service to feeds nobody named.
    """
    if not isinstance(token, str) or not token.strip():
        raise ValueError("a feed revocation needs the exact token being cut off")
    if len(token) > MAX_TOKEN_LEN:
        raise ValueError(f"token too long to revoke (max {MAX_TOKEN_LEN} characters)")
    if kind not in KINDS:
        raise ValueError(f"unknown feed kind {kind!r}; allowed: {', '.join(KINDS)}")
    row = FeedRevocation.objects.filter(token_hash=hash_token(token)).first()
    if row is not None:
        return row
    return FeedRevocation.objects.create(
        token_hash=hash_token(token), kind=kind, subject=(subject or "").strip()[:128],
        created_by=by_user, reason=(reason or "").strip()[:200],
    )


def is_revoked(token) -> bool:
    """The single "has this link been cut off?" answer. Never raises on bad input.

    A database failure propagates instead of returning False: "cannot tell whether
    this is revoked" is not licence to serve it. The feed views read the database
    immediately afterwards anyway, so fail-open here would only mask an outage as a
    working credential.
    """
    if not isinstance(token, str) or not token:
        return False
    return FeedRevocation.objects.filter(token_hash=hash_token(token)).exists()


def _salted(token, salt: str):
    """Unsign with one salt, expiry ignored. None on any signature failure."""
    from django.core.signing import BadSignature, TimestampSigner

    try:
        return TimestampSigner(salt=salt).unsign(token)
    except BadSignature:
        return None


def describe(token) -> tuple[str, str] | None:
    """Which feed family signs this token, and what does it name? None if none does.

    The revoke form needs the label: an operator pastes a leaked URL and should get a
    row reading `room CSE-101`, not an anonymous digest. Expiry is deliberately ignored
    — an expired link is still worth recording as cut off — and the revocation table is
    not consulted, because this runs on the way IN, before anything is blocked.
    """
    from scheduler.ics_tokens import SALT, SALT_ROOM
    from scheduler.widget_tokens import SALT as WIDGET_SALT

    if not isinstance(token, str) or not token.strip():
        return None
    token = token.strip()
    for kind, salt in (("teacher", SALT), ("room", SALT_ROOM), ("widget", WIDGET_SALT)):
        value = _salted(token, salt)
        if value is None:
            continue
        if kind == "widget":
            who, _, key = value.partition(":")
            return ("widget", key) if key and who in ("teacher", "student") else None
        prefix = "teacher:" if kind == "teacher" else "room:"
        return (kind, value[len(prefix):]) if value.startswith(prefix) else None
    return None


def extract_token(pasted: str) -> str:
    """Pull the credential out of whatever the operator actually copied.

    What leaks is a browser bar, not a token: `http://host/room/ics/<token>/`. The
    three feed paths are matched explicitly, so a paste of an unrelated page URL is
    returned unchanged and then fails `describe` — the form reports "not a feed
    credential" rather than silently revoking the wrong thing.
    """
    import re

    text = (pasted or "").strip()
    match = re.search(r"/(?:room/ics|my/ics|share)/([^/?#\s]+)", text)
    if match:
        return match.group(1)
    match = re.search(r"/widget/([^.?#\s]+)\.json", text)
    return match.group(1) if match else text

"""P51 — per-teacher ICS subscription tokens (A1 token half; views are A3's).

Signed, not encrypted: the teacher name stays readable inside the token;
the TimestampSigner signature is what stops forgery. The thin subscribed
view + route land via the A0 snippet in this session's report.

Because a token is signature-only it carries no state, so forgery was stopped
but revocation did not exist: a leaked link stayed live for its whole TTL. Both
resolvers here now consult `models_feed.is_revoked` (see that module), which is
how `/my/ics/` and `/room/ics/` can be cut off without rotating `SECRET_KEY`.
"""
from django.conf import settings
from django.core.signing import BadSignature, TimestampSigner

SALT = "teacher-ics"
TTL_SECONDS = 365 * 24 * 3600  # 1y fallback; settings SCHED_ICS_TTL_SECONDS wins
_PREFIX = "teacher:"
# 4.6: same scheme, room-keyed — separate salt so a teacher token can never be
# unsign as a room token and vice versa.
SALT_ROOM = "room-ics"
_PREFIX_ROOM = "room:"


def _signer() -> TimestampSigner:
    return TimestampSigner(salt=SALT)


def _blocked(token) -> bool:
    """Has this exact link been cut off? Imported lazily for the same reason
    `widget_tokens._rows` is: keep this module importable without app models loaded.

    Enforced here, not in the views — `teacher_from`/`room_from` are the only way a
    feed token resolves, so no consumer can forget the check.
    """
    from scheduler.models_feed import is_revoked

    return is_revoked(token)


def token_for(teacher: str) -> str:
    """Sign ``teacher:<name>`` (name stripped to match the P44 row filter)."""
    return _signer().sign(f"{_PREFIX}{(teacher or '').strip()}")


def teacher_from(token, max_age=None) -> str | None:
    """Unsign; bad/expired/blank/malformed/**revoked** token -> None (never raises)."""
    if not token or not isinstance(token, str):
        return None
    if max_age is None:
        max_age = getattr(settings, "SCHED_ICS_TTL_SECONDS", TTL_SECONDS)
    try:
        value = _signer().unsign(token, max_age=max_age)
    except BadSignature:
        return None
    if not value.startswith(_PREFIX) or _blocked(token):
        return None
    return value[len(_PREFIX):]


def subscribe_url(request, teacher: str) -> str:
    """Absolute subscription URL; path is /my/ics/<token>/ (ui: is the name)."""
    return request.build_absolute_uri(f"/my/ics/{token_for(teacher)}/")


def room_token_for(room: str) -> str:
    """Sign ``room:<code>`` — the per-room ICS feed's credential (4.6)."""
    return TimestampSigner(salt=SALT_ROOM).sign(f"{_PREFIX_ROOM}{(room or '').strip()}")


def room_from(token, max_age=None) -> str | None:
    """Unsign a room token; bad/expired/blank/malformed/**revoked** -> None (never raises)."""
    if not token or not isinstance(token, str):
        return None
    if max_age is None:
        max_age = getattr(settings, "SCHED_ICS_TTL_SECONDS", TTL_SECONDS)
    try:
        value = TimestampSigner(salt=SALT_ROOM).unsign(token, max_age=max_age)
    except BadSignature:
        return None
    if not value.startswith(_PREFIX_ROOM) or _blocked(token):
        return None
    return value[len(_PREFIX_ROOM):]

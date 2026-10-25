"""P51 — per-teacher ICS subscription tokens (A1 token half; views are A3's).

Signed, not encrypted: the teacher name stays readable inside the token;
the TimestampSigner signature is what stops forgery. The thin subscribed
view + route land via the A0 snippet in this session's report.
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


def token_for(teacher: str) -> str:
    """Sign ``teacher:<name>`` (name stripped to match the P44 row filter)."""
    return _signer().sign(f"{_PREFIX}{(teacher or '').strip()}")


def teacher_from(token, max_age=None) -> str | None:
    """Unsign; bad/expired/blank/malformed token -> None (never raises)."""
    if not token or not isinstance(token, str):
        return None
    if max_age is None:
        max_age = getattr(settings, "SCHED_ICS_TTL_SECONDS", TTL_SECONDS)
    try:
        value = _signer().unsign(token, max_age=max_age)
    except BadSignature:
        return None
    return value[len(_PREFIX):] if value.startswith(_PREFIX) else None


def subscribe_url(request, teacher: str) -> str:
    """Absolute subscription URL; path is /my/ics/<token>/ (ui: is the name)."""
    return request.build_absolute_uri(f"/my/ics/{token_for(teacher)}/")


def room_token_for(room: str) -> str:
    """Sign ``room:<code>`` — the per-room ICS feed's credential (4.6)."""
    return TimestampSigner(salt=SALT_ROOM).sign(f"{_PREFIX_ROOM}{(room or '').strip()}")


def room_from(token, max_age=None) -> str | None:
    """Unsign a room token; bad/expired/blank/malformed -> None (never raises)."""
    if not token or not isinstance(token, str):
        return None
    if max_age is None:
        max_age = getattr(settings, "SCHED_ICS_TTL_SECONDS", TTL_SECONDS)
    try:
        value = TimestampSigner(salt=SALT_ROOM).unsign(token, max_age=max_age)
    except BadSignature:
        return None
    return value[len(_PREFIX_ROOM):] if value.startswith(_PREFIX_ROOM) else None

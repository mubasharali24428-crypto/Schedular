"""FaceScope-parity security layer (A0 unblock, 2026-09-30).

Ports three FaceScope v2 patterns onto the stack-locked Django side, using
Django built-ins only (no new libraries):

1. **Role resolution** — FaceScope's `require_admin`/`require_operator`
   dependencies become a role gate: superuser/staff -> "admin", Django groups
   "admin"/"hod" -> that role, everyone else -> "teacher". This enforces the
   locked domain rule (Admin/HR full edit, Teacher zero edit) without touching
   the reserved `AppUser` fields — auth is Django's, roles are groups.

2. **Audit attribution** — FaceScope's `audit_service.record()` takes actor and
   IP from the request, so no caller can forget them. A ContextVar carries
   (actor, ip) for the duration of the request; `views_ui.audit()` reads it.

3. **Access gate + throttle** — `SCHED_REQUIRE_LOGIN` gates reads (redirect to
   login) and writes (role check, 403) exactly like FaceScope's JWT middleware.
   Login POSTs are throttled 10/min per IP — FaceScope's `auth` tier — and the
   limiter **fails open** on cache errors, mirroring FaceScope's Redis-outage
   behaviour: availability beats throttling.

4. **Correlation id + access log** — every request gets a `request_id` (an
   inbound `X-Request-ID` when it is log-safe, else a generated hex id) held in
   the `scheduler.logfields` ContextVar for the whole request, echoed on the
   response as `X-Request-ID` and attached to one structured access-log line.
   That id is the join key between a log line, an audit row and a support
   ticket. No cookies, headers, tokens or bodies are ever logged.

Off by default while `DEBUG=True`, so the pilot/dev loop and the existing
test suite behave exactly as before; set `SCHED_REQUIRE_LOGIN=1` (or run with
`DEBUG=0`) to enforce.
"""
from __future__ import annotations

import ipaddress
import logging
import time
from contextvars import ContextVar, Token

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.urls import reverse

def current_role(request) -> dict:
    """Template context: the caller's role (sidebar card, future role gating)."""
    return {"current_role": role_of(getattr(request, "user", None))}


# --- Password validators (FaceScope services/password_policy.py ports) ------
from django.core.exceptions import ValidationError  # noqa: E402  (validators live here)


def _has_run_of(seq: str, n: int) -> bool:
    return any(seq[i:i + n] == seq[i] * n for i in range(len(seq) - n + 1))


def _has_sequence(seq: str, n: int) -> bool:
    for i in range(len(seq) - n + 1):
        chunk = seq[i:i + n]
        if all(ord(b) - ord(a) == 1 for a, b in zip(chunk, chunk[1:])):
            return True
    return False


class NoRepeatRunValidator:
    """No 4+ identical characters in a row ('aaaa...') — FaceScope rule."""

    def validate(self, password, user=None):
        lowered = password.lower()
        if _has_run_of(lowered, 4):
            raise ValidationError(
                "Password must not contain 4 or more repeated characters.",
                code="password_no_repeat_run",
            )

    def get_help_text(self):
        return "Avoid 4+ identical characters in a row (e.g. 'aaaa')."


class NoSequenceValidator:
    """No ascending runs like 'abcd' or '2345' — FaceScope rule."""

    def validate(self, password, user=None):
        lowered = password.lower()
        if _has_sequence(lowered, 4):
            raise ValidationError(
                "Password must not contain sequences like 'abcd' or '2345'.",
                code="password_no_sequence",
            )

    def get_help_text(self):
        return "Avoid keyboard/number sequences like 'abcd' or '2345'."

_audit_ctx: ContextVar[tuple[str, str]] = ContextVar("scheduler_audit_ctx", default=("system", ""))

#: Module logger. `_trusted_proxies()` warns through it on an unparseable
#: `SCHED_TRUSTED_PROXIES` entry — a silent skip would look like "no proxy".
log = logging.getLogger("scheduler.security")

# Roles that may mutate state — the locked domain rule: Admin/HR full edit.
WRITE_ROLES = ("admin", "hod")
# Login throttle tier — FaceScope `auth` tier: 10 requests/minute per IP.
AUTH_TIER = {"limit": 10, "window": 60}
# Per-account lockout (P48 — closes the FaceScope backlog item): N consecutive
# failed logins for one username block the next attempt for a window.
# Tunables: SCHED_LOCKOUT_ATTEMPTS (default 5), SCHED_LOCKOUT_SECONDS (900).


def audit_context() -> tuple[str, str]:
    """(actor, ip) for the request being handled; ("system", "") outside a request."""
    return _audit_ctx.get()


#: Parsed `SCHED_TRUSTED_PROXIES`, memoised on the raw setting string so
#: `override_settings` in a test is still honoured (the parse is pure, and a
#: mis-typed CIDR must not be paid for on every audited request).
_trusted_proxy_cache: tuple[str, tuple] = ("", ())


def _trusted_proxies() -> tuple:
    """`(networks,)` from `SCHED_TRUSTED_PROXIES`; empty tuple = trust nothing.

    Comma-separated IPs or CIDRs. A bare IP is treated as a single-host network
    (`strict=False`), so an operator can write `10.0.0.7` instead of
    `10.0.0.7/32`. An entry that will not parse is logged and skipped: one bad
    value must not silently disable the *other*, valid proxies.
    """
    global _trusted_proxy_cache
    raw = str(getattr(settings, "SCHED_TRUSTED_PROXIES", "") or "")
    cached_raw, cached = _trusted_proxy_cache
    if cached_raw == raw:
        return cached
    networks = []
    for entry in raw.split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            networks.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            log.warning("SCHED_TRUSTED_PROXIES: %r is not an IP or CIDR; skipped",
                        entry)
    _trusted_proxy_cache = (raw, tuple(networks))
    return _trusted_proxy_cache[1]


def _is_trusted(address: str, networks: tuple) -> bool:
    """True when `address` parses as an IP inside one of `networks`."""
    if not address:
        return False
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip in network for network in networks)


def _peer_address(request) -> str:
    """The socket peer, from `META` — NOT `request.REMOTE_ADDR`.

    Django 5.x `HttpRequest.__getattr__` resolves only `self._headers`, so
    `getattr(request, "REMOTE_ADDR", "")` does not fall through to `META`; it
    raises AttributeError and this function was silently getting `""` for every
    request that sent no X-Forwarded-For. The access log's `"ip": ""` on a
    plain /healthz/ probe is that bug, visible. Read `META` directly, and keep
    the attribute path for the non-HttpRequest objects tests hand in.
    """
    meta = getattr(request, "META", None)
    if isinstance(meta, dict):
        return str(meta.get("REMOTE_ADDR", "") or "").strip()
    return str(getattr(request, "REMOTE_ADDR", "") or "").strip()


def client_ip(request) -> str:
    """The caller IP worth writing into `AuditLog.ip_address`.

    `X-Forwarded-For` and `X-Real-IP` are client-controlled: any caller can send
    either header and choose the IP recorded against their own action. So they
    are honoured only when the immediate peer (`REMOTE_ADDR`) is a proxy the
    operator declared in `SCHED_TRUSTED_PROXIES`. With that setting empty — the
    default — nothing is trusted and the answer is the socket peer, which the
    client cannot forge.

    When the peer IS trusted, the XFF chain is walked RIGHT to LEFT, skipping
    trusted hops, and the first untrusted address is the caller. Taking the
    leftmost entry instead (what this did before) returns whatever the client
    prepended, since the client's own value is always leftmost.

    Every path keeps the 45-character truncation the `AuditLog` column wants.
    """
    peer = _peer_address(request)
    networks = _trusted_proxies()
    if not peer or not networks or not _is_trusted(peer, networks):
        return peer[:45]
    forwarded = request.headers.get("x-forwarded-for") or ""
    hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
    for hop in reversed(hops):
        if not _is_trusted(hop, networks):
            return hop[:45]
    if hops:
        # Every hop is inside our own proxy range, so the header cannot name an
        # untrusted caller. Leftmost is the conventional answer (the address the
        # outermost proxy saw) and is never worse than falling back to the peer.
        return hops[0][:45]
    real_ip = (request.headers.get("x-real-ip") or "").strip()
    if real_ip:
        return real_ip[:45]
    return peer[:45]


def role_of(user) -> str:
    """Resolve the caller's role: superuser/staff -> admin, groups admin/hod,
    everyone else -> teacher (read-only by the gate below)."""
    if not getattr(user, "is_authenticated", False):
        return "guest"
    if user.is_superuser:
        return "admin"
    for group in user.groups.all():
        if group.name in WRITE_ROLES:
            return group.name
    if user.is_staff:
        return "admin"
    return "teacher"


def require_write_role(view=None, *, refusal: str = "json"):
    """View-level `WRITE_ROLES` gate for mutating endpoints that do not sit
    behind the middleware's role check (P1.7).

    `/api/` is exempt from `SecurityMiddleware` (token auth lives there), and
    JSON POST views such as the AI tool executor were guarded only by
    `login_required` — a teacher could drive every AI mutation. This decorator
    is the missing per-view half of the same rule, applied at the view so it
    holds regardless of how the deployment configures `SCHED_REQUIRE_LOGIN`.
    Every refusal audits `authz_denied`, like the domain layer's other gates.

    `refusal="html"` is the same rule for the app shell: `_forbidden_response`
    answers HTMX controls with a redirect instead of a JSON body. The gate is
    not theoretical — with `SCHED_REQUIRE_LOGIN` off (any dev posture) a teacher
    used to be able to POST `/publish/<pk>/` and it published.
    """
    from functools import wraps

    def decorator(func):
        @wraps(func)
        def wrapper(request, *args, **kwargs):
            # A safe method is not this gate's business: the view answers 405 for
            # it, and several pins assert exactly that (GET cannot publish).
            if getattr(request, "method", "") in ("GET", "HEAD", "OPTIONS"):
                return func(request, *args, **kwargs)
            role = role_of(getattr(request, "user", None))
            if role not in WRITE_ROLES:
                from scheduler.services import audit  # deferred: services imports this module

                audit("authz_denied", "Endpoint", getattr(request, "path", "")[:200],
                      f"write role required; caller role is {role!r}")
                if refusal == "html":
                    return _forbidden_response(request)
                return JsonResponse(
                    {"success": False, "error": "your role cannot change scheduling data"},
                    status=403,
                )
            return func(request, *args, **kwargs)

        return wrapper

    return decorator if view is None else decorator(view)


def _take_token(key: str) -> tuple[bool, int]:
    """Sliding-window counter in the cache. Returns (allowed, retry_after).

    Fail-open on any cache error — the same contract as FaceScope's Redis
    rate limiter: an outage of the limiter must never take the API down.
    """
    limit, window = AUTH_TIER["limit"], AUTH_TIER["window"]
    if getattr(settings, "SCHED_RATE_LIMIT_DISABLED", False):
        return True, 0
    try:
        from django.core.cache import cache

        now = time.time()
        raw = cache.get(key)
        hits = [t for t in (raw or []) if t > now - window]
        if len(hits) >= limit:
            return False, max(1, int(window - (now - hits[0])))
        hits.append(now)
        cache.set(key, hits, window)
        return True, 0
    except Exception:  # noqa: BLE001 — fail open, exactly like FaceScope
        return True, 0


def take_ai_tool_token(request) -> tuple[bool, int]:
    """1.6 — sliding-window throttle for the mutating AI tool endpoints.

    Same primitive as the login throttle (`_take_token`): a list of timestamps
    in the cache, **fail-open** on any cache error — a limiter outage must
    never take the AI surface down. Keyed per user; anonymous callers never
    reach this because the role gate runs first (decorator order), so the key
    always names a real principal. Tunables: `SCHED_AI_TOOL_RATE_LIMIT`
    (default 30 calls) per `SCHED_AI_TOOL_RATE_WINDOW` (default 300 seconds).
    """
    limit = int(getattr(settings, "SCHED_AI_TOOL_RATE_LIMIT", 30))
    window = int(getattr(settings, "SCHED_AI_TOOL_RATE_WINDOW", 300))
    if getattr(settings, "SCHED_RATE_LIMIT_DISABLED", False) or limit <= 0 or window <= 0:
        return True, 0
    try:
        from django.core.cache import cache

        now = time.time()
        key = f"ai_tool_rate:{getattr(request.user, 'pk', None) or 'anon'}"
        raw = cache.get(key)
        hits = [t for t in (raw or []) if t > now - window]
        if len(hits) >= limit:
            return False, max(1, int(window - (now - hits[0])))
        hits.append(now)
        cache.set(key, hits, window)
        return True, 0
    except Exception:  # noqa: BLE001 — fail open, exactly like the login throttle
        return True, 0


def ai_tool_rate_limited(view=None):
    """1.6 — 429 + Retry-After when the per-user AI tool throttle is full.

    Stacks BELOW `require_write_role` (closest to the view), so only an
    authenticated write-role caller consumes a token — refusals are free, the
    authorized surface is what gets bounded. The refusal is the standard AI
    envelope shape (`{"success": False, "error": ...}`), not an opaque
    server_error: the caller did nothing wrong but wait.
    """
    def decorator(func):
        from functools import wraps

        @wraps(func)
        def wrapper(request, *args, **kwargs):
            allowed, retry_after = take_ai_tool_token(request)
            if not allowed:
                response = JsonResponse(
                    {"success": False,
                     "error": f"Too many AI requests — try again in {retry_after}s."},
                    status=429)
                response["Retry-After"] = str(retry_after)
                return response
            return func(request, *args, **kwargs)

        return wrapper

    return decorator if view is None else decorator(view)


def _unauthenticated_response(request):
    """Anonymous caller on a gated route: HTML gets the login redirect, HTMX
    gets an HX-Redirect so the swap lands on the login page instead of dying."""
    login_url = reverse("login")
    if request.headers.get("HX-Request") == "true":
        response = HttpResponse(status=401)
        response["HX-Redirect"] = f"{login_url}?next={request.get_full_path()}"
        return response
    return redirect_to_login(request.get_full_path(), login_url)


def _forbidden_response(request) -> HttpResponse:
    """Authenticated but lacking the role (e.g. teacher posting a mutation)."""
    if request.headers.get("HX-Request") == "true":
        response = HttpResponse(status=403)
        response["HX-Redirect"] = request.get_full_path()
        return response
    return HttpResponseForbidden(
        "403 — your role cannot change timetable data. Admin/HR only."
    )


def _lockout_key(username: str) -> str:
    import hashlib
    return "login-lockout:" + hashlib.sha256((username or "").encode()).hexdigest()


def _lockout_failures(username: str) -> int:
    """Consecutive failures for this username. Fail-open on cache errors."""
    try:
        from django.core.cache import cache

        return int(cache.get(_lockout_key(username)) or 0)
    except Exception:  # noqa: BLE001 — same fail-open contract as _take_token
        return 0


def _record_login_failure(sender, credentials, request=None, **kwargs):
    """user_login_failed receiver: bump the per-username counter (sliding window)."""
    username = (credentials or {}).get("username", "")
    if not username:
        return
    seconds = getattr(settings, "SCHED_LOCKOUT_SECONDS", 900)
    try:
        from django.core.cache import cache

        key = _lockout_key(username)
        cache.set(key, int(cache.get(key) or 0) + 1, seconds)
    except Exception:  # noqa: BLE001 — fail open, never break login on cache outage
        pass


def _clear_login_failures(sender, user, request=None, **kwargs):
    """user_logged_in receiver: success resets the counter."""
    try:
        from django.core.cache import cache

        cache.delete(_lockout_key(user.get_username()))
    except Exception:  # noqa: BLE001 — fail open
        pass


from django.contrib.auth.signals import (  # noqa: E402 — receivers wire at import; this module loads as middleware
    user_logged_in,
    user_login_failed,
)

user_login_failed.connect(_record_login_failure, dispatch_uid="sched-lockout-fail")
user_logged_in.connect(_clear_login_failures, dispatch_uid="sched-lockout-clear")

from scheduler import logfields  # noqa: E402 — the request-id seam lives beside the audit ctx

# One structured line per request. Every handler in config/settings.py LOGGING
# carries `logfields.RequestIdFilter`, so each line is correlated by request_id.
_access_log = logging.getLogger("scheduler.access")


class SecurityMiddleware:
    """Request-scoped audit context + login/role gate + login throttle + per-account lockout."""

    # Never access-gated: static, Django admin (has its own auth), auth pages,
    # published-read API (P49: token auth, not the session gate),
    # signed ICS subscriptions (P51: token auth, calendar apps can't log in).
    # NOTE (P69): /healthz/ + /readyz/ are exempt — orchestrators probe
    # anonymously with no session cookie, so a gated probe 302s and reads as
    # failure (healthy pods get restarted/delisted). Bodies carry only
    # ok/degraded + service name, no sensitive data. Everything else falls
    # under SCHED_REQUIRE_LOGIN.
    EXEMPT_PREFIXES = ("/static/", "/admin/", "/accounts/", "/api/", "/my/ics/", "/room/ics/", "/widget/", "/share/",
                       "/healthz/", "/readyz/")

    # 4.10 read-only mode: these stay writable so ops can log in and probes keep
    # answering while every other unsafe method is refused with 503.
    READONLY_LOGIN_PATH = "/accounts/login/"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        started = time.perf_counter()
        actor = request.user.username if request.user.is_authenticated else "anonymous"
        # Request id first, so a 401/403/429 from the guard is correlated too.
        with logfields.request_scope(logfields.inbound_request_id(request.headers)) as rid:
            token: Token = _audit_ctx.set((actor, client_ip(request)))
            try:
                blocked = self._readonly_guard(request)
                if blocked is None:
                    blocked = self._guard(request)
                response = blocked if blocked is not None else self.get_response(request)
                response[logfields.REQUEST_ID_HEADER] = rid
                self._log_access(request, response, started)
                return response
            finally:
                _audit_ctx.reset(token)

    # -- read-only mode (4.10) ------------------------------------------------
    def _readonly_guard(self, request):
        """SCHED_READ_ONLY: refuse unsafe methods with 503, whatever the role.

        Health probes, login (so staff can reach the box) and every GET stay up —
        exports and dashboards keep working; only writes die. Checked before the
        role gate: read-only means read-only for admins too.
        """
        if not getattr(settings, "SCHED_READ_ONLY", False):
            return None
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None
        # Only the login POST is exempt. Exempting the whole /accounts/ prefix
        # also left logout (and any future password mutation route) writable,
        # contradicting the "all unsafe methods" maintenance guarantee.
        if request.path_info == self.READONLY_LOGIN_PATH:
            return None
        body = "503 — service is in read-only maintenance mode; writes are temporarily disabled."
        if request.path_info.startswith("/api/"):
            return JsonResponse({"detail": body}, status=503)
        if request.headers.get("HX-Request") == "true":
            response = HttpResponse(body, status=503)
            response["HX-Refresh"] = "true"
            return response
        return HttpResponse(body, status=503)

    # -- access log -----------------------------------------------------------
    def _log_access(self, request, response, started: float) -> None:
        """One JSON line per request: method/path/status/duration_ms/actor/ip.

        Field values only — no cookies, no headers, no tokens, no bodies. The
        IP is whatever `client_ip()` computed, which since fix #40 ignores
        X-Forwarded-For / X-Real-IP unless `REMOTE_ADDR` is a configured
        `SCHED_TRUSTED_PROXIES` peer. Actor/IP come from `event()`, i.e. from
        the audit context, so the log line and the audit row always agree.
        Swallowed on failure: a logging error must never turn a served request
        into a 500.
        """
        try:
            _access_log.info(
                "http.access",
                extra=logfields.event(
                    "access",
                    "http",
                    extra={
                        "method": request.method,
                        "path": request.path[:200],
                        "status": response.status_code,
                        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                    },
                ),
            )
        except Exception:  # noqa: BLE001 — observability is best-effort, never fatal
            pass

    # -- guard ---------------------------------------------------------------
    def _guard(self, request):
        # Throttle first: a brute-force against /accounts/login/ is blocked
        # even before CSRF processing (middleware "before" phase).
        if request.method == "POST" and request.path_info == reverse("login"):
            allowed, retry_after = _take_token(f"login-throttle:{client_ip(request)}")
            if not allowed:
                response = JsonResponse(
                    {"detail": "Rate limit exceeded. Try again later."}, status=429
                )
                response["Retry-After"] = str(retry_after)
                return response
            # P48 lockout: N consecutive failures for this username -> 429.
            # Retry-After is the full window (remaining TTL isn't portable
            # across cache backends); the counter itself expires correctly.
            attempts = getattr(settings, "SCHED_LOCKOUT_ATTEMPTS", 5)
            seconds = getattr(settings, "SCHED_LOCKOUT_SECONDS", 900)
            if _lockout_failures(request.POST.get("username", "")) >= attempts:
                response = JsonResponse(
                    {"detail": "Account locked after too many failed logins. Try again later."},
                    status=429,
                )
                response["Retry-After"] = str(seconds)
                return response

        if not getattr(settings, "SCHED_REQUIRE_LOGIN", False):
            return None
        # First-run setup (P40 A0 unblock): the wizard is reachable without
        # login ONLY while no superuser exists (fresh DB). Once an admin
        # exists the wizard redirects to login itself, so this grants nothing.
        if request.path_info == reverse("ui:setup_wizard"):
            from django.contrib.auth import get_user_model
            if not get_user_model().objects.filter(is_superuser=True).exists():
                return None
        if request.path_info.startswith(self.EXEMPT_PREFIXES):
            return None

        if request.method in ("GET", "HEAD", "OPTIONS"):
            if not request.user.is_authenticated:
                return _unauthenticated_response(request)
            return None

        # Unsafe method: authenticated AND write role required.
        if not request.user.is_authenticated:
            return _unauthenticated_response(request)
        # These POSTs change only the caller's account/inbox or an authorized
        # request thread. The views enforce ownership; timetable writes still
        # require a write role below. Match route names, never URL prefixes.
        if request.method == "POST":
            from django.urls import Resolver404, resolve

            try:
                match = resolve(request.path_info)
            except Resolver404:
                match = None
            # `ui:request_create` belongs here: the domain rule is that a teacher
            # edits nothing but files an in-app change request, and the view
            # already pins the request to the caller's own name
            # (`services.resolve_request_teacher`). Without this entry the
            # teacher form was a 403 in production.
            if match and match.view_name in ("ui:notifications", "ui:inbox", "ui:request_thread",
                                            "ui:request_create",
                                            "ui:swap_request", "ui:swap_consent",
                                            "ui:student_link_request", "ui:settings_profile"):
                return None
        if role_of(request.user) not in WRITE_ROLES:
            return _forbidden_response(request)
        return None

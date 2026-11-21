"""Outbound URL policy — the one gate between a user-supplied URL and the network.

Why this exists: a BYOK `base_url` is attacker-controlled text stored on a row
(`scheduler.models_llm.LLMCredential`). Without a check here, any authenticated
user who can save a key can make the server issue outbound HTTP requests to
arbitrary internal addresses — cloud instance metadata, private services, the
loopback interface. That is SSRF (CWE-918), and at the metadata path it is a
*credential-read* primitive, not just a reachability one.

`validate_url()` is allow-by-exception on a short, explicit deny list rather
than an `is_global()` allow-list, so the block list stays readable and
auditable in one place instead of spread across stdlib flag semantics.

Pure stdlib (`ipaddress`, `socket`, `urllib.parse`) and zero Django imports:
`ai/` stays Django-free so it remains unit-testable with no settings module.

KNOWN LIMITATION — DNS rebinding (TOCTOU). This is a resolve-then-connect check.
`socket.getaddrinfo()` answers the policy question, then `urllib` resolves again
when it opens the socket. Between those two lookups a hostile authoritative
server can answer `93.184.216.34` and then `127.0.0.1`. No amount of checking
here closes that window, and pretending otherwise would be a false claim in a
security control. The production fix is to pin the vetted address at connect
time — connect to the validated IP while verifying the TLS SNI/certificate
against the original hostname (a custom `http.client.HTTPConnection`, or a
dedicated egress proxy that applies this same policy on its side). Until then
this control raises the cost of the attack; it does not abolish it.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlsplit, urlunsplit

__all__ = ["UrlNotAllowed", "is_loopback_url", "validate_url"]

DEFAULT_PORTS = {"https": 443, "http": 80}

# Blocked ranges. Every entry is checked against *each* address a hostname
# resolves to; one bad answer rejects the whole URL.
BLOCKED_NETWORKS = (
    # --- IPv4 ---
    ipaddress.ip_network("0.0.0.0/8"),          # "this host on this network"
    ipaddress.ip_network("10.0.0.0/8"),         # RFC 1918 private
    ipaddress.ip_network("100.64.0.0/10"),      # RFC 6598 CGNAT (stdlib does not flag this)
    ipaddress.ip_network("127.0.0.0/8"),        # loopback
    ipaddress.ip_network("169.254.0.0/16"),     # link-local (incl. metadata)
    ipaddress.ip_network("172.16.0.0/12"),      # RFC 1918 private
    ipaddress.ip_network("192.0.0.0/24"),       # IETF protocol assignments
    ipaddress.ip_network("192.0.2.0/24"),       # TEST-NET-1
    ipaddress.ip_network("192.168.0.0/16"),     # RFC 1918 private
    ipaddress.ip_network("198.18.0.0/15"),      # benchmarking
    ipaddress.ip_network("198.51.100.0/24"),    # TEST-NET-2
    ipaddress.ip_network("203.0.113.0/24"),     # TEST-NET-3
    ipaddress.ip_network("224.0.0.0/4"),        # multicast
    ipaddress.ip_network("240.0.0.0/4"),        # reserved (incl. 255.255.255.255)
    # --- IPv6 ---
    ipaddress.ip_network("::/128"),             # unspecified
    ipaddress.ip_network("::1/128"),            # IPv6 loopback
    ipaddress.ip_network("fc00::/7"),           # unique-local
    ipaddress.ip_network("fe80::/10"),          # link-local
    ipaddress.ip_network("ff00::/8"),           # multicast
)

# Literals worth naming even where a range above already covers them, so the
# block list reads as intent and not as an accident of the stdlib's flags.
BLOCKED_LITERALS = frozenset({
    "169.254.169.254",   # AWS / GCP / Azure / Azure Stack / OpenStack IMDS
    "169.254.169.253",   # AWS VPC DNS
    "169.254.169.123",   # AWS time-sync
    "169.254.170.2",     # ECS task metadata
    "100.100.100.200",   # Alibaba Cloud metadata
    "192.0.0.192",       # Oracle Cloud legacy metadata
    "fd00:ec2::254",     # AWS IMDS over IPv6
})

# Property backstop for anything the explicit table misses.
_BLOCKED_FLAGS = (
    "is_loopback",
    "is_private",
    "is_link_local",
    "is_multicast",
    "is_reserved",
    "is_unspecified",
)


class UrlNotAllowed(ValueError):
    """Raised when a user-supplied URL fails the outbound policy."""


def _unwrap(addr):
    """Collapse IPv6 encodings that hide an IPv4 address.

    `::ffff:127.0.0.1` and `2002:7f00:1::` are both ways of writing `127.0.0.1`;
    leaving such addresses intact would be a bypass.
    """
    mapped = getattr(addr, "ipv4_mapped", None)
    if mapped is not None:
        return mapped
    sixtofour = getattr(addr, "sixtofour", None)
    if sixtofour is not None:
        return sixtofour
    return addr


def _blocked_reason(addr):
    """Return why `addr` is not an allowed destination, or None if it is fine."""
    original, addr = addr, _unwrap(addr)
    text = str(addr)
    if text in BLOCKED_LITERALS or str(original) in BLOCKED_LITERALS:
        return f"{text} is a blocked literal (metadata/internal endpoint)"
    for net in BLOCKED_NETWORKS:
        if addr.version == net.version and addr in net:
            return f"{text} is in blocked range {net}"
    for flag in _BLOCKED_FLAGS:
        if getattr(addr, flag, False):
            return f"{text} is blocked ({flag})"
    return None


def _resolve(host, port):
    """Every address `host` resolves to. Raises UrlNotAllowed if DNS fails."""
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError, OSError) as e:
        raise UrlNotAllowed(f"cannot resolve host {host!r}: {e}") from e
    addresses = []
    for info in infos or ():
        sockaddr = info[4]
        if sockaddr:
            addresses.append(sockaddr[0].split("%", 1)[0])  # drop IPv6 scope id
    if not addresses:
        raise UrlNotAllowed(f"host {host!r} resolved to no addresses")
    return addresses


def validate_url(url: str, *, allow_http: bool = False) -> str:
    """Return the normalized URL, or raise UrlNotAllowed.

    allow_http=False (the default, and what the app should use) permits https on
    port 443 only. allow_http=True additionally permits http on port 80 — for a
    trusted on-prem gateway behind a TLS terminator, never for BYOK input.
    """
    if not isinstance(url, str):
        raise UrlNotAllowed(f"expected a string URL, got {type(url).__name__}")

    raw = url.strip()
    if not raw:
        raise UrlNotAllowed("URL is empty")

    try:
        parts = urlsplit(raw)
    except ValueError as e:
        raise UrlNotAllowed(f"URL is not parseable: {e}") from e

    scheme = (parts.scheme or "").lower()
    if scheme not in DEFAULT_PORTS:
        raise UrlNotAllowed(f"scheme {scheme or '(none)'!r} is not allowed (https only)")
    if scheme == "http" and not allow_http:
        raise UrlNotAllowed("plain http is not allowed (use https)")

    # urllib splits the netloc with rpartition('@'), so an '@' anywhere in it is
    # either a credential or a parser trick. Either way: refuse.
    if "@" in parts.netloc:
        raise UrlNotAllowed("URLs with embedded credentials (user:pass@host) are not allowed")

    host = parts.hostname
    if not host:
        raise UrlNotAllowed("URL has no host")
    host = host.lower()

    try:
        port = parts.port
    except ValueError as e:
        raise UrlNotAllowed(f"URL has an invalid port: {e}") from e
    allowed_ports = {443, 80} if allow_http else {443}
    if port is not None and port not in allowed_ports:
        raise UrlNotAllowed(f"port {port} is not allowed (only {sorted(allowed_ports)})")

    # An IP literal is judged directly and again via the resolver, so the check
    # holds whether or not the (stubbed or real) resolver echoes it back.
    try:
        literal = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        literal = None
    if literal is not None:
        reason = _blocked_reason(literal)
        if reason:
            raise UrlNotAllowed(f"{host}: {reason}")

    effective_port = port if port is not None else DEFAULT_PORTS[scheme]
    for address in _resolve(host, effective_port):
        try:
            resolved = ipaddress.ip_address(address)
        except ValueError as e:
            raise UrlNotAllowed(f"{host} resolved to unusable address {address!r}: {e}") from e
        reason = _blocked_reason(resolved)
        if reason:
            raise UrlNotAllowed(f"{host} resolves to {address}: {reason}")

    netloc = f"[{host}]" if ":" in host else host
    if port is not None and port != DEFAULT_PORTS[scheme]:
        netloc = f"{netloc}:{port}"
    return urlunsplit((scheme, netloc, parts.path, parts.query, parts.fragment))


def is_loopback_url(url: str) -> bool:
    """True when `url` names this machine only: a loopback IP literal or `localhost`.

    Deliberately literal-only (no DNS): a hostname that merely *resolves* to
    loopback could resolve to something else a moment later, and the one name
    allowed here, `localhost`, is loopback by RFC 6761. This is the narrow
    exception behind `ALLOW_PRIVATE_LLM_BASE_URL`; RFC1918 and the metadata
    address are refused by `validate_url` with or without that setting.
    """
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if (parts.scheme or "").lower() not in ("http", "https"):
        return False
    host = (parts.hostname or "").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False

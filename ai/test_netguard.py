"""Wave 0 #33 — the outbound URL policy and the provider client's use of it.

OFFLINE-SAFE BY CONSTRUCTION: every test that reaches the resolver runs under
the `dns` fixture, which replaces `socket.getaddrinfo` with a static table. No
test here opens a socket, and `test_reject_paths_never_reach_dns` fails loudly if
a reject path ever grows a lookup that escapes the stub.
"""

from __future__ import annotations

import ipaddress
import socket
import urllib.error
import urllib.request

import pytest

from ai import netguard, providers
from ai.netguard import UrlNotAllowed, validate_url
from ai.providers import ProviderConfig, ProviderError, complete

PUBLIC = "93.184.216.34"

# Static resolver answers. `localhost` maps to loopback the way real DNS does, and
# `rebind.example` mixes one public with one loopback answer so the "reject if ANY
# resolved address is bad" rule is genuinely exercised.
FAKE_DNS = {
    "localhost": ("127.0.0.1", "::1"),
    "metadata.internal": ("169.254.169.254",),
    "rebind.example": (PUBLIC, "127.0.0.1"),
    "v6.example": ("2001:4860:4860::8888",),
}


@pytest.fixture
def dns(monkeypatch):
    """Hermetic resolver: no test in this file may touch real DNS."""
    def fake_getaddrinfo(host, port, *args, **kwargs):
        bare = host.split("%", 1)[0]
        try:
            ipaddress.ip_address(bare)
        except ValueError:
            answers = FAKE_DNS.get(bare.lower(), (PUBLIC,))
        else:
            answers = (bare,)
        out = []
        for answer in answers:
            family = socket.AF_INET6 if ":" in answer else socket.AF_INET
            out.append((family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (answer, port or 0)))
        return out

    monkeypatch.setattr(netguard.socket, "getaddrinfo", fake_getaddrinfo)
    return fake_getaddrinfo


def _boom(*args, **kwargs):
    raise AssertionError("real DNS must never be consulted in this test file")


def test_url_not_allowed_is_a_value_error():
    assert issubclass(UrlNotAllowed, ValueError)


def test_rejects_empty_blank_and_non_string(dns):
    for value in ("", "   ", "\t\n"):
        with pytest.raises(UrlNotAllowed):
            validate_url(value)
    with pytest.raises(UrlNotAllowed):
        validate_url(None)


@pytest.mark.parametrize("url", [
    "http://example.com",
    "file:///etc/passwd",
    "ftp://example.com/x",
    "gopher://example.com/x",
    "dict://example.com/x",
    "example.com/x",
    "javascript:alert(1)",
])
def test_rejects_bad_scheme(dns, url):
    with pytest.raises(UrlNotAllowed):
        validate_url(url)


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/x",
    "http://localhost/x",
    "http://[::1]/x",
    "http://169.254.169.254/latest/meta-data/",
    "http://10.0.0.1/",
    "http://192.168.1.1/",
    "http://172.16.0.1/",
])
def test_rejects_loopback_private_and_metadata(dns, url):
    with pytest.raises(UrlNotAllowed):
        validate_url(url, allow_http=True)


@pytest.mark.parametrize("url", [
    "https://127.0.0.1/v1",
    "https://[::1]/v1",
    "https://[fc00::1]/v1",
    "https://[fe80::1]/v1",
    "https://169.254.169.254/latest/meta-data/",
    "https://10.0.0.1/v1",
    "https://192.168.1.1/v1",
    "https://172.16.0.1/v1",
    "https://[::ffff:127.0.0.1]/v1",
    "https://[2002:7f00:1::]/v1",
])
def test_rejects_private_https_too(dns, url):
    """Same ranges over https, so the scheme rule cannot mask the address rule."""
    with pytest.raises(UrlNotAllowed):
        validate_url(url)


def test_rejects_embedded_credentials(dns):
    with pytest.raises(UrlNotAllowed):
        validate_url("https://user:pass@example.com/")
    with pytest.raises(UrlNotAllowed):
        validate_url("https://user@example.com/")


def test_rejects_non_standard_ports(dns):
    for url in ("https://example.com:8443/", "https://example.com:80/", "https://example.com:22/"):
        with pytest.raises(UrlNotAllowed):
            validate_url(url)


def test_rejects_if_any_resolved_address_is_blocked(dns):
    """The rebinding-shaped answer: one public IP plus one loopback IP."""
    with pytest.raises(UrlNotAllowed):
        validate_url("https://rebind.example/v1")


def test_dns_failure_is_rejected(monkeypatch):
    def failing(*args, **kwargs):
        raise socket.gaierror("name does not resolve")

    monkeypatch.setattr(netguard.socket, "getaddrinfo", failing)
    with pytest.raises(UrlNotAllowed):
        validate_url("https://api.openai.com/v1")


def test_reject_paths_never_reach_dns(monkeypatch):
    """Scheme/credential/port rejections must short-circuit before any lookup."""
    monkeypatch.setattr(netguard.socket, "getaddrinfo", _boom)
    for url in ("http://example.com", "file:///etc/passwd", "https://user:pass@example.com/",
                "https://example.com:8443/", ""):
        with pytest.raises(UrlNotAllowed):
            validate_url(url)


def test_accepts_public_https(dns):
    assert validate_url("https://api.openai.com/v1") == "https://api.openai.com/v1"
    assert validate_url("https://api.anthropic.com") == "https://api.anthropic.com"
    assert validate_url("https://v6.example/v1") == "https://v6.example/v1"


def test_accepts_http_only_when_allowed(dns):
    with pytest.raises(UrlNotAllowed):
        validate_url("http://example.com")
    assert validate_url("http://example.com:80/v1", allow_http=True) == "http://example.com/v1"


def test_normalises_scheme_host_and_default_port(dns):
    assert validate_url("HTTPS://API.OpenAI.com:443/v1") == "https://api.openai.com/v1"
    assert validate_url("  https://api.openai.com/v1  ") == "https://api.openai.com/v1"


# --- provider client wiring ---------------------------------------------------

class _FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def read(self, amt=-1):
        return self._body if amt is None or amt < 0 else self._body[:amt]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeOpener:
    def __init__(self, body=b'{"choices": [{"message": {"content": "ok"}}]}', exc=None):
        self.body, self.exc, self.calls = body, exc, []

    def open(self, req, timeout=None):
        self.calls.append((req.full_url, timeout))
        if self.exc is not None:
            raise self.exc
        return _FakeResponse(self.body)


def _cfg(base_url):
    return ProviderConfig(provider="custom", model="m", api_key="k", base_url=base_url)


def test_complete_blocks_ssrf_before_opening_the_socket(dns, monkeypatch):
    opener = _FakeOpener()
    monkeypatch.setattr(providers, "_OPENER", opener)
    for base in ("https://127.0.0.1/v1", "https://169.254.169.254/v1",
                 "https://user:pass@example.com/v1", "https://example.com:8443/v1"):
        with pytest.raises(ProviderError, match="blocked outbound URL"):
            complete(_cfg(base), "s", "u")
    assert opener.calls == [], "no socket may be opened for a blocked base_url"


def test_ping_blocks_ssrf_too(dns, monkeypatch):
    opener = _FakeOpener()
    monkeypatch.setattr(providers, "_OPENER", opener)
    with pytest.raises(ProviderError, match="blocked outbound URL"):
        providers.ping(_cfg("https://10.0.0.1/v1"))
    assert opener.calls == []


def test_allowed_endpoint_still_works_and_uses_the_cap_and_timeout(dns, monkeypatch):
    opener = _FakeOpener()
    monkeypatch.setattr(providers, "_OPENER", opener)
    assert complete(_cfg("https://api.openai.com/v1"), "s", "u") == "ok"
    url, timeout = opener.calls[0]
    assert url == "https://api.openai.com/v1/chat/completions"
    assert providers.TIMEOUT_S == 20 and timeout == providers.TIMEOUT_S
    assert providers.TIMEOUT_S < 30, "must stay under gunicorn's 30s worker timeout"
    assert providers.MAX_RESPONSE_BYTES <= 8 * 1024 * 1024


def test_oversized_response_is_refused(dns, monkeypatch):
    hostile = b'{"choices": [' + b"x" * (providers.MAX_RESPONSE_BYTES + 10)
    monkeypatch.setattr(providers, "_OPENER", _FakeOpener(body=hostile))
    with pytest.raises(ProviderError, match="cap"):
        complete(_cfg("https://api.openai.com/v1"), "s", "u")


def test_redirects_are_refused_not_followed():
    with pytest.raises(urllib.error.HTTPError):
        providers._NoRedirect().redirect_request(
            None, None, 302, "Found", {}, "http://169.254.169.254/latest/meta-data/"
        )


def test_opener_carries_no_default_redirect_handler():
    installed = [type(handler) for handler in providers._OPENER.handlers]
    assert urllib.request.HTTPRedirectHandler not in installed
    assert providers._NoRedirect in installed

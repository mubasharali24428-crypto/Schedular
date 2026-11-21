"""Provider streaming: SSE decoding, cancellation, and the outbound policy.

Offline-safe: the `dns` fixture replaces `socket.getaddrinfo` and every opener is
a fake, so no test here opens a socket or follows a redirect.
"""
from __future__ import annotations

import ipaddress
import json
import socket

import pytest

from ai import netguard, providers
from ai.providers import ProviderConfig, ProviderError

PUBLIC = "93.184.216.34"
FAKE_DNS = {
    "localhost": ("127.0.0.1", "::1"),
    "metadata.internal": ("169.254.169.254",),
}


@pytest.fixture
def dns(monkeypatch):
    def fake_getaddrinfo(host, port, *args, **kwargs):
        bare = host.split("%", 1)[0]
        try:
            ipaddress.ip_address(bare)
        except ValueError:
            answers = FAKE_DNS.get(bare.lower(), (PUBLIC,))
        else:
            answers = (bare,)
        return [
            (socket.AF_INET6 if ":" in answer else socket.AF_INET,
             socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (answer, port or 0))
            for answer in answers
        ]

    monkeypatch.setattr(netguard.socket, "getaddrinfo", fake_getaddrinfo)


class _FakeResponse:
    def __init__(self, lines):
        self.lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        return iter(self.lines)


class _FakeOpener:
    def __init__(self, lines=None, exc=None):
        self.lines = lines or []
        self.exc = exc
        self.calls = []

    def open(self, req, timeout=None):
        self.calls.append({
            "url": req.full_url,
            "timeout": timeout,
            "payload": json.loads(req.data.decode()),
        })
        if self.exc is not None:
            raise self.exc
        return _FakeResponse(self.lines)


def _cfg(provider="openai", base_url=None):
    return ProviderConfig(provider=provider, model="m", api_key="k",
                          base_url=base_url or "")


def _openai_lines(*deltas, done=True):
    lines = []
    for text in deltas:
        lines.append(("data: " + json.dumps(
            {"choices": [{"delta": {"content": text}}]}) + "\n").encode())
        lines.append(b"\n")
    if done:
        lines.append(b"data: [DONE]\n")
        lines.append(b"\n")
    return lines


def test_openai_stream_yields_deltas_and_asks_for_streaming(dns, monkeypatch):
    opener = _FakeOpener(_openai_lines("Hel", "lo"))
    monkeypatch.setattr(providers, "_OPENER", opener)

    chunks = list(providers.stream_complete(_cfg(), "system", "user"))

    assert chunks == ["Hel", "lo"]
    call = opener.calls[0]
    assert call["url"] == "https://api.openai.com/v1/chat/completions"
    assert call["timeout"] == providers.STREAM_TIMEOUT_S
    assert call["payload"]["stream"] is True
    assert call["payload"]["model"] == "m"
    assert providers.STREAM_TIMEOUT_S > providers.TIMEOUT_S


def test_anthropic_stream_yields_text_deltas(dns, monkeypatch):
    lines = [
        b"event: content_block_delta\n",
        ('data: ' + json.dumps({"type": "content_block_delta",
                                "delta": {"type": "text_delta", "text": "Hi"}}) + "\n").encode(),
        b"\n",
        b"event: content_block_delta\n",
        ('data: ' + json.dumps({"type": "content_block_delta",
                                "delta": {"type": "text_delta", "text": " there"}}) + "\n").encode(),
        b"\n",
        b"event: message_stop\n",
        b'data: {"type": "message_stop"}\n',
        b"\n",
    ]
    opener = _FakeOpener(lines)
    monkeypatch.setattr(providers, "_OPENER", opener)

    chunks = list(providers.stream_complete(_cfg("anthropic"), "s", "u"))

    assert chunks == ["Hi", " there"]
    assert opener.calls[0]["url"] == "https://api.anthropic.com/v1/messages"
    assert opener.calls[0]["payload"]["stream"] is True


def test_gemini_stream_uses_alt_sse_and_yields_parts(dns, monkeypatch):
    lines = [
        ('data: ' + json.dumps({
            "candidates": [{"content": {"parts": [{"text": "A"}, {"text": "B"}]}}]}) + "\n").encode(),
        b"\n",
    ]
    opener = _FakeOpener(lines)
    monkeypatch.setattr(providers, "_OPENER", opener)

    chunks = list(providers.stream_complete(_cfg("gemini"), "s", "u"))

    assert chunks == ["A", "B"]
    url = opener.calls[0]["url"]
    assert url.endswith("/v1beta/models/m:streamGenerateContent?alt=sse")
    assert "stream" not in opener.calls[0]["payload"]


def test_cancellation_stops_before_the_next_yield(dns, monkeypatch):
    opener = _FakeOpener(_openai_lines("one", "two", "three"))
    monkeypatch.setattr(providers, "_OPENER", opener)
    seen = []

    def cancel():
        return bool(seen)

    for chunk in providers.stream_complete(_cfg(), "s", "u", cancel=cancel):
        seen.append(chunk)

    assert seen == ["one"], "no delta may be produced after cancel() flips"


def test_blocked_url_is_refused_before_opening(dns, monkeypatch):
    opener = _FakeOpener(_openai_lines("never"))
    monkeypatch.setattr(providers, "_OPENER", opener)

    for base in ("https://127.0.0.1/v1", "https://169.254.169.254/v1",
                 "https://metadata.internal/v1", "https://example.com:8443/v1"):
        with pytest.raises(ProviderError, match="blocked outbound URL"):
            list(providers.stream_complete(_cfg(base_url=base), "s", "u"))
    assert opener.calls == []


def test_provider_error_event_is_raised(dns, monkeypatch):
    lines = [b'data: {"error": {"message": "quota exceeded"}}\n', b"\n"]
    monkeypatch.setattr(providers, "_OPENER", _FakeOpener(lines))

    with pytest.raises(ProviderError, match="quota exceeded"):
        list(providers.stream_complete(_cfg(), "s", "u"))


def test_missing_key_fails_before_any_request(dns, monkeypatch):
    opener = _FakeOpener(_openai_lines("never"))
    monkeypatch.setattr(providers, "_OPENER", opener)
    cfg = ProviderConfig(provider="openai", model="m", api_key="", base_url="")

    with pytest.raises(ProviderError, match="no API key"):
        list(providers.stream_complete(cfg, "s", "u"))
    assert opener.calls == []


def test_stream_event_cap_is_enforced(dns, monkeypatch):
    opener = _FakeOpener(_openai_lines("a", "b", "c"))
    monkeypatch.setattr(providers, "_OPENER", opener)
    monkeypatch.setattr(providers, "MAX_STREAM_EVENTS", 1)

    with pytest.raises(ProviderError, match="event cap"):
        list(providers.stream_complete(_cfg(), "s", "u"))

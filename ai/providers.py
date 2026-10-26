"""BYOK provider client — one interface over public OpenAI/Anthropic/Gemini APIs.

OUTBOUND POLICY: `base_url` must be a public https endpoint on port 443. Every
OpenAI-compatible host that qualifies (OpenAI, Groq, Together, OpenRouter, a
hosted gateway...) works via `openai`/`custom`; native APIs via
`anthropic`/`gemini`.

Self-hosted local servers are REFUSED BY DESIGN, not misconfiguration: Ollama
(`http://localhost:11434/v1`), LM Studio and vLLM all listen on the app host's
own loopback, which `ai/netguard.validate_url()` refuses on every request —
along with RFC1918 private space, link-local, and the cloud metadata address
169.254.169.254. Permitting them would hand any authenticated user who can save
a key an SSRF primitive against this server's own network, and at the metadata
path a credential-read one (CWE-918). An operator who really runs a local model
opts into LOOPBACK ONLY via the `ALLOW_PRIVATE_LLM_BASE_URL` setting
(`config/settings.py`, default off); RFC1918 and metadata stay refused either
way. Do not "fix" a refused localhost endpoint by weakening the guard.

Tools-only invariant is unchanged: this returns model text; it never writes
the timetable. Stdlib only — no new pip deps (AGENTS.md locked stack).

Every URL that reaches the socket therefore passes
`ai.netguard.validate_url()` first; redirects are refused rather than followed,
the body is read under a cap, and the timeout sits below gunicorn's worker
timeout.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

from ai.netguard import UrlNotAllowed, is_loopback_url, validate_url

DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com",
    "gemini": "https://generativelanguage.googleapis.com",
    "custom": "",
}

MAX_TOKENS = 4096

# Must stay strictly below gunicorn's default 30s worker timeout: a client
# timeout at or above the worker timeout gets the worker SIGKILLed mid-request
# instead of raising cleanly, so a hung upstream turns into a 502 + worker churn.
TIMEOUT_S = 20

# A chat completion is kilobytes; 4 MB is generous headroom and still bounds the
# memory a hostile (or misconfigured) endpoint can make this worker allocate.
MAX_RESPONSE_BYTES = 4 * 1024 * 1024

# A stream can legitimately pause longer than the one-shot budget, but it still
# needs a ceiling. 60s stays below the production gunicorn timeout (120s).
STREAM_TIMEOUT_S = 60
#: Defensive cap on decoded chunks from one stream.
MAX_STREAM_EVENTS = 200_000


@dataclass
class ProviderConfig:
    provider: str  # openai | anthropic | gemini | custom
    model: str
    api_key: str
    base_url: str = ""

    def resolved_base_url(self) -> str:
        return (self.base_url or DEFAULT_BASE_URLS.get(self.provider, "")).rstrip("/")


class ProviderError(Exception):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects instead of following them.

    urllib follows 301/302/303/307 by default, so a permitted external host can
    bounce us to `http://169.254.169.254/` after validation has already passed —
    the classic redirect-based SSRF bypass. Raising here aborts the open() and is
    caught as ProviderError below.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            newurl, code, f"redirect to {newurl} refused by outbound policy", headers, fp
        )


# Passing a HTTPRedirectHandler subclass makes build_opener drop the default one,
# so redirects are refused rather than followed.
_OPENER = urllib.request.build_opener(_NoRedirect)


#: Deny by default. The Django layer injects the settings-backed check through
#: `set_private_base_url_policy()` (scheduler/apps.py::ready), so this module
#: stays importable without Django (tests_e2e/test_import_boundaries.py).
_PRIVATE_BASE_URL_ALLOWED = lambda: False  # noqa: E731 — a value, not a def


def set_private_base_url_policy(check) -> None:
    """Install the operator's loopback opt-in (`ALLOW_PRIVATE_LLM_BASE_URL`)."""
    global _PRIVATE_BASE_URL_ALLOWED
    _PRIVATE_BASE_URL_ALLOWED = check


def _loopback_allowed(url: str) -> bool:
    """The operator's narrow loopback opt-in.

    `checked_base_url` already honours this when a key is saved; without the same
    check here the setting only moved the failure from the form to the first
    request — the flag was inert. Only a literal loopback URL passes, and only
    when the setting is on: RFC1918, link-local and the metadata address still
    go through `validate_url`.
    """
    return bool(_PRIVATE_BASE_URL_ALLOWED()) and is_loopback_url(url)


def _request(url: str, headers: dict, payload: dict) -> urllib.request.Request:
    try:
        if not _loopback_allowed(url):
            url = validate_url(url)
    except UrlNotAllowed as e:
        raise ProviderError(f"blocked outbound URL: {e}") from e
    return urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"content-type": "application/json", **headers},
        method="POST",
    )


def _post(url: str, headers: dict, payload: dict) -> dict:
    req = _request(url, headers, payload)
    try:
        with _OPENER.open(req, timeout=TIMEOUT_S) as resp:
            body = resp.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as e:
        detail = e.read(512).decode(errors="replace")[:300]
        raise ProviderError(f"HTTP {e.code}: {detail}") from e
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        raise ProviderError(str(e)) from e
    if len(body) > MAX_RESPONSE_BYTES:
        raise ProviderError(f"response exceeded the {MAX_RESPONSE_BYTES} byte cap")
    try:
        return json.loads(body.decode())
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ProviderError(f"unparseable response: {e}") from e


def _openai_request(cfg: ProviderConfig, system: str, user: str, reasoning: bool,
                    stream: bool = False):
    payload = {
        "model": cfg.model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "max_tokens": MAX_TOKENS,
    }
    if reasoning:
        payload["reasoning"] = {"effort": "high"}
    if stream:
        payload["stream"] = True
    return (f"{cfg.resolved_base_url()}/chat/completions",
            {"authorization": f"Bearer {cfg.api_key}"}, payload)


def _anthropic_request(cfg: ProviderConfig, system: str, user: str, reasoning: bool,
                       stream: bool = False):
    payload = {
        "model": cfg.model,
        "max_tokens": MAX_TOKENS,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    if reasoning:
        payload["thinking"] = {"type": "enabled", "budget_tokens": 10000}
        payload["temperature"] = 1
    if stream:
        payload["stream"] = True
    return (f"{cfg.resolved_base_url()}/v1/messages",
            {"x-api-key": cfg.api_key, "anthropic-version": "2023-06-01"}, payload)


def _gemini_request(cfg: ProviderConfig, system: str, user: str, reasoning: bool,
                    stream: bool = False):
    payload = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"maxOutputTokens": MAX_TOKENS},
    }
    if reasoning:
        payload["generationConfig"]["thinkingConfig"] = {"thinkingBudget": -1}
    method = "streamGenerateContent?alt=sse" if stream else "generateContent"
    return (f"{cfg.resolved_base_url()}/v1beta/models/{cfg.model}:{method}",
            {"x-goog-api-key": cfg.api_key}, payload)


def _openai_compatible(cfg: ProviderConfig, system: str, user: str, reasoning: bool) -> str:
    url, headers, payload = _openai_request(cfg, system, user, reasoning)
    data = _post(url, headers, payload)
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError) as e:
        raise ProviderError(f"unexpected response shape: {str(data)[:200]}") from e


def _anthropic(cfg: ProviderConfig, system: str, user: str, reasoning: bool) -> str:
    url, headers, payload = _anthropic_request(cfg, system, user, reasoning)
    data = _post(url, headers, payload)
    try:
        return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
    except (KeyError, TypeError) as e:
        raise ProviderError(f"unexpected response shape: {str(data)[:200]}") from e


def _gemini(cfg: ProviderConfig, system: str, user: str, reasoning: bool) -> str:
    url, headers, payload = _gemini_request(cfg, system, user, reasoning)
    data = _post(url, headers, payload)
    try:
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError) as e:
        raise ProviderError(f"unexpected response shape: {str(data)[:200]}") from e


def _sse_events(resp):
    """Yield ``(event, data)`` pairs from an SSE response, bounded in size/count.

    Handles both bytes and text line iterators; comment/heartbeat lines are
    ignored. A malformed data line is the decoder's problem, not the parser's.
    """
    event = ""
    data_lines: list[str] = []
    total = 0
    count = 0
    for raw in resp:
        line = raw if isinstance(raw, str) else raw.decode("utf-8", errors="replace")
        line = line.rstrip("\r\n")
        total += len(line)
        if total > MAX_RESPONSE_BYTES:
            raise ProviderError(f"stream exceeded the {MAX_RESPONSE_BYTES} byte cap")
        if not line:
            if data_lines:
                count += 1
                if count > MAX_STREAM_EVENTS:
                    raise ProviderError("stream exceeded the event cap")
                yield event or "message", "\n".join(data_lines)
            event, data_lines = "", []
        elif line.startswith(":"):
            continue
        elif line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    if data_lines:
        yield event or "message", "\n".join(data_lines)


def _json_event(data: str):
    try:
        value = json.loads(data)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def _decode_openai_stream(resp):
    for _event, data in _sse_events(resp):
        data = data.strip()
        if data == "[DONE]":
            return
        payload = _json_event(data)
        if payload is None:
            continue
        if payload.get("error"):
            raise ProviderError(str(payload["error"])[:300])
        try:
            delta = payload["choices"][0].get("delta", {}).get("content")
        except (KeyError, IndexError, AttributeError):
            continue
        if delta:
            yield delta


def _decode_anthropic_stream(resp):
    for event, data in _sse_events(resp):
        payload = _json_event(data)
        if payload is None:
            continue
        kind = payload.get("type") or event
        if kind == "content_block_delta":
            text = (payload.get("delta") or {}).get("text")
            if text:
                yield text
        elif kind == "error":
            raise ProviderError(str(payload.get("error") or payload)[:300])
        elif kind == "message_stop":
            return


def _decode_gemini_stream(resp):
    for _event, data in _sse_events(resp):
        if data.strip() == "[DONE]":
            return
        payload = _json_event(data)
        if payload is None:
            continue
        if payload.get("error"):
            raise ProviderError(str(payload["error"])[:300])
        for candidate in payload.get("candidates") or []:
            parts = ((candidate or {}).get("content") or {}).get("parts") or []
            for part in parts:
                text = (part or {}).get("text")
                if text:
                    yield text


def stream_complete(cfg: ProviderConfig, system: str, user: str, reasoning: bool = False,
                    cancel=None):
    """Yield response text deltas. ``cancel`` is polled before every yield.

    Same outbound policy, no-redirect opener, caps and error contract as
    ``complete``. Client disconnects and the explicit Stop button both end the
    iteration; the caller decides whether to persist the partial answer.
    """
    if not cfg.api_key:
        raise ProviderError("no API key configured")
    if not cfg.model:
        raise ProviderError("no model configured")
    if cfg.provider == "anthropic":
        url, headers, payload = _anthropic_request(cfg, system, user, reasoning, stream=True)
        decoder = _decode_anthropic_stream
    elif cfg.provider == "gemini":
        url, headers, payload = _gemini_request(cfg, system, user, reasoning, stream=True)
        decoder = _decode_gemini_stream
    else:
        url, headers, payload = _openai_request(cfg, system, user, reasoning, stream=True)
        decoder = _decode_openai_stream

    req = _request(url, headers, payload)
    try:
        resp = _OPENER.open(req, timeout=STREAM_TIMEOUT_S)
    except urllib.error.HTTPError as e:
        detail = e.read(512).decode(errors="replace")[:300]
        raise ProviderError(f"HTTP {e.code}: {detail}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise ProviderError(str(e)) from e

    try:
        with resp:
            for chunk in decoder(resp):
                if cancel is not None and cancel():
                    return
                yield chunk
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ProviderError(str(e)) from e


def complete(cfg: ProviderConfig, system: str, user: str, reasoning: bool = False) -> str:
    """One-shot completion; raises ProviderError on any failure (fail visibly)."""
    if not cfg.api_key:
        raise ProviderError("no API key configured")
    if not cfg.model:
        raise ProviderError("no model configured")
    if cfg.provider == "anthropic":
        return _anthropic(cfg, system, user, reasoning)
    if cfg.provider == "gemini":
        return _gemini(cfg, system, user, reasoning)
    return _openai_compatible(cfg, system, user, reasoning)


def ping(cfg: ProviderConfig) -> str:
    """Cheapest possible check that key+base_url+model work."""
    return complete(cfg, "Reply with the single word: ok", "ping", reasoning=False)

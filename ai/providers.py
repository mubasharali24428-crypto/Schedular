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

from ai.netguard import UrlNotAllowed, validate_url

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


def _post(url: str, headers: dict, payload: dict) -> dict:
    try:
        url = validate_url(url)
    except UrlNotAllowed as e:
        raise ProviderError(f"blocked outbound URL: {e}") from e
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"content-type": "application/json", **headers},
        method="POST",
    )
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


def _openai_compatible(cfg: ProviderConfig, system: str, user: str, reasoning: bool) -> str:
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
    data = _post(
        f"{cfg.resolved_base_url()}/chat/completions",
        {"authorization": f"Bearer {cfg.api_key}"},
        payload,
    )
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError) as e:
        raise ProviderError(f"unexpected response shape: {str(data)[:200]}") from e


def _anthropic(cfg: ProviderConfig, system: str, user: str, reasoning: bool) -> str:
    payload = {
        "model": cfg.model,
        "max_tokens": MAX_TOKENS,
        "system": system,
        "messages": [{"role": "user", "content": user}],
    }
    if reasoning:
        payload["thinking"] = {"type": "enabled", "budget_tokens": 10000}
        payload["temperature"] = 1
    data = _post(
        f"{cfg.resolved_base_url()}/v1/messages",
        {"x-api-key": cfg.api_key, "anthropic-version": "2023-06-01"},
        payload,
    )
    try:
        return "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
    except (KeyError, TypeError) as e:
        raise ProviderError(f"unexpected response shape: {str(data)[:200]}") from e


def _gemini(cfg: ProviderConfig, system: str, user: str, reasoning: bool) -> str:
    payload = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"maxOutputTokens": MAX_TOKENS},
    }
    if reasoning:
        payload["generationConfig"]["thinkingConfig"] = {"thinkingBudget": -1}
    data = _post(
        f"{cfg.resolved_base_url()}/v1beta/models/{cfg.model}:generateContent",
        {"x-goog-api-key": cfg.api_key},
        payload,
    )
    try:
        return data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError) as e:
        raise ProviderError(f"unexpected response shape: {str(data)[:200]}") from e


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

from ai import providers
from ai.netguard import UrlNotAllowed, validate_url
from ai.providers import ProviderConfig, ProviderError, complete
import pytest


def cfg(provider="openai", base_url=""):
    return ProviderConfig(provider=provider, model="m", api_key="k", base_url=base_url)


def test_openai_payload(monkeypatch):
    seen = {}
    def fake_post(url, headers, payload):
        seen.update(url=url, headers=headers, payload=payload)
        return {"choices": [{"message": {"content": "ok"}}]}
    monkeypatch.setattr(providers, "_post", fake_post)
    out = complete(cfg(), "sys", "hi", reasoning=True)
    assert out == "ok"
    assert seen["url"] == "https://api.openai.com/v1/chat/completions"
    assert seen["headers"]["authorization"] == "Bearer k"
    assert seen["payload"]["reasoning"] == {"effort": "high"}


def test_custom_base_url(monkeypatch):
    # Public https only. The custom provider is for a reachable gateway, not for
    # a model server on this host -- see the module docstring: a localhost
    # base_url is refused by design, and test_localhost_base_url_is_refused
    # pins that at this layer.
    seen = {}
    monkeypatch.setattr(providers, "_post", lambda u, h, p: seen.update(url=u) or {"choices": [{"message": {"content": "x"}}]})
    complete(cfg("custom", base_url="https://llm.example.edu/v1/"), "s", "u")
    assert seen["url"] == "https://llm.example.edu/v1/chat/completions"


def test_localhost_base_url_is_refused():
    """Ollama/LM Studio on this host stay refused: the guard is the control.

    Nothing is monkeypatched here on purpose -- the refusal must happen before
    any socket is opened, and `_post` is the real one.
    """
    url = "http://localhost:11434/v1"
    with pytest.raises(UrlNotAllowed):
        validate_url(url)
    with pytest.raises(ProviderError, match="blocked outbound URL"):
        complete(cfg("custom", base_url=url), "s", "u")


def test_anthropic_thinking(monkeypatch):
    seen = {}
    def fake_post(url, headers, payload):
        seen.update(payload=payload, headers=headers)
        return {"content": [{"type": "text", "text": "ok"}]}
    monkeypatch.setattr(providers, "_post", fake_post)
    assert complete(cfg("anthropic"), "s", "u", reasoning=True) == "ok"
    assert seen["payload"]["thinking"] == {"type": "enabled", "budget_tokens": 10000}
    assert seen["headers"]["anthropic-version"] == "2023-06-01"


def test_gemini_thinking(monkeypatch):
    seen = {}
    monkeypatch.setattr(providers, "_post", lambda u, h, p: seen.update(payload=p) or {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})
    assert complete(cfg("gemini"), "s", "u", reasoning=True) == "ok"
    assert seen["payload"]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": -1}


def test_missing_key():
    with pytest.raises(ProviderError):
        complete(ProviderConfig("openai", "m", "", ""), "s", "u")


def test_private_flag_makes_the_loopback_opt_in_real(settings):
    """L-4: the setting relaxed the save-time check only, so an operator who
    opted into a local model still failed on the first request. Both halves now
    answer from one rule — and only a literal loopback URL passes."""
    url = "http://127.0.0.1:11434/v1/chat/completions"
    with pytest.raises(ProviderError, match="blocked outbound URL"):
        providers._request(url, {}, {})

    settings.ALLOW_PRIVATE_LLM_BASE_URL = True
    assert providers._request(url, {}, {}).full_url == url

    for still_blocked in ("http://192.168.1.10:8000/v1", "http://169.254.169.254/latest"):
        with pytest.raises(ProviderError, match="blocked outbound URL"):
            providers._request(still_blocked, {}, {})

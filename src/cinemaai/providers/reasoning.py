"""ReasoningProvider implementations. Selected by config, never imported
by business logic.

Providers are capability-aware: they consult `ModelCapabilities` before
building a request rather than assuming every model accepts every parameter.
This is not a Claude-specific concern — every vendor ships models with
differing API surfaces, and a provider that hardcodes one surface will 400 the
moment a model is swapped.
"""
from __future__ import annotations

import json
import os
import time

import httpx

from .base import (ModelCapabilities, ProviderRequestError, ReasoningProvider,
                   ReasoningResult)


def _upstream_detail(response: httpx.Response) -> str:
    """Extract the API's own error message. A bare status code is not a
    diagnosis; the body almost always says exactly what was wrong."""
    try:
        payload = response.json()
    except (ValueError, json.JSONDecodeError):
        return response.text[:500] or "<empty response body>"
    error = payload.get("error")
    if isinstance(error, dict):
        return f"{error.get('type', 'error')}: {error.get('message', '')}"
    return json.dumps(payload)[:500]


class AnthropicReasoningProvider(ReasoningProvider):
    """Anthropic Messages API."""

    name = "anthropic"
    URL = "https://api.anthropic.com/v1/messages"
    API_VERSION = "2023-06-01"

    def __init__(self, api_key: str | None = None,
                 timeout_s: float = 180.0) -> None:
        self._api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if not self._api_key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set (configure providers.reasoning: "
                "mock for offline runs)")
        self._timeout = timeout_s

    def build_request(self, *, model: str, system: str, user: str,
                      max_tokens: int, temperature: float,
                      capabilities: ModelCapabilities) -> dict:
        """Construct the request body for `model`, honouring its capabilities.

        Separated from `complete` so the exact payload is unit-testable without
        a network call — this bug shipped precisely because it was not.
        """
        body: dict = {
            "model": model,
            # Never request more than the model can emit, or the API 400s.
            "max_tokens": min(max_tokens, capabilities.max_output_tokens),
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        # Opus 4.7+ and Fable removed sampling parameters. Sending `temperature`
        # to a model that does not accept it returns 400 Bad Request.
        if capabilities.sampling:
            body["temperature"] = temperature
        return body

    def complete(self, *, model: str, system: str, user: str,
                 max_tokens: int, temperature: float,
                 capabilities: ModelCapabilities | None = None) -> ReasoningResult:
        capabilities = capabilities or ModelCapabilities()
        body = self.build_request(model=model, system=system, user=user,
                                  max_tokens=max_tokens,
                                  temperature=temperature,
                                  capabilities=capabilities)
        started = time.perf_counter()
        response = httpx.post(
            self.URL,
            headers={"x-api-key": self._api_key,
                     "anthropic-version": self.API_VERSION,
                     "content-type": "application/json"},
            json=body, timeout=self._timeout)

        if response.status_code >= 400:
            raise ProviderRequestError(self.name, response.status_code,
                                       _upstream_detail(response), model)

        payload = response.json()
        text = "".join(block.get("text", "")
                       for block in payload.get("content", [])
                       if block.get("type") == "text")
        usage = payload.get("usage", {})
        return ReasoningResult(
            text=text, model=model,
            tokens_in=usage.get("input_tokens", 0),
            tokens_out=usage.get("output_tokens", 0),
            latency_ms=(time.perf_counter() - started) * 1000)


class OpenAIReasoningProvider(ReasoningProvider):
    """OpenAI Chat Completions API. Proves the abstraction holds for a second
    vendor; unverified against the live API (see Decisions.md)."""

    name = "openai"
    URL = "https://api.openai.com/v1/chat/completions"

    def __init__(self, api_key: str | None = None,
                 timeout_s: float = 180.0) -> None:
        self._api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        if not self._api_key:
            raise RuntimeError("OPENAI_API_KEY is not set")
        self._timeout = timeout_s

    def build_request(self, *, model: str, system: str, user: str,
                      max_tokens: int, temperature: float,
                      capabilities: ModelCapabilities) -> dict:
        body: dict = {
            "model": model,
            "max_tokens": min(max_tokens, capabilities.max_output_tokens),
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
        }
        if capabilities.sampling:
            body["temperature"] = temperature
        return body

    def complete(self, *, model: str, system: str, user: str,
                 max_tokens: int, temperature: float,
                 capabilities: ModelCapabilities | None = None) -> ReasoningResult:
        capabilities = capabilities or ModelCapabilities()
        body = self.build_request(model=model, system=system, user=user,
                                  max_tokens=max_tokens,
                                  temperature=temperature,
                                  capabilities=capabilities)
        started = time.perf_counter()
        response = httpx.post(
            self.URL,
            headers={"authorization": f"Bearer {self._api_key}",
                     "content-type": "application/json"},
            json=body, timeout=self._timeout)

        if response.status_code >= 400:
            raise ProviderRequestError(self.name, response.status_code,
                                       _upstream_detail(response), model)

        payload = response.json()
        text = payload["choices"][0]["message"]["content"]
        usage = payload.get("usage", {})
        return ReasoningResult(
            text=text, model=model,
            tokens_in=usage.get("prompt_tokens", 0),
            tokens_out=usage.get("completion_tokens", 0),
            latency_ms=(time.perf_counter() - started) * 1000)


class MockReasoningProvider(ReasoningProvider):
    """Deterministic provider for tests and offline dry runs.

    Fixtures map agent name -> payload dict, or a list of payloads consumed in
    order (which lets tests script fail-then-pass loops). Agents prefix their
    system prompt with '<agent> |' for routing.
    """

    name = "mock"

    def __init__(self, fixtures: dict) -> None:
        self._fixtures = {k: (list(v) if isinstance(v, list) else [v])
                          for k, v in fixtures.items()}
        self.calls: list[str] = []
        self.requests: list[dict] = []

    def complete(self, *, model: str, system: str, user: str,
                 max_tokens: int, temperature: float,
                 capabilities: ModelCapabilities | None = None) -> ReasoningResult:
        capabilities = capabilities or ModelCapabilities()
        agent = system.split("|", 1)[0].strip()
        self.calls.append(agent)
        self.requests.append({"model": model, "agent": agent,
                              "sampling_sent": capabilities.sampling,
                              "max_tokens": min(max_tokens,
                                                capabilities.max_output_tokens)})
        queue = self._fixtures.get(agent)
        if not queue and agent == "research_format":
            # Two-stage research synthesis: the FORMAT stage emits the same
            # ResearchDossier the single-call agent used to emit. Rather than
            # duplicating every dossier fixture under a second key, fall back to
            # the 'research' fixture so existing scenarios keep working and any
            # new one stays correct by construction.
            queue = self._fixtures.get("research")
        if not queue:
            raise KeyError(f"MockReasoningProvider: no fixture for agent '{agent}'")
        payload = queue.pop(0) if len(queue) > 1 else queue[0]
        text = json.dumps(payload)
        return ReasoningResult(
            text=text, model=model,
            tokens_in=max(1, len(system + user) // 4),
            tokens_out=max(1, len(text) // 4),
            latency_ms=1.0)

"""ReasoningProvider implementations. Selected by config, never imported
by business logic."""
from __future__ import annotations

import json
import os
import time

import httpx

from .base import ReasoningProvider, ReasoningResult


class AnthropicReasoningProvider(ReasoningProvider):
    """Anthropic Messages API."""

    name = "anthropic"
    URL = "https://api.anthropic.com/v1/messages"
    API_VERSION = "2023-06-01"

    def __init__(self, api_key: str | None = None, timeout_s: float = 180.0) -> None:
        self._api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if not self._api_key:
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set (configure providers.reasoning: mock "
                "for offline runs)")
        self._timeout = timeout_s

    def complete(self, *, model: str, system: str, user: str,
                 max_tokens: int, temperature: float) -> ReasoningResult:
        started = time.perf_counter()
        response = httpx.post(
            self.URL,
            headers={"x-api-key": self._api_key,
                     "anthropic-version": self.API_VERSION,
                     "content-type": "application/json"},
            json={"model": model, "max_tokens": max_tokens,
                  "temperature": temperature, "system": system,
                  "messages": [{"role": "user", "content": user}]},
            timeout=self._timeout)
        response.raise_for_status()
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
    """OpenAI Chat Completions API. Present to prove the abstraction holds
    for a second vendor; unverified against the live API (see Decisions.md)."""

    name = "openai"
    URL = "https://api.openai.com/v1/chat/completions"

    def __init__(self, api_key: str | None = None, timeout_s: float = 180.0) -> None:
        self._api_key = api_key or os.environ.get("OPENAI_API_KEY", "")
        if not self._api_key:
            raise RuntimeError("OPENAI_API_KEY is not set")
        self._timeout = timeout_s

    def complete(self, *, model: str, system: str, user: str,
                 max_tokens: int, temperature: float) -> ReasoningResult:
        started = time.perf_counter()
        response = httpx.post(
            self.URL,
            headers={"authorization": f"Bearer {self._api_key}",
                     "content-type": "application/json"},
            json={"model": model, "max_tokens": max_tokens,
                  "temperature": temperature,
                  "messages": [{"role": "system", "content": system},
                               {"role": "user", "content": user}]},
            timeout=self._timeout)
        response.raise_for_status()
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

    Fixtures map agent name -> payload dict, or a list of payloads consumed
    in order (which lets tests script fail-then-pass critique loops).
    Agents prefix their system prompt with '<agent> |' for routing.
    """

    name = "mock"

    def __init__(self, fixtures: dict) -> None:
        self._fixtures = {k: (list(v) if isinstance(v, list) else [v])
                          for k, v in fixtures.items()}
        self.calls: list[str] = []

    def complete(self, *, model: str, system: str, user: str,
                 max_tokens: int, temperature: float) -> ReasoningResult:
        agent = system.split("|", 1)[0].strip()
        self.calls.append(agent)
        queue = self._fixtures.get(agent)
        if not queue:
            raise KeyError(f"MockReasoningProvider: no fixture for agent '{agent}'")
        payload = queue.pop(0) if len(queue) > 1 else queue[0]
        text = json.dumps(payload)
        return ReasoningResult(
            text=text, model=model,
            tokens_in=max(1, len(system + user) // 4),
            tokens_out=max(1, len(text) // 4),
            latency_ms=1.0)

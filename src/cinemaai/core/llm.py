"""LLM provider interface. AnthropicProvider for live runs; MockProvider for
offline tests and dry runs. Agents are provider-agnostic."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Protocol

import httpx


@dataclass
class LLMResult:
    text: str
    tokens_in: int
    tokens_out: int
    model: str


class LLMProvider(Protocol):
    def complete(self, *, model: str, system: str, user: str,
                 max_tokens: int = 4096) -> LLMResult: ...


class AnthropicProvider:
    """Minimal Messages API client. Requires ANTHROPIC_API_KEY."""

    URL = "https://api.anthropic.com/v1/messages"
    VERSION = "2023-06-01"

    def __init__(self, api_key: str | None = None, timeout: float = 180.0):
        self.api_key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if not self.api_key:
            raise RuntimeError("ANTHROPIC_API_KEY not set")
        self.timeout = timeout

    def complete(self, *, model: str, system: str, user: str,
                 max_tokens: int = 4096) -> LLMResult:
        resp = httpx.post(
            self.URL,
            headers={"x-api-key": self.api_key,
                     "anthropic-version": self.VERSION,
                     "content-type": "application/json"},
            json={"model": model, "max_tokens": max_tokens, "system": system,
                  "messages": [{"role": "user", "content": user}]},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        text = "".join(b.get("text", "") for b in data.get("content", [])
                       if b.get("type") == "text")
        usage = data.get("usage", {})
        return LLMResult(text, usage.get("input_tokens", 0),
                         usage.get("output_tokens", 0), model)


class MockProvider:
    """Deterministic provider for tests/dry runs.

    fixtures: agent_name -> payload dict (or list of dicts consumed in order,
    which lets tests script fail-then-pass critique/QA loops).
    """

    def __init__(self, fixtures: dict):
        self.fixtures = {k: (list(v) if isinstance(v, list) else [v])
                         for k, v in fixtures.items()}
        self.calls: list[str] = []

    def complete(self, *, model: str, system: str, user: str,
                 max_tokens: int = 4096) -> LLMResult:
        agent = system.split("|", 1)[0].strip()  # agents prefix system with "name |"
        self.calls.append(agent)
        queue = self.fixtures.get(agent)
        if not queue:
            raise KeyError(f"MockProvider: no fixture for agent '{agent}'")
        payload = queue.pop(0) if len(queue) > 1 else queue[0]
        text = json.dumps(payload)
        return LLMResult(text, tokens_in=max(1, len(system + user) // 4),
                         tokens_out=max(1, len(text) // 4), model=model)


def extract_json(text: str) -> dict:
    """Parse the first JSON object out of an LLM response (handles ``` fences)."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("```")[1]
        if cleaned.startswith("json"):
            cleaned = cleaned[4:]
    start = cleaned.find("{")
    if start == -1:
        raise ValueError("no JSON object found in model output")
    depth = 0
    for i, ch in enumerate(cleaned[start:], start):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(cleaned[start:i + 1])
    raise ValueError("unterminated JSON object in model output")

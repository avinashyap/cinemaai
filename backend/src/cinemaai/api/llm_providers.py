"""Streaming LLM providers for the HTTP layer.

A faithful port of frontend/server/index.js. The wire behaviour that the
browser depends on is reproduced exactly:

  * OpenAI goes through the Responses API (input/instructions), not chat
    completions, and reads `response.output_text.delta` events.
  * Anthropic goes through Messages, and keeps the ephemeral prompt cache on
    the system block so repeat turns stay cheap.
  * Both surface the same human-readable messages for 401/429/5xx, because
    those strings reach the user through the UI's error path.

This module knows nothing about HTTP responses or SSE framing — it yields
plain text deltas. That separation is what lets Atlas call these directly in
Phase 3 without going through the network.
"""
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .settings import settings

OPENAI_URL = "https://api.openai.com/v1/responses"
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"


class ProviderError(RuntimeError):
    """An upstream provider failed. `code` distinguishes config from transport."""

    def __init__(self, message: str, code: str = "provider") -> None:
        super().__init__(message)
        self.code = code


def _status_error(vendor: str, status: int) -> ProviderError:
    """Same messages the Node server produced — the UI shows these verbatim."""
    if status == 401:
        return ProviderError(f"{vendor}: invalid or missing API key.")
    if status == 429:
        rest = ("rate limit or quota exceeded." if vendor == "OpenAI"
                else "rate limit or overloaded.")
        return ProviderError(f"{vendor}: {rest}")
    if status >= 500:
        return ProviderError(f"{vendor}: provider unavailable, try again.")
    return ProviderError(f"{vendor}: request failed ({status}).")


def _timeout() -> httpx.Timeout:
    """Explicit timeouts.

    httpx defaults to a 5s read timeout, which would sever a normal streaming
    response mid-answer. Read is generous; the client enforces the real
    user-facing ceilings.
    """
    return httpx.Timeout(
        connect=settings.connect_timeout,
        read=settings.read_timeout,
        write=settings.connect_timeout,
        pool=settings.connect_timeout,
    )


async def _iter_sse_data(response: httpx.Response) -> AsyncIterator[str]:
    """Yield the payload of each `data:` line in an upstream SSE stream.

    Framed on the blank-line event separator rather than per-line so a
    multi-line event is never split across two parses.
    """
    buf = ""
    async for chunk in response.aiter_text():
        buf += chunk
        while True:
            idx = buf.find("\n\n")
            if idx < 0:
                break
            event, buf = buf[:idx], buf[idx + 2:]
            for line in event.split("\n"):
                if line.startswith("data:"):
                    yield line[5:].strip()
                    break


# --------------------------------------------------------------------- OpenAI
async def stream_openai(request: dict[str, Any]) -> AsyncIterator[str]:
    if not settings.openai_api_key:
        raise ProviderError(
            "OpenAI: missing OPENAI_API_KEY on server.", code="config")

    body: dict[str, Any] = {
        "model": settings.openai_model,
        "input": request.get("prompt"),
        "instructions": request.get("system"),
        "stream": True,
    }
    if request.get("temperature") is not None:
        body["temperature"] = request["temperature"]
    if request.get("maxTokens"):
        body["max_output_tokens"] = request["maxTokens"]

    headers = {
        "Authorization": f"Bearer {settings.openai_api_key}",
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(timeout=_timeout()) as client:
        async with client.stream("POST", OPENAI_URL, headers=headers,
                                 json=body) as response:
            if response.status_code >= 400:
                await response.aread()
                raise _status_error("OpenAI", response.status_code)
            async for data in _iter_sse_data(response):
                if data == "[DONE]":
                    continue
                try:
                    evt = json.loads(data)
                except json.JSONDecodeError:
                    continue  # keepalive / non-JSON line
                kind = evt.get("type")
                if kind == "response.output_text.delta" and evt.get("delta"):
                    yield evt["delta"]
                elif kind == "response.error":
                    raise ProviderError(
                        (evt.get("error") or {}).get("message")
                        or "OpenAI stream error")


# ------------------------------------------------------------------ Anthropic
async def stream_anthropic(request: dict[str, Any]) -> AsyncIterator[str]:
    if not settings.anthropic_api_key:
        raise ProviderError(
            "Anthropic: missing ANTHROPIC_API_KEY on server.", code="config")

    system = request.get("system")
    body: dict[str, Any] = {
        "model": settings.anthropic_model,
        "max_tokens": request.get("maxTokens") or 1024,
        "temperature": (request.get("temperature")
                        if request.get("temperature") is not None else 0.7),
        "messages": [{"role": "user", "content": request.get("prompt") or ""}],
        "stream": True,
    }
    if system:
        # Ephemeral cache on the stable persona block — the system prompt is
        # identical across turns, so this is a large repeat-turn saving.
        body["system"] = [{
            "type": "text",
            "text": system,
            "cache_control": {"type": "ephemeral"},
        }]

    headers = {
        "x-api-key": settings.anthropic_api_key,
        "anthropic-version": ANTHROPIC_VERSION,
        "Content-Type": "application/json",
    }

    async with httpx.AsyncClient(timeout=_timeout()) as client:
        async with client.stream("POST", ANTHROPIC_URL, headers=headers,
                                 json=body) as response:
            if response.status_code >= 400:
                await response.aread()
                raise _status_error("Anthropic", response.status_code)
            async for data in _iter_sse_data(response):
                try:
                    evt = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if evt.get("type") == "content_block_delta":
                    text = (evt.get("delta") or {}).get("text")
                    if text:
                        yield text


PROVIDERS = {
    "openai": stream_openai,
    "anthropic": stream_anthropic,
}

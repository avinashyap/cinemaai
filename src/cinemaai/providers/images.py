"""ImageProvider implementations.

Not exercised by the Milestone 2 pipeline (image generation is Milestone 4);
these satisfy the frozen interface so the bundle is complete and swappable.
"""
from __future__ import annotations

import base64
import os
import time
from pathlib import Path

import httpx

from .base import ImageProvider, ImageResult

_PLACEHOLDER_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")


class MockImageProvider(ImageProvider):
    """Writes a placeholder PNG plus a prompt sidecar for inspectability."""

    name = "mock"

    def __init__(self) -> None:
        self.calls: list[str] = []

    def generate(self, *, model: str, prompt: str, negative: str,
                 out_path: Path) -> ImageResult:
        self.calls.append(prompt)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(_PLACEHOLDER_PNG)
        out_path.with_suffix(".prompt.txt").write_text(
            f"PROMPT:\n{prompt}\n\nNEGATIVE:\n{negative}\n", encoding="utf-8")
        return ImageResult(path=out_path, model=model, latency_ms=1.0,
                           cost_usd=0.0)


class GptImageProvider(ImageProvider):
    """gpt-image-v2 adapter. Wired and verified in Milestone 4."""

    name = "gpt_image"

    def __init__(self, endpoint: str | None = None, api_key: str | None = None,
                 timeout_s: float = 300.0) -> None:
        self._endpoint = endpoint or os.environ.get("GPT_IMAGE_ENDPOINT", "")
        self._api_key = api_key or os.environ.get("EACHLABS_API_KEY", "")
        if not (self._endpoint and self._api_key):
            raise RuntimeError("GPT_IMAGE_ENDPOINT / EACHLABS_API_KEY not set")
        self._timeout = timeout_s

    def generate(self, *, model: str, prompt: str, negative: str,
                 out_path: Path) -> ImageResult:
        started = time.perf_counter()
        response = httpx.post(
            self._endpoint,
            headers={"x-api-key": self._api_key, "content-type": "application/json"},
            json={"model": model,
                  "input": {"prompt": prompt, "negative_prompt": negative}},
            timeout=self._timeout)
        response.raise_for_status()
        payload = response.json()
        encoded = (payload.get("output", {}).get("image_base64")
                   or payload.get("image_base64"))
        if not encoded:
            raise RuntimeError(
                f"unexpected image API response keys: {list(payload)}")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(base64.b64decode(encoded))
        return ImageResult(path=out_path, model=model,
                           latency_ms=(time.perf_counter() - started) * 1000,
                           cost_usd=payload.get("cost_usd"))

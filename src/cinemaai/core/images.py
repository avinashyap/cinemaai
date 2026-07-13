"""Image generation provider interface.

GptImageProvider targets the gpt-image-v2 text-to-image endpoint (per the
gpt-image-v2 skill / EachLabs); MockImageProvider writes placeholder PNGs so
the pipeline runs end-to-end offline. Endpoint/key are env-configured:
  EACHLABS_API_KEY, GPT_IMAGE_ENDPOINT
"""
from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx

# 1x1 grey PNG
_PLACEHOLDER = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


@dataclass
class ImageResult:
    path: Path
    usd_actual: float | None = None


class ImageProvider(Protocol):
    def generate(self, *, prompt: str, negative: str, out_path: Path) -> ImageResult: ...


class MockImageProvider:
    def __init__(self):
        self.calls: list[str] = []

    def generate(self, *, prompt: str, negative: str, out_path: Path) -> ImageResult:
        self.calls.append(prompt)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(_PLACEHOLDER)
        # sidecar the prompt for inspectability
        out_path.with_suffix(".prompt.txt").write_text(
            f"PROMPT:\n{prompt}\n\nNEGATIVE:\n{negative}\n")
        return ImageResult(out_path, usd_actual=0.0)


class GptImageProvider:
    """Adapter for gpt-image-v2 (M4 wires and verifies this against the live API)."""

    def __init__(self, model: str, endpoint: str | None = None,
                 api_key: str | None = None, timeout: float = 300.0):
        self.model = model
        self.endpoint = endpoint or os.environ.get("GPT_IMAGE_ENDPOINT", "")
        self.api_key = api_key or os.environ.get("EACHLABS_API_KEY", "")
        if not (self.endpoint and self.api_key):
            raise RuntimeError("GPT_IMAGE_ENDPOINT / EACHLABS_API_KEY not set "
                               "(use images.provider: mock for offline runs)")
        self.timeout = timeout

    def generate(self, *, prompt: str, negative: str, out_path: Path) -> ImageResult:
        resp = httpx.post(
            self.endpoint,
            headers={"x-api-key": self.api_key, "content-type": "application/json"},
            json={"model": self.model,
                  "input": {"prompt": prompt, "negative_prompt": negative}},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        img_b64 = data.get("output", {}).get("image_base64") or data.get("image_base64")
        if not img_b64:
            raise RuntimeError(f"unexpected image API response keys: {list(data)}")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(base64.b64decode(img_b64))
        return ImageResult(out_path, usd_actual=data.get("cost_usd"))

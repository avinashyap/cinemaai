"""Frozen provider interfaces.

The orchestrator and agents depend ONLY on these abstractions. No vendor
name may appear in business logic; concrete implementations live in
sibling modules and are selected by configuration through `factory.py`.

Five first-class providers (frozen architecture):
    ReasoningProvider · ImageProvider · EmbeddingProvider
    SearchProvider · StorageProvider
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, runtime_checkable


# --------------------------------------------------------------------------
# Result value objects (provider-neutral)
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class ReasoningResult:
    """One completion from any reasoning model."""
    text: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: float = 0.0
    cost_usd: float | None = None   # None when the provider does not report it


@dataclass(frozen=True)
class ImageResult:
    path: Path
    model: str
    latency_ms: float = 0.0
    cost_usd: float | None = None


@dataclass(frozen=True)
class EmbeddingResult:
    vectors: list[list[float]]
    model: str
    tokens: int = 0
    cost_usd: float | None = None


@dataclass(frozen=True)
class SearchHit:
    """A single retrieved document. `url` is the provenance anchor —
    agents must cite it and must never invent one."""
    title: str
    url: str
    snippet: str
    published: str | None = None
    score: float | None = None


@dataclass(frozen=True)
class SearchResult:
    query: str
    hits: list[SearchHit] = field(default_factory=list)
    provider: str = "none"
    latency_ms: float = 0.0
    cost_usd: float | None = None
    cache_hit: bool = False

    @property
    def urls(self) -> list[str]:
        return [h.url for h in self.hits]


# --------------------------------------------------------------------------
# Interfaces
# --------------------------------------------------------------------------
class ReasoningProvider(ABC):
    """Any text-reasoning model (Claude, GPT, Gemini, local, mock...)."""

    name: str = "reasoning"

    @abstractmethod
    def complete(self, *, model: str, system: str, user: str,
                 max_tokens: int, temperature: float) -> ReasoningResult:
        """Return a single completion. Implementations MUST NOT retry
        internally — retry policy is owned by the agent runtime."""


class ImageProvider(ABC):
    """Any image-generation model."""

    name: str = "image"

    @abstractmethod
    def generate(self, *, model: str, prompt: str, negative: str,
                 out_path: Path) -> ImageResult: ...


class EmbeddingProvider(ABC):
    """Any embedding model. Used by retrieval/caching layers."""

    name: str = "embedding"

    @abstractmethod
    def embed(self, *, model: str, texts: list[str]) -> EmbeddingResult: ...


class SearchProvider(ABC):
    """Any external web-search backend (Tavily, Exa, Brave, SerpAPI,
    Google CSE, OpenAI web search, ...).

    Contract:
      - `enabled` False means "no external retrieval available"; callers
        must degrade gracefully rather than raise.
      - `search` returns provider-neutral SearchResult; every hit carries a
        real URL. Implementations never synthesize results.
    """

    name: str = "none"

    @property
    def enabled(self) -> bool:
        return self.name != "none"

    @abstractmethod
    def search(self, *, query: str, max_results: int,
               timeout_s: float) -> SearchResult: ...


class StorageProvider(ABC):
    """Artifact persistence (local filesystem now; S3/GCS/DB later)."""

    name: str = "storage"

    @abstractmethod
    def write_text(self, key: str, content: str) -> str:
        """Persist text; return a canonical locator (path/URI)."""

    @abstractmethod
    def write_bytes(self, key: str, content: bytes) -> str: ...

    @abstractmethod
    def read_text(self, key: str) -> str: ...

    @abstractmethod
    def exists(self, key: str) -> bool: ...


@runtime_checkable
class ProviderBundle(Protocol):
    """What the orchestrator receives. It knows nothing else about vendors."""
    reasoning: ReasoningProvider
    image: ImageProvider | None
    embedding: EmbeddingProvider | None
    search: SearchProvider
    storage: StorageProvider

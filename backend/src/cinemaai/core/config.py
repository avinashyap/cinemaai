"""Configuration — the single source of every tunable value.

Loads config/default.yaml, deep-merges config/local.yaml (gitignored) over it.
Nothing in the codebase may hard-code a limit, threshold, model, temperature,
budget, provider, or prompt version.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


class ConfigError(KeyError):
    """A required configuration key is missing."""


class Config:
    """Read-only view over merged configuration."""

    def __init__(self, data: dict, pricing: dict) -> None:
        self._data = data
        self.pricing = pricing

    # ------------------------------------------------------------------ load
    @classmethod
    def load(cls, config_dir: str | Path | None = None) -> "Config":
        base = Path(config_dir or os.environ.get("CINEMAAI_CONFIG_DIR", "config"))
        data = yaml.safe_load((base / "default.yaml").read_text(encoding="utf-8"))
        pricing = yaml.safe_load((base / "pricing.yaml").read_text(encoding="utf-8"))
        local = base / "local.yaml"
        if local.exists():
            data = _deep_merge(data, yaml.safe_load(local.read_text(encoding="utf-8")) or {})
        return cls(data, pricing)

    @classmethod
    def from_dict(cls, data: dict, pricing: dict | None = None) -> "Config":
        """Construct in-memory (tests)."""
        return cls(data, pricing or {"llm": {}, "search": {}})

    # ----------------------------------------------------------------- access
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self._data
        for key in dotted.split("."):
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return node

    def require(self, dotted: str) -> Any:
        value = self.get(dotted, _MISSING)
        if value is _MISSING:
            raise ConfigError(f"required config key missing: {dotted}")
        return value

    def override(self, dotted: str, value: Any) -> "Config":
        """Return a NEW Config with one key replaced (tests; never mutates)."""
        import copy
        data = copy.deepcopy(self._data)
        node = data
        keys = dotted.split(".")
        for key in keys[:-1]:
            node = node.setdefault(key, {})
        node[keys[-1]] = value
        return Config(data, self.pricing)

    def snapshot(self) -> dict:
        """Config as recorded in the execution trace (provenance of a run)."""
        return {
            "providers": self.get("providers", {}),
            "search": {"provider": self.get("search.provider"),
                       "limits": self.get("search.limits", {}),
                       "cache_enabled": self.get("search.cache.enabled")},
            "models": self.get("models", {}),
            "prompts": self.get("prompts", {}),
            "iteration_limits": self.iteration_limits,
            "thresholds": self.thresholds,
            "budget": self.budget,
        }

    # ------------------------------------------------------------ convenience
    @property
    def iteration_limits(self) -> dict:
        return self.get("iteration_limits", {})

    @property
    def thresholds(self) -> dict:
        return self.get("thresholds", {})

    @property
    def budget(self) -> dict:
        return self.get("budget", {})

    def model_for(self, agent: str) -> str:
        tier = self.get(f"models.agent_tiers.{agent}", "MEDIUM")
        model = self.get(f"models.tiers.{tier}")
        if not model:
            raise ConfigError(f"no model configured for tier '{tier}' (agent '{agent}')")
        return model

    def capabilities_for(self, model: str) -> dict:
        """API capabilities for a model (sampling support, output ceiling).

        Falls back to `models.capabilities.default`, so an unlisted model is
        assumed conservative-but-working rather than crashing.
        """
        table = self.get("models.capabilities", {}) or {}
        return table.get(model) or table.get("default") or {}

    def temperature_for(self, agent: str) -> float:
        specific = self.get(f"models.temperature.{agent}")
        if specific is not None:
            return float(specific)
        return float(self.get("models.temperature.default", 0.7))

    def max_output_tokens_for(self, agent: str) -> int:
        """Output ceiling for one agent.

        A single global cap is wrong: a Critique verdict is small and a Research
        Dossier is the largest artifact in the system. Capping both at 8192 does
        not make research cheaper — it truncates the dossier mid-object and the
        run pays for the whole thing twice on retry. The provider still clamps
        this down to the model's real ceiling, so over-asking cannot 400.
        """
        specific = self.get(f"models.max_output_tokens_per_agent.{agent}")
        if specific is not None:
            return int(specific)
        return int(self.get("models.max_output_tokens", 4096))

    def retries_for(self, agent: str) -> int:
        """Retry budget for one agent, defaulting to the global limit.

        Agents do not fail at the same rate: the ones emitting large nested
        payloads need more headroom than the ones emitting a verdict.
        """
        specific = self.get(f"iteration_limits.retries_per_agent.{agent}")
        if specific is not None:
            return int(specific)
        return int(self.iteration_limits.get("same_tier_retries", 1))

    def prompt_versions(self) -> dict[str, str]:
        return {k: v for k, v in (self.get("prompts.versions", {}) or {}).items()
                if v}

    def llm_price(self, model: str) -> dict:
        return self.pricing.get("llm", {}).get(model, {"input": 0.0, "output": 0.0})

    def search_price(self, provider: str) -> float:
        return float(self.pricing.get("search", {}).get(provider, 0.0))


_MISSING = object()


def _deep_merge(base: dict, override: dict) -> dict:
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged

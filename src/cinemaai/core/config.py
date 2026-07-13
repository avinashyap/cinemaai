"""Configuration loader — all limits/thresholds/budgets live in YAML, never code."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any
import yaml


class Config:
    def __init__(self, data: dict, pricing: dict):
        self._d = data
        self.pricing = pricing

    @classmethod
    def load(cls, config_dir: str | Path | None = None) -> "Config":
        base = Path(config_dir or os.environ.get("CINEMAAI_CONFIG_DIR", "config"))
        data = yaml.safe_load((base / "default.yaml").read_text())
        pricing = yaml.safe_load((base / "pricing.yaml").read_text())
        # optional local override file, never committed
        local = base / "local.yaml"
        if local.exists():
            override = yaml.safe_load(local.read_text()) or {}
            data = _deep_merge(data, override)
        return cls(data, pricing)

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self._d
        for key in dotted.split("."):
            if not isinstance(node, dict) or key not in node:
                return default
            node = node[key]
        return node

    # convenience accessors -------------------------------------------------
    @property
    def iteration_limits(self) -> dict:
        return self._d["iteration_limits"]

    @property
    def thresholds(self) -> dict:
        return self._d["thresholds"]

    @property
    def budget(self) -> dict:
        return self._d["budget"]

    def model_for(self, agent: str) -> str:
        tier = self._d["models"]["agent_tiers"].get(agent, "MEDIUM")
        return self._d["models"]["tiers"][tier]

    def llm_price(self, model: str) -> dict:
        return self.pricing["llm"].get(model, {"input": 0.0, "output": 0.0})


def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out

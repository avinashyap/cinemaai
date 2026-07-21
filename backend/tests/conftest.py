"""Shared fixtures."""
from __future__ import annotations

import copy
from pathlib import Path

import pytest

from cinemaai.contracts.brief import ClientBrief
from cinemaai.core.config import Config
from cinemaai.providers.factory import build_providers
from cinemaai.providers.search import StaticSearchProvider
from tests import fixtures_m2 as F


@pytest.fixture
def config() -> Config:
    return Config.load("config")


@pytest.fixture
def client_brief() -> ClientBrief:
    return ClientBrief.model_validate(F.CLIENT_BRIEF)


@pytest.fixture
def make_pipeline(tmp_path: Path):
    """Factory: build an M2Pipeline with injected mock providers."""
    from cinemaai.orchestrator.pipeline_m2 import M2Pipeline

    def _make(fixtures: dict | None = None, *, overrides: dict | None = None,
              search: StaticSearchProvider | None = None):
        cfg = Config.load("config")
        for key, value in (overrides or {}).items():
            cfg = cfg.override(key, value)
        providers = build_providers(
            cfg, run_dir=tmp_path / "run",
            mock_fixtures=copy.deepcopy(fixtures or F.M31_FIXTURES),
            search_override=search)
        return M2Pipeline(config=cfg, providers=providers, run_id="run-test",
                          on_event=lambda *a: None)

    return _make

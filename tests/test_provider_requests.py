"""Provider request construction — regression tests for the live 400 failure.

Issue 1 (M3.0 live validation): the Strategy agent halted with
`400 Bad Request` after two retries. Root cause: the provider unconditionally
sent `temperature`, but Opus 4.7+ REMOVED sampling parameters — sending
temperature to those models returns 400. Research ran on Sonnet 4.6 (which
still accepts sampling) and passed, which is exactly the failure pattern seen.

These tests assert the request body directly, without a network call. The bug
shipped precisely because the payload was never asserted.
"""
from __future__ import annotations

import httpx
import pytest

from cinemaai.core.config import Config
from cinemaai.providers.base import ModelCapabilities, ProviderRequestError
from cinemaai.providers.reasoning import (AnthropicReasoningProvider,
                                          OpenAIReasoningProvider)

NO_SAMPLING = ModelCapabilities(sampling=False, max_output_tokens=128000)
SAMPLING = ModelCapabilities(sampling=True, max_output_tokens=64000)


@pytest.fixture
def provider():
    return AnthropicReasoningProvider(api_key="test-key")


# ------------------------------------------------------- the actual bug
def test_temperature_is_omitted_for_models_without_sampling(provider):
    """Opus 4.7+ removed sampling params. Sending temperature => 400."""
    body = provider.build_request(
        model="claude-opus-4-8", system="s", user="u",
        max_tokens=8192, temperature=0.6, capabilities=NO_SAMPLING)
    assert "temperature" not in body
    assert "top_p" not in body and "top_k" not in body
    assert body["model"] == "claude-opus-4-8"
    assert body["messages"] == [{"role": "user", "content": "u"}]
    assert body["system"] == "s"


def test_temperature_is_sent_for_models_that_accept_it(provider):
    body = provider.build_request(
        model="claude-sonnet-4-6", system="s", user="u",
        max_tokens=8192, temperature=0.3, capabilities=SAMPLING)
    assert body["temperature"] == 0.3


def test_max_tokens_is_clamped_to_the_model_ceiling(provider):
    """Requesting more output than a model can emit is also a 400."""
    body = provider.build_request(
        model="claude-sonnet-4-6", system="s", user="u",
        max_tokens=999_999, temperature=0.3,
        capabilities=ModelCapabilities(sampling=True, max_output_tokens=64000))
    assert body["max_tokens"] == 64000


def test_openai_provider_honours_capabilities_too():
    """The rule is not Anthropic-specific: every vendor ships models with
    differing API surfaces."""
    openai = OpenAIReasoningProvider(api_key="test-key")
    assert "temperature" not in openai.build_request(
        model="x", system="s", user="u", max_tokens=100,
        temperature=0.5, capabilities=NO_SAMPLING)
    assert "temperature" in openai.build_request(
        model="x", system="s", user="u", max_tokens=100,
        temperature=0.5, capabilities=SAMPLING)


# ------------------------------------------------- capability resolution
def test_capabilities_resolve_from_the_shipped_config():
    """The shipped config must correctly describe the models we ship with."""
    config = Config.load("config")
    table = config.get("models.capabilities")

    opus = ModelCapabilities.for_model("claude-opus-4-8", table)
    assert opus.sampling is False           # the bug, encoded as config
    assert opus.max_output_tokens == 128000

    sonnet = ModelCapabilities.for_model("claude-sonnet-4-6", table)
    assert sonnet.sampling is True
    assert sonnet.max_output_tokens == 64000

    # an unknown model falls back to `default` rather than crashing
    unknown = ModelCapabilities.for_model("some-future-model", table)
    assert unknown.sampling is True


def test_every_configured_tier_model_has_capabilities_and_pricing():
    """A model we can select must be a model we can correctly call and cost."""
    config = Config.load("config")
    table = config.get("models.capabilities")
    for tier, model in config.get("models.tiers").items():
        assert model in table, f"tier {tier} model '{model}' has no capabilities"
        price = config.llm_price(model)
        assert price["input"] > 0, f"'{model}' has no pricing"


# ------------------------------------------------------- error surfacing
def test_4xx_raises_with_the_upstream_detail(provider, monkeypatch):
    """A bare status code is not a diagnosis. Surface the API's own message."""
    def fake_post(*args, **kwargs):
        return httpx.Response(
            400, json={"type": "error",
                       "error": {"type": "invalid_request_error",
                                 "message": "temperature: unsupported parameter"}},
            request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))

    monkeypatch.setattr(httpx, "post", fake_post)
    with pytest.raises(ProviderRequestError) as caught:
        provider.complete(model="claude-opus-4-8", system="s", user="u",
                          max_tokens=100, temperature=0.5,
                          capabilities=NO_SAMPLING)
    assert caught.value.status == 400
    assert "unsupported parameter" in caught.value.detail
    assert "claude-opus-4-8" in str(caught.value)


def test_agent_does_not_retry_a_4xx(monkeypatch, tmp_path):
    """A 400 is malformed, not flaky. Retrying burns budget and delays the fix."""
    from cinemaai.agents.roster import StrategyAgent
    from cinemaai.agents.base import AgentExecutionError
    from cinemaai.contracts.envelope import Brief, ProjectRef
    from cinemaai.core.costs import CostLedger
    from cinemaai.observability.prompts import PromptRegistry
    from cinemaai.observability.trace import ExecutionTrace, StepStatus

    calls: list[int] = []

    def fake_post(*args, **kwargs):
        calls.append(1)
        return httpx.Response(
            400, json={"error": {"type": "invalid_request_error",
                                 "message": "bad param"}},
            request=httpx.Request("POST", "https://api.anthropic.com/v1/messages"))

    monkeypatch.setattr(httpx, "post", fake_post)
    config = Config.load("config")
    trace = ExecutionTrace(run_id="r", project="p")
    agent = StrategyAgent(
        config=config, provider=AnthropicReasoningProvider(api_key="k"),
        prompts=PromptRegistry("src/cinemaai/agents/prompts"),
        ledger=CostLedger(config), trace=trace)
    brief = Brief(to="strategy", project=ProjectRef(slug="t"), objective="o",
                  gate="g", required_output="StrategyOutput JSON")

    with pytest.raises(AgentExecutionError, match="400"):
        agent.run(brief)

    assert len(calls) == 1                       # failed fast, did not retry
    assert trace.agent_steps[0].status is StepStatus.FAILED
    assert "bad param" in trace.agent_steps[0].error


def test_trace_records_no_temperature_for_non_sampling_models():
    """Recording a temperature that was never sent would be a lie in the trace."""
    from cinemaai.orchestrator.pipeline_m2 import M2Pipeline
    from cinemaai.providers.factory import build_providers
    from cinemaai.contracts.brief import ClientBrief
    from tests import fixtures_m2 as F
    import copy

    config = Config.load("config")
    providers = build_providers(config, run_dir=Path_tmp(),
                                mock_fixtures=copy.deepcopy(F.M31_FIXTURES))
    pipeline = M2Pipeline(config=config, providers=providers,
                          run_id="run-temp", on_event=lambda *a: None)
    result = pipeline.run(ClientBrief.model_validate(F.CLIENT_BRIEF))

    for step in result.trace.agent_steps:
        if step.model == "claude-opus-4-8":
            assert step.temperature is None
        else:
            assert step.temperature is not None


def Path_tmp():
    import tempfile
    from pathlib import Path
    return Path(tempfile.mkdtemp())

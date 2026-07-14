"""Agent runtime.

An agent = name + versioned prompt + payload contract. It is stateless:
everything arrives in the Brief, everything leaves in the Deliverable.

Responsibilities of this class (and nothing else):
  - render system/user prompts from the versioned template + brief
  - call the injected ReasoningProvider (never a vendor)
  - validate output against the frozen contract
  - retry-then-fail per configured limits
  - populate the execution trace step and the cost ledger

Domain behavior lives in the prompt templates. Adding an agent = a subclass
with a name and a payload_model, plus prompts/<name>/vX.Y.md.
"""
from __future__ import annotations

import json
import time
from typing import Any, Type

from pydantic import BaseModel, ValidationError

from ..contracts.envelope import Brief, Cost, Deliverable
from ..core.config import Config
from ..core.costs import CostLedger
from ..observability.prompts import PromptRegistry
from ..observability.trace import AgentStep, ExecutionTrace, StepStatus
from ..providers.base import (ModelCapabilities, ProviderRequestError,
                              ReasoningProvider, ReasoningResult)


class AgentExecutionError(RuntimeError):
    """The agent could not produce a contract-valid output within its retry budget."""


def extract_json(text: str) -> dict[str, Any]:
    """Parse the first complete JSON object out of a model response.

    Tolerates ``` fences and leading prose; raises ValueError if no balanced
    object is present.
    """
    cleaned = text.strip()
    if cleaned.startswith("```"):
        parts = cleaned.split("```")
        cleaned = parts[1] if len(parts) > 1 else cleaned
        if cleaned.startswith("json"):
            cleaned = cleaned[4:]
    start = cleaned.find("{")
    if start == -1:
        raise ValueError("no JSON object found in model output")
    depth, in_string, escaped = 0, False, False
    for index, char in enumerate(cleaned[start:], start):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return json.loads(cleaned[start:index + 1])
    raise ValueError("unterminated JSON object in model output")


class Agent:
    """Base agent. Subclasses set `name` and `payload_model` only."""

    name: str = "agent"
    payload_model: Type[BaseModel] = BaseModel

    def __init__(self, *, config: Config, provider: ReasoningProvider,
                 prompts: PromptRegistry, ledger: CostLedger,
                 trace: ExecutionTrace) -> None:
        self._config = config
        self._provider = provider
        self._prompts = prompts
        self._ledger = ledger
        self._trace = trace

    # --------------------------------------------------------- prompt build
    def _system_prompt(self, template: str) -> str:
        # The '<name> |' prefix routes the mock provider; harmless to real models.
        return f"{self.name} | {template}"

    def _user_prompt(self, brief: Brief) -> str:
        schema = json.dumps(self.payload_model.model_json_schema(), indent=1)
        return (
            f"OBJECTIVE:\n{brief.objective}\n\n"
            f"CONTEXT:\n{json.dumps(brief.context, indent=1, default=str)}\n\n"
            f"CONSTRAINTS:\n{brief.constraints.model_dump_json(indent=1)}\n\n"
            f"REQUIRED OUTPUT: {brief.required_output}\n"
            f"GATE THIS FACES: {brief.gate}\n\n"
            "Respond with ONLY a JSON object valid against this schema. No "
            "prose before or after the object.\n" + schema)

    # ------------------------------------------------------------- execution
    def run(self, brief: Brief) -> tuple[BaseModel, AgentStep]:
        """Execute the agent. Returns (validated payload, trace step).

        Raises:
            AgentExecutionError: output failed validation after all retries.
        """
        prompt = self._prompts.load(self.name)
        model = self._config.model_for(self.name)
        temperature = self._config.temperature_for(self.name)
        max_tokens = self._config.get("models.max_output_tokens", 4096)
        max_retries = self._config.iteration_limits.get("same_tier_retries", 1)
        capabilities = ModelCapabilities.for_model(
            model, self._config.get("models.capabilities", {}) or {})

        step = self._trace.start_agent(self.name)
        step.model = model
        # A model that does not accept sampling has no effective temperature;
        # recording one would be a lie in the trace.
        step.temperature = temperature if capabilities.sampling else None
        step.prompt_id = prompt.prompt_id
        step.prompt_version = prompt.version
        step.prompt_hash = prompt.content_hash
        started_perf = time.perf_counter()

        system = self._system_prompt(prompt.text)
        user = self._user_prompt(brief)
        last_error: Exception | None = None

        for attempt in range(max_retries + 1):
            step.retry_count = attempt
            try:
                result: ReasoningResult = self._provider.complete(
                    model=model, system=system, user=user,
                    max_tokens=max_tokens, temperature=temperature,
                    capabilities=capabilities)
            except ProviderRequestError as exc:
                # A 4xx is a malformed request, not a flaky one. Retrying an
                # identical bad request just burns the budget and delays the
                # diagnosis — fail immediately with the upstream detail.
                last_error = exc
                step.error = str(exc)
                if 400 <= exc.status < 500 and exc.status != 429:
                    ExecutionTrace.finish_agent(step, started_perf=started_perf,
                                                status=StepStatus.FAILED)
                    raise AgentExecutionError(
                        f"{self.name}: {exc}") from exc
                continue
            except Exception as exc:                      # transport failure
                last_error = exc
                step.error = f"provider error: {exc}"
                continue

            entry = self._ledger.record_llm(
                agent=self.name, model=model,
                tokens_in=result.tokens_in, tokens_out=result.tokens_out,
                usd_actual=result.cost_usd,
                note=f"{brief.brief_id} attempt {attempt}")
            step.tokens_in += result.tokens_in
            step.tokens_out += result.tokens_out
            step.cost_usd = round(step.cost_usd + entry.usd, 6)
            step.cost_gbp = round(step.cost_gbp + entry.gbp, 6)

            try:
                payload = self.payload_model.model_validate(
                    extract_json(result.text))
            except (ValueError, ValidationError) as exc:
                last_error = exc
                step.json_valid = False
                step.error = f"contract violation: {exc}"
                user = (self._user_prompt(brief) +
                        f"\n\nYour previous response was REJECTED:\n{exc}\n"
                        "Return corrected JSON only.")
                continue

            step.json_valid = True
            step.error = ""
            step.confidence = getattr(payload, "confidence", None)
            ExecutionTrace.finish_agent(step, started_perf=started_perf,
                                        status=StepStatus.PENDING)
            return payload, step

        ExecutionTrace.finish_agent(step, started_perf=started_perf,
                                    status=StepStatus.FAILED)
        raise AgentExecutionError(
            f"{self.name}: no contract-valid output after {max_retries + 1} "
            f"attempts — {last_error}")

    # ------------------------------------------------------------- envelope
    def to_deliverable(self, brief: Brief, payload: BaseModel,
                       step: AgentStep) -> Deliverable:
        """Wrap a validated payload in the frozen DELIVERABLE envelope."""
        return Deliverable(
            brief_ref=brief.brief_id, from_agent=self.name,
            output=payload.model_dump(by_alias=True),
            rationale=f"{self.name} output for: {brief.objective[:120]}",
            cost=Cost(tokens_in=step.tokens_in, tokens_out=step.tokens_out,
                      gbp=step.cost_gbp))

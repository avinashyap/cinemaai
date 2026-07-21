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
import re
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


# A trailing `"key":` whose value never arrived. It cannot be closed into valid
# JSON and must not be defaulted into existence, so it is stripped.
_RE_DANGLING_KEY = re.compile(r',?\s*"[^"]*"\s*:\s*$')


class TruncatedJSONError(ValueError):
    """The model's JSON object was cut off by the output-token ceiling.

    Distinct from a contract violation: the model did the work and ran out of
    room to write it down. Retrying an identical request just truncates again,
    so the caller salvages the fragment instead.
    """

    def __init__(self, fragment: str) -> None:
        super().__init__("unterminated JSON object in model output "
                         "(hit max_output_tokens)")
        self.fragment = fragment


def _close_truncated(fragment: str) -> str:
    """Repair a JSON object that was cut off by the output-token ceiling.

    A truncated dossier is not a formatting failure — it is a *complete* object
    with its tail missing. Discarding it costs a full retry (and a second
    truncation at the same place), so instead we salvage it.

    The subtlety: it is not enough to close the open braces. A half-written
    member (`"confidence": "medi`) can still satisfy the contract if the missing
    fields happen to carry defaults — so the fragment would validate while
    quietly containing a corrupt record. That is worse than failing.

    So we rewind to the last position where a *complete* member ended, drop
    everything after it, and only then close what remains open. Partial records
    are discarded, never defaulted into existence.
    """
    # Walk the fragment, tracking structure. A cut is only safe where a whole
    # OBJECT closed inside a container. An interior comma is NOT safe: cutting
    # at `{"claim": x, "provenance": y, "confidence": "medi` would keep a
    # half-written record whose missing fields Pydantic would then fill from
    # defaults — a corrupt finding that validates. Objects are the unit of
    # salvage; anything less than a whole one is discarded.
    stack: list[str] = []
    in_string, escaped = False, False
    last_complete = -1        # index just past the last complete object/array

    for index, char in enumerate(fragment):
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
        elif char in "{[":
            stack.append("}" if char == "{" else "]")
        elif char in "}]":
            if stack:
                stack.pop()
            # Closing brace at depth >= 1 => a complete member of a container.
            if stack:
                last_complete = index + 1
        elif char == "," and len(stack) == 1:
            # A comma at the TOP level of the dossier ends a whole key/value
            # pair, so it is a safe boundary. Commas deeper than that sit
            # between the fields of a single record and are not.
            last_complete = index

    if last_complete <= 0:
        raise ValueError("truncated JSON object with no salvageable content")

    head = fragment[:last_complete].rstrip().rstrip(",")

    # Re-derive what is still open after the cut, then close exactly that.
    stack = []
    in_string, escaped = False, False
    for char in head:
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
        elif char in "{[":
            stack.append("}" if char == "{" else "]")
        elif char in "}]":
            if stack:
                stack.pop()

    # A dangling key with no value ("open_questions": ) cannot be closed; strip it.
    head = _RE_DANGLING_KEY.sub("", head).rstrip().rstrip(",")

    return head + "".join(reversed(stack))


def extract_json(text: str) -> dict[str, Any]:
    """Parse the first complete JSON object out of a model response.

    Tolerates ``` fences and leading prose. If the object is unterminated —
    which, for a large contract, almost always means the model hit its output
    ceiling rather than that it formatted badly — the fragment is salvaged
    rather than thrown away.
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
    # Unterminated: the ceiling cut it off. Salvage rather than retry-and-retruncate.
    raise TruncatedJSONError(cleaned[start:])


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

    def _retry_prompt(self, brief: Brief, correction: str) -> str:
        """Build a corrective retry.

        The original prompt already carried the schema; echoing all ~1.3k tokens
        of it again makes each retry *larger* than the attempt that just failed,
        which is exactly backwards when the failure was an output ceiling. Send
        the task and the correction, not the whole briefing pack again.
        """
        return (f"OBJECTIVE:\n{brief.objective}\n\n"
                f"REQUIRED OUTPUT: {brief.required_output}\n\n"
                f"{correction}")

    # ------------------------------------------------------------- execution
    def run(self, brief: Brief) -> tuple[BaseModel, AgentStep]:
        """Execute the agent. Returns (validated payload, trace step).

        Raises:
            AgentExecutionError: output failed validation after all retries.
        """
        prompt = self._prompts.load(self.name)
        model = self._config.model_for(self.name)
        temperature = self._config.temperature_for(self.name)
        max_tokens = self._config.max_output_tokens_for(self.name)
        max_retries = self._config.retries_for(self.name)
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

            raw = result.text
            try:
                data = extract_json(raw)
            except TruncatedJSONError as exc:
                # The model hit the output ceiling. It did the thinking; it just
                # ran out of room. Repair the fragment rather than spending a
                # retry that would truncate at exactly the same place.
                try:
                    data = json.loads(_close_truncated(exc.fragment))
                    step.truncated = True
                except (ValueError, json.JSONDecodeError):
                    last_error = exc
                    step.json_valid = False
                    step.error = f"truncated beyond salvage: {exc}"
                    user = self._retry_prompt(
                        brief, "Your response was CUT OFF before the JSON object "
                               "closed. Return the SAME dossier with fewer, "
                               "shorter findings so it fits. Close every brace.")
                    continue
            except ValueError as exc:
                last_error = exc
                step.json_valid = False
                step.error = f"unparseable output: {exc}"
                user = self._retry_prompt(
                    brief, f"Your previous response was not valid JSON:\n{exc}\n"
                           "Return ONLY the JSON object.")
                continue

            try:
                payload = self.payload_model.model_validate(data)
            except (ValueError, ValidationError) as exc:
                last_error = exc
                step.json_valid = False
                step.error = f"contract violation: {exc}"
                user = self._retry_prompt(
                    brief, f"Your previous response was REJECTED:\n{exc}\n"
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
    def run_unstructured(self, brief: Brief) -> tuple[str, AgentStep]:
        """Execute the agent for PROSE, with no contract and no schema.

        Used as stage 1 of a two-stage synthesis. There is no payload_model in
        play, so there is no JSON to malform and no validation to fail — the
        only failure mode left is a transport error. All the reasoning happens
        here; a separate, colder call turns the result into the contract.
        """
        prompt = self._prompts.load(self.name)
        model = self._config.model_for(self.name)
        temperature = self._config.temperature_for(self.name)
        max_tokens = self._config.max_output_tokens_for(self.name)
        capabilities = ModelCapabilities.for_model(
            model, self._config.get("models.capabilities", {}) or {})

        step = self._trace.start_agent(f"{self.name}_reason")
        step.model = model
        step.temperature = temperature if capabilities.sampling else None
        step.prompt_id = prompt.prompt_id
        step.prompt_version = prompt.version
        step.prompt_hash = prompt.content_hash
        started_perf = time.perf_counter()

        system = self._system_prompt(prompt.text)
        user = (
            f"OBJECTIVE:\n{brief.objective}\n\n"
            f"CONTEXT:\n{json.dumps(brief.context, indent=1, default=str)}\n\n"
            f"CONSTRAINTS:\n{brief.constraints.model_dump_json(indent=1)}\n\n"
            "Write your full research dossier as PROSE under these headings:\n"
            "  COMPANY / PRODUCT / MARKET / POSITIONING / EXISTING ADVERTISING\n"
            "  COMPETITORS (name, positioning, how they advertise, weakness)\n"
            "  AUDIENCES (segment, demographics, psychographics, beliefs, needs)\n"
            "  EMOTIONAL OPPORTUNITIES (insight, tension, why unexploited, and\n"
            "    the artefact / ritual / verbatim / moment that anchors it)\n"
            "  FINDINGS (each with its provenance and, if from search, its URL\n"
            "    exactly as it appeared in SEARCH RESULTS)\n"
            "  OPEN QUESTIONS\n"
            "  CONFIDENCE (0.0-1.0, with one line of justification)\n\n"
            "Do NOT write JSON. Do NOT hold back for length. Think fully — a "
            "later step handles the formatting.")

        result: ReasoningResult = self._provider.complete(
            model=model, system=system, user=user, max_tokens=max_tokens,
            temperature=temperature, capabilities=capabilities)

        entry = self._ledger.record_llm(
            agent=f"{self.name}_reason", model=model,
            tokens_in=result.tokens_in, tokens_out=result.tokens_out,
            usd_actual=result.cost_usd, note=f"{brief.brief_id} reason")
        step.tokens_in += result.tokens_in
        step.tokens_out += result.tokens_out
        step.cost_usd = round(step.cost_usd + entry.usd, 6)
        step.cost_gbp = round(step.cost_gbp + entry.gbp, 6)
        step.json_valid = True          # not applicable: no JSON was requested
        ExecutionTrace.finish_agent(step, started_perf=started_perf,
                                    status=StepStatus.PENDING)
        return result.text, step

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

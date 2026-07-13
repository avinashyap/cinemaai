"""Agent runtime base. An agent = name + prompt template + payload schema.

Stateless: everything arrives in the Brief, everything leaves in the
Deliverable. Retry-then-escalate discipline per the model-routing skill:
one same-tier retry on parse/validation failure, then raise for the
orchestrator to decide.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Type

from pydantic import BaseModel, ValidationError

from ..contracts.envelope import Brief, Deliverable, Cost
from ..core.config import Config
from ..core.costs import CostLedger
from ..core.llm import LLMProvider, extract_json

PROMPTS_DIR = Path(__file__).parent / "prompts"


class AgentError(RuntimeError):
    pass


class Agent:
    name: str = "agent"
    payload_model: Type[BaseModel] = BaseModel

    def __init__(self, config: Config, provider: LLMProvider, ledger: CostLedger):
        self.config = config
        self.provider = provider
        self.ledger = ledger

    # ------------------------------------------------------------ prompting
    def system_prompt(self) -> str:
        tmpl = (PROMPTS_DIR / f"{self.name}.md").read_text()
        # MockProvider routes on this prefix; harmless to real models.
        return f"{self.name} | {tmpl}"

    def user_prompt(self, brief: Brief) -> str:
        schema = json.dumps(self.payload_model.model_json_schema(), indent=1)
        return (
            f"OBJECTIVE:\n{brief.objective}\n\n"
            f"CONTEXT:\n{json.dumps(brief.context, indent=1, default=str)}\n\n"
            f"CONSTRAINTS:\n{brief.constraints.model_dump_json(indent=1)}\n\n"
            f"REQUIRED OUTPUT: {brief.required_output}\n"
            f"GATE THIS FACES: {brief.gate}\n\n"
            "Respond with ONLY a JSON object valid against this schema "
            "(no prose before or after):\n" + schema
        )

    # ---------------------------------------------------------------- run
    def run(self, brief: Brief) -> Deliverable:
        model = self.config.model_for(self.name)
        retries = self.config.iteration_limits.get("same_tier_retries", 1)
        max_tokens = self.config.get("models.max_output_tokens", 4096)
        system, user = self.system_prompt(), self.user_prompt(brief)
        last_err: Exception | None = None

        for attempt in range(retries + 1):
            result = self.provider.complete(model=model, system=system,
                                            user=user, max_tokens=max_tokens)
            self.ledger.record_llm(self.name, model, result.tokens_in,
                                   result.tokens_out,
                                   note=f"{brief.brief_id} attempt {attempt}")
            try:
                payload = self.payload_model.model_validate(extract_json(result.text))
                return Deliverable(
                    brief_ref=brief.brief_id, from_agent=self.name,
                    output=payload.model_dump(by_alias=True),
                    rationale=payload.model_dump(by_alias=True).get(
                        "rationale", f"{self.name} output for {brief.objective[:80]}"),
                    cost=Cost(tokens_in=result.tokens_in,
                              tokens_out=result.tokens_out),
                )
            except (ValueError, ValidationError) as err:
                last_err = err
                user = (user + "\n\nYour previous response failed validation:\n"
                        f"{err}\nReturn corrected JSON only.")
        raise AgentError(f"{self.name}: output invalid after {retries + 1} attempts: {last_err}")

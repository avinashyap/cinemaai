"""Two-stage Research synthesis: REASON, then FORMAT.

Why this exists
---------------
The single-call Research Agent was asked to do two jobs that pull against each
other in the same token budget:

  1. THINK — find non-obvious emotional opportunities, anchor them to artefacts
     and verbatims, judge provenance honestly. This is the agent's entire value
     and it wants room to breathe.
  2. SERIALISE — emit a 6-model nested object, every finding carrying five
     fields, every enum spelled exactly, every brace closed.

Doing both at once produced the M3.1 failure mode: the model spends its budget
reasoning (correctly — that is what research/v2.0 tells it to do), reaches the
ceiling somewhere inside `emotional_opportunities`, and the object never closes.
The output was not badly formatted. It was *unfinished*. Every downstream
symptom -- "invalid JSON", retry exhaustion, timeouts -- follows from that.

The fix is to stop making one call do both.

  STAGE 1 (reason)     — MEDIUM, temp 0.3, NO schema, NO JSON. Write the dossier
                         as prose under fixed headings. Cannot fail validation,
                         because nothing is being validated. All the intelligence
                         lives here, and it is exactly the intelligence that
                         research/v2.0 already produces well.
  STAGE 2 (transcribe) — TINY, temp 0.0. Given the prose, emit the JSON. It
                         invents nothing, judges nothing, and drops nothing; it
                         is a typist with a schema. Deterministic, cheap, and
                         very hard to get wrong.

Creative quality is preserved because stage 1 IS the current prompt, unchanged
in intent. Reliability improves because the call that can fail no longer has to
think, and the call that thinks can no longer fail.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..contracts.envelope import Brief, ProjectRef
from ..contracts.research import ResearchDossier
from ..core.config import Config
from ..observability.trace import AgentStep
from .roster import ResearchAgent, ResearchFormatterAgent


@dataclass
class SynthesisResult:
    dossier: ResearchDossier
    steps: list[AgentStep]
    notes: str = ""            # the stage-1 prose, kept for the audit trail


class ResearchSynthesis:
    """Runs REASON -> FORMAT and returns a validated dossier."""

    def __init__(self, *, config: Config, researcher: ResearchAgent,
                 formatter: ResearchFormatterAgent) -> None:
        self._config = config
        self._researcher = researcher
        self._formatter = formatter
        self._enabled = bool(
            config.get("research.two_stage_synthesis", True))

    def run(self, brief: Brief, project: ProjectRef) -> SynthesisResult:
        """Produce the dossier.

        When two-stage synthesis is disabled the agent falls back to the single
        direct call, so this change is reversible from config alone and the old
        path stays exercised.
        """
        if not self._enabled:
            dossier, step = self._researcher.run(brief)
            assert isinstance(dossier, ResearchDossier)
            return SynthesisResult(dossier=dossier, steps=[step])

        notes, reason_step = self._reason(brief)
        dossier, format_step = self._format(brief, project, notes)
        return SynthesisResult(dossier=dossier,
                               steps=[reason_step, format_step],
                               notes=notes)

    # ------------------------------------------------------------- internals
    def _reason(self, brief: Brief) -> tuple[str, AgentStep]:
        """Stage 1: think in prose. No schema, no JSON, nothing to violate."""
        return self._researcher.run_unstructured(brief)

    def _format(self, brief: Brief, project: ProjectRef,
                notes: str) -> tuple[ResearchDossier, AgentStep]:
        """Stage 2: transcribe the prose into the frozen contract."""
        format_brief = Brief(
            to="research_format", project=project,
            objective=("Transcribe the research notes below into the "
                       "ResearchDossier contract. Do not add, remove, judge or "
                       "improve any content — you are a typist, not a "
                       "researcher."),
            context={"research_notes": notes,
                     "allowed_urls": sorted(brief.context.get(
                         "allowed_urls", []) or []),
                     "search_enabled": brief.context.get(
                         "search_enabled", False)},
            gate=brief.gate, required_output="ResearchDossier JSON",
            constraints=brief.constraints)
        dossier, step = self._formatter.run(format_brief)
        assert isinstance(dossier, ResearchDossier)
        return dossier, step

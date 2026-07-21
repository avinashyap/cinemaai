"""Atlas — the central orchestrator.

Atlas owns every request entering the system. It plans the mission, consults
memory, and only reaches for an external model when nothing cheaper will do:

    Memory → Knowledge → Tools → Reasoning → LLM → Response

Two responsibilities, deliberately separate:

  `orchestrate()`  builds the mission plan — who wakes, who leads, what was
                   consulted. A pure function of the utterance, and a
                   byte-for-byte match with engine.js's plan.

  `run_turn()`     resolves the turn — decides the route, replays from memory
                   or streams from a model, records the outcome.

Keeping the plan pure is what makes migration verifiable: the same input must
produce the same plan in both orchestrators, and `scripts/verify_atlas_parity`
asserts exactly that against the live JavaScript.
"""
from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

from ..memory import MemoryManager
from .decisions import DecisionTrace, Route, Verdict
from .policy import MemoryDecisionEngine, PolicyConfig
from .prompts import compose_atlas_prompt, compose_specialist_prompt
from .reasoning import (Communication, Reasoning, Retrieval, Selection,
                        Synthesis, brief_for)
from .roster import MISSIONS, OWNER_IDX, SPECIALISTS

log = logging.getLogger("cinemaai.atlas")

#: Signature of the streaming function Atlas is given. Kept as a parameter
#: rather than an import so Atlas never depends on the HTTP layer or on a
#: particular vendor — the same orchestrator runs in tests with a fake.
StreamFn = Callable[[dict], AsyncIterator[str]]


class Atlas:
    """The decision engine in front of every model call."""

    def __init__(self, memory: MemoryManager,
                 stream_fn: StreamFn | None = None,
                 policy: PolicyConfig | None = None) -> None:
        self.memory = memory
        self.stream_fn = stream_fn
        self.decisions = MemoryDecisionEngine(memory, policy)
        self._mission_cursor = 0

    # --------------------------------------------------------------- planning
    def orchestrate(self, utterance: str) -> dict[str, Any]:
        """Build the mission plan. Pure — no I/O, no model, no memory."""
        scored = Reasoning.classify(utterance)
        docs, _authority = Retrieval.select(scored)
        engaged, primary, owners = Selection.choose(docs)
        edges = Communication.edges(engaged)

        titles: list[str] = []
        for doc in docs:
            if doc.entry.title not in titles:
                titles.append(doc.entry.title)
        if not titles:
            titles = ["Marketing Operating System", "Creative Standards"]

        briefs = {engaged[i]: brief_for(owners[i], docs)
                  for i in range(len(engaged))}

        return {
            "userText": utterance,
            "engaged": engaged,
            "primary": primary,
            "edges": edges,
            "briefs": briefs,
            "atlas": Synthesis.respond(owners),
            "sources": titles,
            "domains": owners,
        }

    def next_mission(self) -> str:
        mission = MISSIONS[self._mission_cursor % len(MISSIONS)]
        self._mission_cursor += 1
        return mission

    # -------------------------------------------------------------- the turn
    async def run_turn(self, utterance: str, *,
                       session_id: str | None = None,
                       project: str | None = None,
                       allow_memory_answer: bool = True,
                       ) -> AsyncIterator[dict[str, Any]]:
        """Resolve one turn, yielding events as the decision unfolds.

        Yields dicts rather than SSE frames so the same generator can serve
        HTTP, a WebSocket, a test, or an in-process caller.
        """
        trace = DecisionTrace(utterance=utterance)
        plan = self.orchestrate(utterance)

        yield {"type": "plan", "plan": _plan_wire(plan)}

        # ---- 1. Memory ----------------------------------------------------
        hits = await self.decisions.gather(utterance, trace)

        replay = None
        if allow_memory_answer:
            replay = self.decisions.can_answer_from_memory(
                utterance, hits, trace)
        else:
            trace.step("Can memory answer this outright?", Verdict.SKIPPED,
                       detail="caller requested a fresh answer")

        if replay is not None:
            answer = (replay.record.payload or {}).get("atlasText") or ""
            trace.route = Route.MEMORY
            trace.llm_calls_avoided += 1
            # Streamed in one frame: the client's SSE reader is identical
            # either way, so a replayed answer needs no special handling.
            yield {"type": "token", "token": answer}
            yield {"type": "done", "full": answer,
                   "route": Route.MEMORY.value,
                   "trace": trace.to_dict()}
            log.info("atlas turn %s", trace.summary())
            return

        # ---- 2. Context for the model -------------------------------------
        context = self.decisions.context_for(utterance, hits, trace)

        # ---- 3. Is a model actually reachable? ----------------------------
        if self.stream_fn is None:
            # No model configured. The deterministic synthesis is a real
            # answer, not an error — this is the documented no-key mode.
            trace.route = Route.TEMPLATE
            trace.llm_calls_avoided += 1
            trace.step("Is an external model available?", Verdict.MISS,
                       detail="no provider configured; using deterministic "
                              "synthesis")
            answer = plan["atlas"]
            yield {"type": "token", "token": answer}
            # Persisted like any other turn. Without this, memory never
            # accumulates in the no-key demo mode, so the memory-first policy
            # can never engage and the whole decision engine looks inert.
            await self._remember(utterance, answer, plan,
                                 session_id=session_id, project=project)
            yield {"type": "done", "full": answer,
                   "route": Route.TEMPLATE.value, "trace": trace.to_dict()}
            log.info("atlas turn %s", trace.summary())
            return

        trace.step("Is an external model required?", Verdict.HIT,
                   detail="memory could not answer; calling the model")

        # ---- 4. LLM -------------------------------------------------------
        request = compose_atlas_prompt(
            plan,
            memories=[{"ts": h.record.ts,
                       "summary": (h.record.payload or {}).get("summary")
                       or h.record.text}
                      for h in context],
        )

        trace.route = Route.LLM
        trace.llm_calls += 1
        started = time.perf_counter()
        full = ""
        first_token_ms: float | None = None

        try:
            async for token in self.stream_fn(request):
                if first_token_ms is None:
                    first_token_ms = (time.perf_counter() - started) * 1000
                full += token
                yield {"type": "token", "token": token}
        except Exception as exc:  # noqa: BLE001 — must degrade, never 500
            log.exception("atlas: model stream failed")
            trace.step("Did the model respond?", Verdict.MISS,
                       detail=str(exc))
            # Fall back to deterministic synthesis rather than failing the
            # turn — the user gets an answer and the UI keeps its pacing.
            if not full:
                trace.route = Route.TEMPLATE
                full = plan["atlas"]
                yield {"type": "token", "token": full}

        trace.step("Did the model respond?", Verdict.HIT,
                   detail=f"{len(full)} chars",
                   ms=first_token_ms or 0.0,
                   data={"firstTokenMs": round(first_token_ms or 0.0, 1)})

        # ---- 5. Remember --------------------------------------------------
        await self._remember(utterance, full, plan,
                             session_id=session_id, project=project)

        yield {"type": "done", "full": full, "route": trace.route.value,
               "trace": trace.to_dict()}
        log.info("atlas turn %s", trace.summary())

    async def _remember(self, utterance: str, answer: str, plan: dict, *,
                        session_id: str | None,
                        project: str | None) -> None:
        """Persist a completed turn.

        Always after the response, never before: persistence must not sit on
        the user's critical path. A failure here is logged and swallowed — the
        user already has their answer, and losing one memory must not surface
        as a failed turn.
        """
        if not answer:
            return
        try:
            await self.memory.conversation.remember_turn(
                session_id=session_id,
                user_text=utterance,
                atlas_text=answer,
                executives=[SPECIALISTS[i].name for i in plan["engaged"]],
                project=project,
                summary=_summarize(answer),
            )
        except Exception:  # noqa: BLE001
            log.exception("atlas: failed to persist turn")

    # -------------------------------------------------------------- helpers
    def specialist_prompt(self, idx: int, utterance: str,
                          skill: str | None = None) -> str:
        return compose_specialist_prompt(idx, utterance, skill)


def _summarize(text: str) -> str:
    import re
    return " ".join(re.split(r"(?<=[.!?])\s+", text or "")[:2])[:240]


def _plan_wire(plan: dict) -> dict:
    """Plan in the shape the browser's engine already produces.

    Brief keys are stringified because JSON object keys are strings; the
    JavaScript side indexes them the same way.
    """
    return {
        "userText": plan["userText"],
        "engaged": plan["engaged"],
        "primary": plan["primary"],
        "edges": plan["edges"],
        "briefs": {str(k): v for k, v in plan["briefs"].items()},
        "atlas": plan["atlas"],
        "sources": plan["sources"],
        "domains": plan["domains"],
    }

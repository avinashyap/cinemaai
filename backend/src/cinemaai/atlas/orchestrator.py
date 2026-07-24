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
import re
import time
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Any

from ..memory import MemoryManager
from . import agency, deliverable, identity, narration
from .decisions import DecisionTrace, Route, Verdict
from .intent import Mode
from .intent import classify as classify_intent
from .policy import MemoryDecisionEngine, PolicyConfig
from .project import Project, ProjectStore, Stage, StrategySection
from .research import human_response, research_correction
from .prompts import (compose_atlas_prompt, compose_conversation_prompt,
                      compose_knowledge_prompt, compose_specialist_prompt,
                      conversation_fallback)
from .reasoning import (Communication, Reasoning, Retrieval, Selection,
                        Synthesis, brief_for)
from .roster import MISSIONS, OWNER_IDX, OWNER_TO_NAME, SPECIALISTS

#: Deterministic approval-gate signal. Keyword-based rather than NLP-guessed
#: because a wrong guess here either ships an unapproved concept to production
#: or silently discards feedback — both worse than asking once more.
_APPROVE_RE = re.compile(
    r"\b(approve[d]?|looks?\s+good|go\s+ahead|proceed|ship\s+it|love\s+it|"
    r"let'?s\s+do\s+it|sounds?\s+good|that'?s?\s+it|perfect|great\s*,?\s*go|"
    r"yes\b.*\b(go|proceed|approve))\b", re.I)
_REVISE_RE = re.compile(
    r"\b(chang\w*|revis\w*|redo|re-?do|different|not\s+quite|try\s+again|"
    r"adjust\w*|tweak\w*|rework\w*|fix\w*|instead|rather)\b", re.I)

log = logging.getLogger("cinemaai.atlas")

#: Signature of the streaming function Atlas is given. Kept as a parameter
#: rather than an import so Atlas never depends on the HTTP layer or on a
#: particular vendor — the same orchestrator runs in tests with a fake.
StreamFn = Callable[[dict], AsyncIterator[str]]


class Atlas:
    """The decision engine in front of every model call."""

    def __init__(self, memory: MemoryManager,
                 stream_fn: StreamFn | None = None,
                 policy: PolicyConfig | None = None,
                 emit: Callable[[dict], None] | None = None) -> None:
        self.memory = memory
        self.stream_fn = stream_fn
        self.decisions = MemoryDecisionEngine(memory, policy)
        #: Publishes orchestration events to whatever is listening. Injected
        #: rather than imported so Atlas stays independent of the HTTP layer;
        #: a None emitter makes every publish a no-op.
        self.emit = emit
        #: Whether a real creative task produces a full multi-section deliverable
        #: (the Phase 5 experience) or a single synthesized reply. On by default;
        #: tests that only care about routing turn it off.
        self.produce_deliverables = True
        #: The Phase 6 default: a real production task becomes a staged
        #: Project with an approval gate, rather than resolving in one turn.
        #: Off switches back to the single-turn `_run_deliverable` path.
        self.use_agency_workflow = True
        self.projects = ProjectStore()
        self._mission_cursor = 0

    def _narrate(self, narration, turn_id: str | None = None) -> None:
        """Publish one narration event. Never raises into the turn.

        A broken subscriber must not be able to fail a user's request, so
        failures here are swallowed deliberately.
        """
        if self.emit is None:
            return
        try:
            self.emit(narration.to_event(turn_id))
        except Exception:  # noqa: BLE001
            log.debug("atlas: event emit failed", exc_info=True)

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
                       project_action: str | None = None,
                       ) -> AsyncIterator[dict[str, Any]]:
        """Resolve one turn, yielding events as the decision unfolds.

        Yields dicts rather than SSE frames so the same generator can serve
        HTTP, a WebSocket, a test, or an in-process caller.
        """
        # Scopes every event this turn publishes. Two turns in flight at once
        # would otherwise interleave into one stream where each line is true
        # but the sequence is not.
        turn_id = uuid.uuid4().hex[:12]
        trace = DecisionTrace(utterance=utterance)

        # ---- -1. Is a project paused, waiting on THIS reply? --------------
        # Once a concept is on the table, a reply from this session normally
        # means "about that concept" (approve / request changes) until it is
        # resolved. The ONE exception: a clear, brand-new creative brief. A user
        # who types a fresh "Create a launch film…" wants a new concept, not to
        # be trapped answering an earlier one they may no longer even see (e.g.
        # after a reload lost the on-screen concept window). So a genuinely new
        # EXECUTION request abandons the pending concept and starts fresh; every
        # short reply ("approve", "make it bolder"), an explicit button action,
        # and the revision-feedback stage still stay with the pending project.
        if self.use_agency_workflow:
            pending = self.projects.awaiting_input(session_id)
            if pending is not None:
                is_new_brief = (
                    pending.stage is Stage.CONCEPT_REVIEW
                    and project_action is None
                    and classify_intent(utterance).mode is Mode.EXECUTION
                )
                if is_new_brief:
                    self.projects.clear(session_id)   # abandon the old concept
                else:
                    async for event in self._continue_agency_project(
                            utterance, pending, trace, turn_id,
                            session_id=session_id, project=project,
                            project_action=project_action):
                        yield event
                    return

        # ---- 0. What kind of request is this? -----------------------------
        # Before anything else, and without a model call. Greeting someone
        # should not wake six specialists or open a panel.
        intent = classify_intent(utterance)
        trace.step("What kind of request is this?", Verdict.HIT,
                   detail=f"{intent.mode.value}: {'; '.join(intent.reasons)}",
                   score=intent.confidence,
                   data=intent.to_dict())

        yield {"type": "intent", "intent": intent.to_dict()}

        # ---- 0.5. Can Atlas answer this from self-knowledge? --------------
        # Before memory, before knowledge, before any model. "Who are you",
        # "who is Mercer", "what does CinemaAI do" are recall of fixed facts,
        # not reasoning — they must never reach the cloud. Runs for every mode
        # so a misclassified identity question is still answered for free.
        known = identity.resolve(utterance)
        if known is not None:
            trace.route = Route.IDENTITY
            trace.llm_calls_avoided += 1
            trace.step("Can Atlas answer from self-knowledge?", Verdict.HIT,
                       detail=f"identity: {known.topic}",
                       data={"topic": known.topic,
                             "version": known.version})
            yield {"type": "token", "token": known.text}
            yield {"type": "done", "full": known.text,
                   "route": Route.IDENTITY.value, "trace": trace.to_dict()}
            log.info("atlas turn %s", trace.summary())
            return

        # Conversation and Knowledge are both answered by Atlas directly. Neither
        # publishes an orchestration event, so Mission Control never appears for
        # small talk or for a question — it is reserved for genuine coordination.
        if intent.is_direct_answer:
            async for event in self._run_direct(utterance, intent, trace,
                                                turn_id,
                                                session_id=session_id,
                                                project=project,
                                                allow_memory_answer=(
                                                    allow_memory_answer)):
                yield event
            return

        # A real creative task becomes a real deliverable: the team each
        # contributes a section and Atlas presents the finished piece, rather
        # than answering in one paragraph. This is the end-to-end value moment.
        if intent.mode is Mode.EXECUTION and self.stream_fn is not None:
            if self.use_agency_workflow:
                async for event in self._start_agency_project(
                        utterance, trace, turn_id,
                        session_id=session_id, project=project):
                    yield event
                return
            if self.produce_deliverables:
                async for event in self._run_deliverable(
                        utterance, trace, turn_id,
                        session_id=session_id, project=project):
                    yield event
                return

        # Acknowledged before any work begins — this is the first thing the
        # user sees, and it is true the moment it is sent.
        self._narrate(narration.received(utterance, intent.mode.value),
                      turn_id)

        plan = self.orchestrate(utterance)

        # Planning is complete in microseconds, so these fire almost together.
        # That is the honest picture: the work really is that fast, and the
        # panel is not paced to pretend otherwise.
        if plan["sources"]:
            self._narrate(narration.knowledge_consulted(plan["sources"]),
                          turn_id)
        selected = [SPECIALISTS[i].name for i in plan["engaged"]]
        lead = (SPECIALISTS[plan["primary"]].name
                if plan["primary"] is not None else None)
        self._narrate(narration.specialists_selected(selected, lead),
                      turn_id)

        yield {"type": "plan", "plan": _plan_wire(plan)}

        # ---- 1. Memory ----------------------------------------------------
        memory_started = time.perf_counter()
        hits = await self.decisions.gather(utterance, trace)
        self._narrate(narration.memory_searched(
            domains=len(self.decisions.policy.consulted_kinds),
            candidates=len(hits),
            ms=(time.perf_counter() - memory_started) * 1000), turn_id)

        replay = None
        if allow_memory_answer:
            replay = self.decisions.can_answer_from_memory(
                utterance, hits, trace)
        else:
            trace.step("Can memory answer this outright?", Verdict.SKIPPED,
                       detail="caller requested a fresh answer")

        if replay is not None:
            answer = (replay.record.payload or {}).get("atlasText") or ""
            from .policy import confidence_for
            confidence, _, _ = confidence_for(utterance, replay)
            self._narrate(narration.memory_hit(confidence), turn_id)
            trace.route = Route.MEMORY
            trace.llm_calls_avoided += 1
            # Streamed in one frame: the client's SSE reader is identical
            # either way, so a replayed answer needs no special handling.
            yield {"type": "token", "token": answer}
            self._narrate(narration.complete(
                Route.MEMORY.value, 0, 1, trace.elapsed_ms), turn_id)
            yield {"type": "done", "full": answer,
                   "route": Route.MEMORY.value,
                   "trace": trace.to_dict()}
            log.info("atlas turn %s", trace.summary())
            return

        # ---- 2. Context for the model -------------------------------------
        context = self.decisions.context_for(utterance, hits, trace)

        lead_confidence = None
        if plan["primary"] is not None:
            lead_confidence = (plan["briefs"].get(plan["primary"]) or {}).get("conf")
        self._narrate(narration.plan_ready(len(plan["engaged"]),
                                           lead_confidence), turn_id)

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
            self._narrate(narration.complete(
                Route.TEMPLATE.value, 0, 1, trace.elapsed_ms), turn_id)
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

        self._narrate(narration.model_called([]), turn_id)
        trace.route = Route.LLM
        trace.llm_calls += 1
        started = time.perf_counter()
        full = ""
        first_token_ms: float | None = None

        try:
            async for token in self.stream_fn(request):
                if first_token_ms is None:
                    first_token_ms = (time.perf_counter() - started) * 1000
                    # The first real token has arrived — the response is
                    # genuinely under way, so the panel can stand down.
                    self._narrate(narration.responding(Route.LLM.value), turn_id)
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

        self._narrate(narration.complete(
            trace.route.value, trace.llm_calls, trace.llm_calls_avoided,
            trace.elapsed_ms), turn_id)
        yield {"type": "done", "full": full, "route": trace.route.value,
               "trace": trace.to_dict()}
        log.info("atlas turn %s", trace.summary())

    async def _run_deliverable(self, utterance: str, trace, turn_id: str, *,
                               session_id: str | None,
                               project: str | None
                               ) -> AsyncIterator[dict[str, Any]]:
        """Produce a deliverable through SEQUENTIAL specialist handoffs.

        Atlas acknowledges, then goes quiet: a lead is chosen, the lead's
        genuinely-required collaborators work one at a time, Vale reviews, and
        Atlas returns to present. During the work Atlas emits no narration lines
        — the galaxy tells the story via specialist_active / atlas_returning
        events, so the user watches the organisation rather than reading logs.
        The finished deliverable is revealed only at completion.
        """
        from .skills import load_skill  # local: skills are optional/lazy

        plan = self.orchestrate(utterance)
        trace.route = Route.LLM

        # Atlas picks a LEAD (the plan's primary), and the lead pulls in only the
        # collaborators the task needs — a different sequence per task, never a
        # fixed chain. Vale always closes with the executive review.
        fallback_lead = (SPECIALISTS[plan["primary"]].owner
                         if plan["primary"] is not None else "Strategy")
        lead_domain = deliverable.choose_lead(utterance, fallback=fallback_lead)
        sequence = deliverable.build_sequence(lead_domain)
        sections = deliverable.sequence_sections(sequence)
        title, subtitle = deliverable.title_for(utterance)
        work = deliverable.Deliverable(brief=utterance, title=title,
                                       subtitle=subtitle, sections=sections)

        # ---- Acknowledge, then go quiet ----------------------------------
        # Spoken instantly (templated, real lead name). After this, Atlas is
        # silent until he returns with the finished work.
        ack = deliverable.spoken_intro(sections)
        for token in _word_stream(ack):
            yield {"type": "token", "token": token}
        yield {"type": "plan", "plan": _plan_wire(plan)}

        # ---- Collaboration: one specialist at a time ---------------------
        prev_owner: str | None = None
        for pos, section in enumerate(sections):
            # The handoff: light travels from the previous specialist (or Atlas)
            # to this one, who becomes the sole active focus. The frontend cycles
            # the status lines while the real work runs.
            self._emit_raw({
                "type": "atlas_specialist_active",
                "payload": {
                    "owner": section.owner, "role": section.role,
                    "domain": section.domain, "title": section.title,
                    "from": prev_owner, "index": pos, "total": len(sections),
                    "isReview": section.is_review,
                    "statuses": deliverable.status_lines_for(section.domain),
                },
            }, turn_id)

            if section.is_review:
                request = deliverable.compose_review_prompt(utterance, sections)
            else:
                idx = OWNER_IDX.get(section.domain)
                skill = load_skill(section.domain) if idx is not None else None
                request = deliverable.compose_section_prompt(
                    section, utterance, skill=skill)

            body = ""
            try:
                async for token in self.stream_fn(request):
                    body += token
            except Exception:  # noqa: BLE001 — one section must never sink the whole
                log.exception("deliverable: section %s failed", section.owner)
            body = body.strip()
            if not body:
                body = (deliverable.review_fallback(sections) if section.is_review
                        else deliverable.section_fallback(section))
                section.fallback = True
            section.body = body
            trace.llm_calls += 1
            prev_owner = section.owner

        # ---- Atlas returns -----------------------------------------------
        # The pulse comes home; Atlas becomes the focus again and only now speaks.
        self._emit_raw({"type": "atlas_returning",
                        "payload": {"from": prev_owner}}, turn_id)

        summary = ""
        try:
            async for token in self.stream_fn(
                    deliverable.compose_framing_prompt(utterance, sections)):
                summary += token
        except Exception:  # noqa: BLE001
            log.exception("deliverable: framing failed")
        summary = summary.strip() or deliverable.framing_fallback(
            utterance, sections)
        work.summary = summary
        trace.llm_calls += 1

        for token in _word_stream(summary):
            yield {"type": "token", "token": token}

        # ---- Presentation: revealed only now, in full --------------------
        self._emit_raw({"type": "atlas_deliverable_complete",
                        "payload": {"deliverable": work.to_dict()}}, turn_id)

        await self._remember(utterance, f"{ack} {summary}", plan,
                             session_id=session_id, project=project)

        yield {"type": "done", "full": f"{ack} {summary}",
               "route": Route.LLM.value,
               "deliverable": work.to_dict(), "trace": trace.to_dict()}
        log.info("atlas deliverable '%s' lead=%s seq=%s %s",
                 title, lead_domain, "→".join(s.owner for s in sections),
                 trace.summary())

    # ------------------------------------------------------- agency workflow
    def _specialist_for(self, owner: str) -> tuple[str, str]:
        for spec in SPECIALISTS:
            if spec.owner == owner:
                return spec.name, spec.role
        return OWNER_TO_NAME.get(owner, owner), owner

    def _emit_specialist_active(self, turn_id: str, *, owner: str,
                                title: str, prev_owner: str | None,
                                index: int, total: int,
                                is_review: bool = False) -> None:
        name, role = self._specialist_for(owner)
        self._emit_raw({
            "type": "atlas_specialist_active",
            "payload": {
                "owner": name, "role": role, "domain": owner, "title": title,
                "from": prev_owner, "index": index, "total": total,
                "isReview": is_review,
                "statuses": deliverable.status_lines_for(owner),
            },
        }, turn_id)

    async def _start_agency_project(self, utterance: str, trace, turn_id: str,
                                    *, session_id: str | None,
                                    project: str | None
                                    ) -> AsyncIterator[dict[str, Any]]:
        """Stage 1 + Stage 2, in one turn: discovery, then a creative concept,
        then Atlas stops and presents it. Nothing proceeds to production until
        the user approves it — that happens on a LATER turn, resumed by
        `_continue_agency_project`.
        """
        plan = self.orchestrate(utterance)
        trace.route = Route.LLM

        proj = Project(id=uuid.uuid4().hex[:10], session_id=session_id,
                       brief=utterance)

        ack = ("Got it. I'm assembling the right team — Mercer and Ines will "
               "dig into this first, then Nova will shape the concept.")
        for token in _word_stream(ack):
            yield {"type": "token", "token": token}
        yield {"type": "plan", "plan": _plan_wire(plan)}

        # ---- Stage 1: Discovery (Mercer leads, Ines supports) -------------
        discovery_owners = ["Strategy", "Marketing"]
        prev_owner: str | None = None
        for pos, owner in enumerate(discovery_owners):
            self._emit_specialist_active(
                turn_id, owner=owner, title="Discovery & Strategy",
                prev_owner=prev_owner, index=pos,
                total=len(discovery_owners) + 1)
            body = ""
            try:
                async for token in self.stream_fn(
                        agency.compose_strategy_prompt(utterance, owner)):
                    body += token
            except Exception:  # noqa: BLE001
                log.exception("agency: discovery %s failed", owner)
            body = body.strip()
            fallback = not body
            if fallback:
                body = agency.strategy_fallback(owner)
            name, role = self._specialist_for(owner)
            proj.strategy.append(StrategySection(
                owner=name, role=role, title="Discovery & Strategy",
                body=body, fallback=fallback))
            trace.llm_calls += 1
            prev_owner = owner

        # ---- Stage 2: Creative Concept (Nova leads) ------------------------
        self._emit_specialist_active(
            turn_id, owner="Creative", title="Creative Concept",
            prev_owner=prev_owner, index=len(discovery_owners),
            total=len(discovery_owners) + 1)
        concept_text = ""
        try:
            async for token in self.stream_fn(
                    agency.compose_concept_prompt(utterance, proj.strategy)):
                concept_text += token
        except Exception:  # noqa: BLE001
            log.exception("agency: concept generation failed")
        trace.llm_calls += 1
        proj.concept = (agency.parse_concept(concept_text)
                        if concept_text.strip() else agency.concept_fallback())
        proj.stage = Stage.CONCEPT_REVIEW
        self.projects.set(proj)

        # ---- Atlas returns and presents — then goes quiet ------------------
        self._emit_raw({"type": "atlas_returning",
                        "payload": {"from": "Creative"}}, turn_id)
        closing = ("Here's where we've landed. Take a look — approve it and "
                   "we move straight into production, or tell me what to "
                   "change.")
        for token in _word_stream(closing):
            yield {"type": "token", "token": token}

        self._emit_raw({"type": "atlas_project_awaiting_approval",
                        "payload": {"project": proj.to_dict()}}, turn_id)

        full = f"{ack} {closing}"
        proj.remember_turn(utterance, full)
        self.projects.set(proj)
        await self._remember(utterance, full, plan,
                             session_id=session_id, project=project)

        yield {"type": "done", "full": full, "route": Route.LLM.value,
               "project": proj.to_dict(), "trace": trace.to_dict()}
        log.info("agency project %s started, awaiting approval %s",
                 proj.id, trace.summary())

    async def _continue_agency_project(self, utterance: str, proj: Project,
                                       trace, turn_id: str, *,
                                       session_id: str | None,
                                       project: str | None,
                                       project_action: str | None,
                                       ) -> AsyncIterator[dict[str, Any]]:
        trace.route = Route.LLM
        if proj.stage is Stage.REVISING_CONCEPT:
            signal = "revise_with_feedback"
        elif project_action == "approve":
            signal = "approve"
        elif project_action == "request_changes":
            signal = "revise"
        elif _APPROVE_RE.search(utterance or "") and not _REVISE_RE.search(utterance or ""):
            signal = "approve"
        elif _REVISE_RE.search(utterance or ""):
            # A user very often states the change in the same breath ("looks
            # good but make it more energetic") rather than waiting to be
            # asked. A bare cue ("change it" / a button click with no text)
            # still gets the clarifying question; anything with real content
            # is treated as the feedback itself, saving a redundant round trip.
            signal = ("revise_with_feedback"
                      if len((utterance or "").split()) >= 5 else "revise")
        else:
            signal = "ambiguous"

        if signal == "ambiguous":
            reply = ("Just to be clear — should I move ahead with this "
                     "concept as it is, or is there something you'd like "
                     "changed first?")
            for token in _word_stream(reply):
                yield {"type": "token", "token": token}
            proj.remember_turn(utterance, reply)
            self.projects.set(proj)
            await self._remember(utterance, reply, {"engaged": []},
                                 session_id=session_id, project=project)
            yield {"type": "done", "full": reply, "route": Route.LLM.value,
                   "project": proj.to_dict(), "trace": trace.to_dict()}
            return

        if signal == "revise":
            proj.stage = Stage.REVISING_CONCEPT
            self.projects.set(proj)
            # A dedicated Anthropic call, grounded in this project's own
            # conversation history, so Atlas sounds like it actually heard
            # the person BEFORE any specialist is touched — not a canned
            # acknowledgment. Falls back to the plain line only if the call
            # itself fails (no key configured, network error, etc).
            try:
                reply = await human_response(utterance, proj.brief, proj.history)
            except Exception:  # noqa: BLE001
                log.exception("agency: human response for request-changes failed")
                reply = "No problem — what would you like me to change?"
            for token in _word_stream(reply):
                yield {"type": "token", "token": token}
            proj.remember_turn(utterance, reply)
            self.projects.set(proj)
            await self._remember(utterance, reply, {"engaged": []},
                                 session_id=session_id, project=project)
            yield {"type": "done", "full": reply, "route": Route.LLM.value,
                   "project": proj.to_dict(), "trace": trace.to_dict()}
            return

        if signal == "revise_with_feedback":
            # Same rule: Atlas responds like a person, grounded in this
            # project's conversation so far, BEFORE Mercer/Nova are handed
            # anything. This is deliberately a separate step from the
            # research below — one is "did I hear you," the other is
            # "did I get the fact right."
            try:
                ack = await human_response(utterance, proj.brief, proj.history)
            except Exception:  # noqa: BLE001
                log.exception("agency: human response for revision failed")
                ack = "Got it — let me get this to the team."
            for token in _word_stream(ack):
                yield {"type": "token", "token": token}

            self._emit_specialist_active(
                turn_id, owner="Strategy", title="Verifying Your Correction",
                prev_owner=None, index=0, total=2)
            research_finding: str | None = None
            try:
                research_finding = await research_correction(
                    utterance, proj.brief,
                    proj.concept.summary if proj.concept else "")
            except Exception:  # noqa: BLE001
                log.exception("agency: correction research failed")
            if research_finding:
                proj.strategy = [
                    s for s in proj.strategy if s.title != "Correction Research"
                ] + [StrategySection(
                    owner="Mercer", role="Strategy Director",
                    title="Correction Research", body=research_finding)]
                self.projects.set(proj)

            self._emit_specialist_active(
                turn_id, owner="Creative", title="Revising the Concept",
                prev_owner="Strategy", index=1, total=2)
            concept_text = ""
            try:
                async for token in self.stream_fn(
                        agency.compose_concept_revision_prompt(
                            proj.brief, proj.concept, utterance,
                            research_finding=research_finding)):
                    concept_text += token
            except Exception:  # noqa: BLE001
                log.exception("agency: concept revision failed")
            trace.llm_calls += 1
            revision_no = (proj.concept.revision + 1) if proj.concept else 1
            proj.concept = (
                agency.parse_concept(concept_text, revision=revision_no)
                if concept_text.strip() else agency.concept_fallback())
            proj.stage = Stage.CONCEPT_REVIEW
            self.projects.set(proj)

            self._emit_raw({"type": "atlas_returning",
                            "payload": {"from": "Creative"}}, turn_id)
            closing = "Here's the revised concept — take another look."
            for token in _word_stream(closing):
                yield {"type": "token", "token": token}
            self._emit_raw({"type": "atlas_project_awaiting_approval",
                            "payload": {"project": proj.to_dict()}}, turn_id)
            full = f"{ack} {closing}"
            proj.remember_turn(utterance, full)
            self.projects.set(proj)
            await self._remember(utterance, full, {"engaged": []},
                                 session_id=session_id, project=project)
            yield {"type": "done", "full": full, "route": Route.LLM.value,
                   "project": proj.to_dict(), "trace": trace.to_dict()}
            return

        # signal == "approve" — Stage 3, 4, 5 in this one turn.
        async for event in self._run_production_and_delivery(
                proj, trace, turn_id, session_id=session_id, project=project):
            yield event

    async def _run_production_and_delivery(self, proj: Project, trace,
                                           turn_id: str, *,
                                           session_id: str | None,
                                           project: str | None,
                                           ) -> AsyncIterator[dict[str, Any]]:
        """Stage 3 (Koto produces), Stage 4 (Vale reviews, internally), and
        Stage 5 (Atlas delivers) — all in the turn where the user approves.
        """
        ack = "Great — moving into production."
        for token in _word_stream(ack):
            yield {"type": "token", "token": token}

        # ---- Stage 3: Production (Koto leads) ------------------------------
        self._emit_specialist_active(
            turn_id, owner="Production", title="Production Package",
            prev_owner=None, index=0, total=2)
        production_text = ""
        try:
            async for token in self.stream_fn(
                    agency.compose_production_prompt(proj.brief, proj.concept)):
                production_text += token
        except Exception:  # noqa: BLE001
            log.exception("agency: production generation failed")
        trace.llm_calls += 1
        proj.production = (agency.parse_production(production_text)
                           if production_text.strip()
                           else agency.production_fallback())
        proj.stage = Stage.REVIEW

        # ---- Stage 4: Quality Review (Vale, internal) ----------------------
        self._emit_specialist_active(
            turn_id, owner="Client Success", title="Quality Review",
            prev_owner="Production", index=1, total=2, is_review=True)
        review_text = ""
        try:
            async for token in self.stream_fn(
                    agency.compose_production_review_prompt(
                        proj.brief, proj.production)):
                review_text += token
        except Exception:  # noqa: BLE001
            log.exception("agency: production review failed")
        trace.llm_calls += 1
        proj.review_notes = review_text.strip() or agency.production_review_fallback()

        # ---- Stage 5: Atlas delivers ---------------------------------------
        proj.stage = Stage.DELIVERED
        self.projects.set(proj)
        self._emit_raw({"type": "atlas_returning",
                        "payload": {"from": "Client Success"}}, turn_id)

        closing = ""
        try:
            async for token in self.stream_fn(
                    agency.compose_agency_delivery_prompt(
                        proj.brief, proj.concept, proj.production)):
                closing += token
        except Exception:  # noqa: BLE001
            log.exception("agency: delivery closing failed")
        trace.llm_calls += 1
        closing = closing.strip() or agency.agency_delivery_fallback(proj.production)

        for token in _word_stream(closing):
            yield {"type": "token", "token": token}

        self._emit_raw({"type": "atlas_project_delivered",
                        "payload": {"project": proj.to_dict()}}, turn_id)

        full = f"{ack} {closing}"
        await self._remember(proj.brief, full, {"engaged": []},
                             session_id=session_id, project=project)

        yield {"type": "done", "full": full, "route": Route.LLM.value,
               "project": proj.to_dict(), "trace": trace.to_dict()}
        log.info("agency project %s delivered, %d shots %s", proj.id,
                 len(proj.production.shots), trace.summary())

    def _emit_raw(self, event: dict, turn_id: str | None = None) -> None:
        """Publish a pre-formed bus event (deliverable events carry no `line`)."""
        if self.emit is None:
            return
        try:
            payload = dict(event.get("payload") or {})
            if turn_id:
                payload["turnId"] = turn_id
            self.emit({"type": event["type"], "payload": payload})
        except Exception:  # noqa: BLE001
            log.debug("atlas: raw emit failed", exc_info=True)

    async def _run_direct(self, utterance: str, intent, trace,
                          turn_id: str, *, session_id: str | None,
                          project: str | None,
                          allow_memory_answer: bool = True
                          ) -> AsyncIterator[dict[str, Any]]:
        """Atlas answering by himself — conversation or knowledge.

        Nothing is published to the orchestration bus, so Mission Control never
        opens. No specialists engage and no plan is built: neither "good
        morning" nor "what is Docker" is coordination work.

        The two modes differ in what informs the answer:
          CONVERSATION  nothing. No memory is consulted; none of it would
                        improve a greeting, and the sweep would only add
                        latency to the one reply that must feel instant.
          KNOWLEDGE     memory is consulted quietly. A question asked twice
                        should be answered instantly the second time, and
                        earlier discussion often bears on it — but the user is
                        never shown a panel for it.
        """
        is_knowledge = intent.mode is Mode.KNOWLEDGE
        trace.route = Route.KNOWLEDGE if is_knowledge else Route.CONVERSATION

        context: list = []
        if is_knowledge:
            hits = await self.decisions.gather(utterance, trace)
            if allow_memory_answer:
                replay = self.decisions.can_answer_from_memory(
                    utterance, hits, trace)
                if replay is not None:
                    answer = (replay.record.payload or {}).get("atlasText") or ""
                    trace.route = Route.MEMORY
                    trace.llm_calls_avoided += 1
                    yield {"type": "token", "token": answer}
                    yield {"type": "done", "full": answer,
                           "route": Route.MEMORY.value,
                           "trace": trace.to_dict()}
                    log.info("atlas turn %s", trace.summary())
                    return
            context = self.decisions.context_for(utterance, hits, trace)

        if self.stream_fn is None:
            answer = ("" if is_knowledge else conversation_fallback(utterance))
            if is_knowledge:
                # There is no honest deterministic answer to "what is RAG", so
                # say that plainly rather than inventing one.
                answer = ("I can't answer that one without a model connected. "
                          "Add a provider key and ask me again.")
            trace.llm_calls_avoided += 1
            trace.step("Is an external model available?", Verdict.MISS,
                       detail="no provider configured; Atlas answered directly")
            yield {"type": "token", "token": answer}
        else:
            trace.llm_calls += 1
            request = (compose_knowledge_prompt(
                utterance,
                memories=[{"summary": (h.record.payload or {}).get("summary")
                           or h.record.text} for h in context])
                if is_knowledge else compose_conversation_prompt(utterance))
            answer = ""
            try:
                async for token in self.stream_fn(request):
                    answer += token
                    yield {"type": "token", "token": token}
            except Exception as exc:  # noqa: BLE001
                log.exception("atlas: direct stream failed")
                trace.step("Did the model respond?", Verdict.MISS,
                           detail=str(exc))
                if not answer:
                    answer = conversation_fallback(utterance)
                    yield {"type": "token", "token": answer}

        # Persisted so the session reads as one continuous conversation.
        # Harmless for recall: a greeting cannot clear the replay confidence bar
        # for a substantive question, because coverage would be near zero.
        await self._remember(utterance, answer, {"engaged": []},
                             session_id=session_id, project=project)

        yield {"type": "done", "full": answer,
               "route": trace.route.value, "trace": trace.to_dict()}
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


def _word_stream(text: str):
    """Yield a string as word-sized tokens, so spoken narration streams and the
    caption reveals naturally rather than appearing all at once."""
    parts = re.split(r"(\s+)", text)
    for part in parts:
        if part:
            yield part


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

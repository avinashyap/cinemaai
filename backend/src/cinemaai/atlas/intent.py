"""Intent classification — what kind of request is this?

Atlas decides how much machinery a request deserves BEFORE any of it runs.
Greeting someone should not wake six specialists, search five memory domains
and open a Mission Control panel.

    CONVERSATION  greetings, thanks, identity, small talk
                  → answer directly. No orchestration, no memory sweep,
                    no specialists, no panel.

    REASONING     explain, compare, analyse, research, plan
                  → Atlas actually thinks. Memory and knowledge are consulted
                    and the panel is warranted.

    EXECUTION     create, generate, build, produce
                  → full orchestration. The specialist team collaborates.

This classifier is deliberately deterministic — pattern-based, no model call.
Two reasons, and the first is not performance:

  1. A greeting must be answered instantly. Routing "hi" through a model just
     to discover it is a greeting would add the exact latency the mode exists
     to remove.
  2. Classification runs on every single request. A model call here would be
     the one unavoidable LLM call in a system whose entire premise is avoiding
     unavoidable LLM calls.

Ambiguity resolves UPWARD (toward more machinery), never down. Under-serving a
real request is a visible failure; over-serving a casual one costs a panel
flash. The only inputs routed to CONVERSATION are ones matching an explicit
conversational pattern.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum


class Mode(str, Enum):
    CONVERSATION = "conversation"
    REASONING = "reasoning"
    EXECUTION = "execution"


#: Produces an artifact. These win over everything — "thanks, now build me a
#: campaign" is execution, not gratitude.
#:
#: Every entry here must be UNAMBIGUOUSLY a production verb. Words that are
#: also common nouns in this domain — "launch", "film", "script", "edit",
#: "shoot", "campaign" — are deliberately absent: "plan the launch" and "what
#: should we charge for a launch film" are questions about work, not requests
#: to perform it, and including those nouns misrouted both.
#:
#: "make" is qualified for the same reason: bare "make" would classify "does
#: that make sense" as a production request.
_EXECUTION_VERBS = (
    "create", "generate", "produce", "build", "draft", "design", "develop",
    "storyboard", "render", "compose", "mock up", "put together",
    "make a", "make me", "make us", "make the", "make this", "make that",
    "write a", "write me", "write us", "write the", "write this",
    "turn this", "turn that", "turn it",
)

#: Requires thought but not production.
_REASONING_SIGNALS = (
    "explain", "compare", "analyse", "analyze", "research", "plan", "assess",
    "evaluate", "review", "recommend", "critique", "diagnose", "investigate",
    "summarise", "summarize", "break down", "walk me through", "why ",
    "how should", "how do we", "how would", "what should", "what's the best",
    "what is the best", "should we", "pros and cons", "options",
)

#: Whole-utterance conversational patterns. Anchored deliberately: matching
#: "thanks" anywhere would misroute "explain how thanks-giving campaigns work".
_CONVERSATION_PATTERNS = (
    # greetings
    r"^(hi|hey|hello|yo|hiya|howdy)\b",
    r"^good\s+(morning|afternoon|evening|day)\b",
    r"^(what'?s up|sup)\b",
    # gratitude
    r"^(thanks|thank you|thx|ta|cheers|much appreciated|appreciate it)\b",
    # acknowledgement
    r"^(ok|okay|k|got it|understood|sounds good|perfect|great|nice|cool|"
    r"awesome|excellent|brilliant|lovely|fine|sure|right|yep|yes|no|nope)\b",
    # farewell
    r"^(bye|goodbye|see you|later|good ?night|talk soon)\b",
    # confirmation-seeking asides — questions in form, small talk in function
    r"^(does|do) (that|this|it) make sense\b",
    r"^(makes sense|sounds right|got it thanks|understood thanks)\b",
    # small talk
    r"^how (are|r) (you|u)\b",
    r"^how'?s it going\b",
    r"^(are you|you) (there|awake|ready|listening)\b",
    # identity and capability — conversational even though they are questions
    r"^who are you\b",
    r"^what are you\b",
    r"^what can you do\b",
    r"^what do you do\b",
    r"^tell me about (yourself|you)\b",
    r"^introduce yourself\b",
    r"^what is (this|cinemaai)\b",
    r"^who is atlas\b",
)

_COMPILED_CONVERSATION = tuple(re.compile(p, re.I) for p in _CONVERSATION_PATTERNS)

#: Conversational openers stripped before re-checking, so "thanks — now what
#: should we charge?" is judged on the part that carries the request.
_LEADING_PLEASANTRY = re.compile(
    r"^\s*(hi|hey|hello|thanks|thank you|cheers|ok|okay|great|perfect|"
    r"sure|right|good morning|good afternoon|good evening)\b[\s,.!—-]*",
    re.I)

#: Beyond this many words, an utterance is doing more than making small talk
#: even if it opens with a pleasantry.
_CONVERSATION_MAX_WORDS = 8


@dataclass
class Intent:
    """A classification, with the evidence that produced it."""

    mode: Mode
    confidence: float
    reasons: list[str] = field(default_factory=list)

    @property
    def needs_orchestration(self) -> bool:
        """Whether the specialist team and Mission Control are warranted."""
        return self.mode is not Mode.CONVERSATION

    @property
    def needs_memory(self) -> bool:
        """Whether a memory sweep is worth its latency for this request."""
        return self.mode is not Mode.CONVERSATION

    def to_dict(self) -> dict:
        return {"mode": self.mode.value,
                "confidence": round(self.confidence, 3),
                "reasons": list(self.reasons)}


def _contains_any(text: str, needles: tuple[str, ...]) -> list[str]:
    return [n for n in needles if n in text]


def classify(utterance: str) -> Intent:
    """Decide how much machinery this request deserves."""
    raw = (utterance or "").strip()
    if not raw:
        # Empty input is a UI artifact, not a request. Treat as conversational
        # so nothing spins up behind it.
        return Intent(Mode.CONVERSATION, 1.0, ["empty utterance"])

    lowered = raw.lower()
    words = lowered.split()

    # 1. Execution wins outright. Checked first so a polite preamble cannot
    #    downgrade a real production request.
    execution_hits = _contains_any(lowered, _EXECUTION_VERBS)
    if execution_hits:
        return Intent(Mode.EXECUTION, 0.9,
                      [f"production verb: {', '.join(execution_hits[:3])}"])

    # 2. Explicit conversational patterns, but only for short utterances —
    #    length is what separates "hi" from "hi, here is our whole brief".
    if len(words) <= _CONVERSATION_MAX_WORDS:
        for pattern in _COMPILED_CONVERSATION:
            if pattern.search(lowered):
                return Intent(Mode.CONVERSATION, 0.95,
                              [f"conversational pattern: {pattern.pattern[:34]}"])

    # 3. Strip a leading pleasantry and reconsider the remainder. "Thanks —
    #    what should we charge?" is a real question wearing a greeting.
    stripped = _LEADING_PLEASANTRY.sub("", lowered).strip()
    if stripped != lowered and stripped:
        inner = classify(stripped)
        if inner.mode is not Mode.CONVERSATION:
            return Intent(inner.mode, inner.confidence,
                          ["pleasantry stripped"] + inner.reasons)
    if stripped != lowered and not stripped and len(words) <= _CONVERSATION_MAX_WORDS:
        return Intent(Mode.CONVERSATION, 0.9, ["pleasantry only"])

    # 4. Reasoning signals.
    reasoning_hits = _contains_any(lowered, _REASONING_SIGNALS)
    if reasoning_hits:
        return Intent(Mode.REASONING, 0.85,
                      [f"reasoning signal: {', '.join(reasoning_hits[:3])}"])

    # 5. A question mark means a real question was asked.
    if "?" in raw:
        return Intent(Mode.REASONING, 0.6, ["interrogative"])

    # 6. Unclassified. Resolve upward: a substantive statement gets thought,
    #    and only genuinely tiny fragments fall back to conversation.
    if len(words) <= 3:
        return Intent(Mode.CONVERSATION, 0.5,
                      ["very short, no task signal"])
    return Intent(Mode.REASONING, 0.5, ["default: substantive input"])

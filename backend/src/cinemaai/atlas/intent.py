"""Intent classification — what kind of request is this?

Atlas decides how much machinery a request deserves BEFORE any of it runs.
Greeting someone should not wake six specialists, search five memory domains
and open a Mission Control panel.

    CONVERSATION  greetings, thanks, praise, banter, identity
                  → answer directly. No orchestration, no memory, no panel.

    KNOWLEDGE     "what is RAG", "explain MCP", "compare GPT and Claude"
                  → answer directly. Memory is consulted quietly; still no
                    specialists and still NO panel. Asking a question is not
                    coordination work.

    REASONING     "help me decide", "analyse this", "compare these two angles"
                  → Atlas thinks. Memory and knowledge consulted, panel shown,
                    specialists may assist.

    EXECUTION     create, generate, build, produce
                  → full orchestration. The specialist team collaborates.

The hard case is KNOWLEDGE vs REASONING, and the verb cannot decide it:
"compare GPT and Claude" is a question about the world, "compare these two
angles" is strategy about our own work — both are "compare". What the verb acts
ON is the signal, so first-person and deictic markers ("our", "we", "this",
"the client") are what separate them.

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
    KNOWLEDGE = "knowledge"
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
    "storyboard", "render", "compose", "mock up", "put together", "execute",
    "make a", "make me", "make us", "make the", "make this", "make that",
    "write a", "write me", "write us", "write the", "write this",
    "turn this", "turn that", "turn it",
)

#: PRESENTING a creative brief, rather than an imperative verb ordering one —
#: "my concept for a coffee brand", "here's my request", "I want a launch
#: film for my SaaS". The Mission Brief modal's whole purpose is exactly this
#: shape of input, and real users type it this way far more often than "create
#: a launch film" — without this, a completely reasonable brief with no
#: recognized verb fell through to the default REASONING path and Phase 6
#: never fired. Anchored at the start and requiring one of a short list of
#: deliverable nouns specifically so it does NOT catch genuine strategy
#: questions like "should we run a campaign this quarter" — those never open
#: with "my"/"I want"/"here's my", so they are unaffected.
_BRIEF_PRESENTATION = re.compile(
    r"^\s*(my|here'?s my|here is my|i want|i need|i'?d like|i would like)\s+"
    r"(a\s+|an\s+|our\s+)?(\d+[\s-]*(second|sec)s?\s+)?"
    r"(concept|brief|request|idea|pitch|proposal|treatment|script|storyboard|"
    r"campaign|launch film|brand film|commercial|product launch|brand strategy|"
    r"marketing plan|creative concept)\b"
    r"|^\s*(\d+[\s-]*(second|sec)s?\s+)?(a\s+|an\s+)?"
    r"(concept|pitch|proposal|treatment|idea|ad|advert|advertisement|"
    r"commercial|spot|promo|campaign)\s+for\b"
    # Duration + deliverable noun alone, with no "for" clause — "a 30 second
    # concept", "30-second commercial" — is itself a strong enough execution
    # signal that requiring a company/"for" target is too strict: a user can
    # (and often does) present a brief in the Mission Brief modal without
    # naming a company at all, and this was still falling through to the
    # default REASONING path with no recognized verb to catch it.
    r"|^\s*(a\s+|an\s+)?\d+[\s-]*(second|sec)s?\s+"
    r"(concept|pitch|proposal|treatment|idea|ad|advert|advertisement|"
    r"commercial|spot|promo|campaign)\b"
    r"|^\s*concept\s*[:\-]",
    re.I)

#: Unambiguously asks Atlas to THINK about something, not merely to explain it.
#: These beat the knowledge heuristics: "help me decide" is strategy whatever it
#: is about.
_REASONING_INTENT = (
    "help me decide", "help me choose", "help me work out", "help me figure",
    "think through", "think about", "work through", "walk me through",
    "weigh up", "pros and cons", "trade-offs", "tradeoffs",
    "what should we", "what should i", "should we", "should i",
    "recommend", "advise", "critique", "assess", "evaluate", "diagnose",
    "review", "research", "investigate", "audit",
)

#: Verbs that can be either explanation or strategy. What they act ON decides:
#: "compare GPT and Claude" is knowledge, "compare these two angles" is
#: reasoning. See _OWNERSHIP.
_AMBIGUOUS_ANALYSIS = (
    "compare", "analyse", "analyze", "explain", "summarise", "summarize",
    "break down", "contrast", "why", "how does", "how do", "what is",
    "what are", "whats", "what's", "tell me about", "difference between",
)

#: First-person and deictic markers meaning "our own work". Their presence turns
#: an ambiguous analysis verb into strategy about this studio's business rather
#: than a general explanation of a concept.
#:
#: Every entry is padded on BOTH sides (" our ", not "our "). classify() checks
#: these against padded(lowered) — the whole utterance wrapped in leading/
#: trailing spaces — so a leading-padded entry alone already matches a word
#: anywhere, including at the very start of the sentence. A one-sided entry
#: like "our " (no leading space) matches as an unanchored SUFFIX instead: it
#: found "our " inside "y-OUR- roles", so "what are your roles" was scored as
#: analysis of "our own work" and misrouted to REASONING/EXECUTION instead of
#: being answered directly. The fix is to keep only symmetrically-padded
#: entries — never add one back without both spaces.
_OWNERSHIP = (
    " our ", " our-", " we ", " us ", " my ", " mine ",
    " this ", " these ", " that ", " the client",
    " the account", " the campaign", " the brand", " the film",
    " the launch", " the project", " the deck", " the proposal",
    " the treatment", " the pitch", " the spot", " aurora",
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
    # praise and banter — social, never a work request
    r"^(you'?re|thats|that'?s|this is) (funny|great|good|brilliant|clever|"
    r"amazing|impressive|perfect|helpful|useful)\b",
    r"^(nice|good|great|lovely|solid) (work|job|one|call|stuff)\b",
    r"^(well done|not bad|love it|love that|haha|lol|ha)\b",
    r"^tell me a joke\b",
    r"^(say something|surprise me|impress me)\b",
    # bare opinion prompts. "what do you think?" is banter; "what do you think
    # about our positioning?" is strategy, and the word-count gate separates them.
    r"^what do you think\b",
    r"^(any thoughts|thoughts)\b",
    # small talk
    r"^how (are|r) (you|u)\b",
    r"^how'?s your (day|morning|evening|week)\b",
    r"^good ?night\b",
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

#: Openers that mean "tell me about this thing", so any production verb further
#: in is a noun rather than a command. Deliberately anchored and narrow: only
#: forms that cannot plausibly be a request to perform work.
_CONCEPT_QUESTION = re.compile(
    r"^\s*(what|which|who|when|where)\s+(is|are|was|were|does|do|did)\b"
    r"|^\s*what'?s\b"
    r"|^\s*how\s+(does|do|did|is|are)\b"
    r"|^\s*why\b"
    r"|^\s*(tell me about|explain)\b"
    r"|^\s*difference between\b",
    re.I)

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
        """Whether the specialist team and Mission Control are warranted.

        Knowledge is excluded deliberately: answering "what is Docker" is not
        coordination work, and Mission Control must never appear simply because
        the user asked a question.
        """
        return self.mode in (Mode.REASONING, Mode.EXECUTION)

    @property
    def needs_memory(self) -> bool:
        """Whether consulting memory is worth its latency for this request.

        Knowledge answers DO consult memory — cheaply, and without announcing
        it — because a question asked twice should be answered instantly the
        second time. Conversation never does; nothing in memory improves
        "good morning".
        """
        return self.mode is not Mode.CONVERSATION

    @property
    def is_direct_answer(self) -> bool:
        """Atlas replies himself, with no specialists and no Mission Control."""
        return self.mode in (Mode.CONVERSATION, Mode.KNOWLEDGE)

    def to_dict(self) -> dict:
        return {"mode": self.mode.value,
                "confidence": round(self.confidence, 3),
                "reasons": list(self.reasons)}


def _contains_any(text: str, needles: tuple[str, ...]) -> list[str]:
    return [n for n in needles if n in text]


def padded(text: str) -> str:
    """Space-padded, so word-boundary markers like " our " match at the edges."""
    return f" {text} "


def classify(utterance: str) -> Intent:
    """Decide how much machinery this request deserves."""
    raw = (utterance or "").strip()
    if not raw:
        # Empty input is a UI artifact, not a request. Treat as conversational
        # so nothing spins up behind it.
        return Intent(Mode.CONVERSATION, 1.0, ["empty utterance"])

    lowered = raw.lower()
    words = lowered.split()

    # 1. Is this asking ABOUT something, or asking FOR something?
    #
    #    A production verb inside a concept question is not an order. "What is a
    #    storyboard?" contains "storyboard"; "how does rendering work?" contains
    #    "render". Checking execution verbs first sent both into full
    #    orchestration — the exact failure the Mission Control rule forbids.
    #    An interrogative opener means the sentence is asking about a thing, so
    #    the production verb inside it is a noun, not a command.
    concept_question = bool(_CONCEPT_QUESTION.match(lowered))

    # 2. Execution. A polite preamble cannot downgrade a real production
    #    request, but an interrogative opener means it was never one.
    if not concept_question:
        execution_hits = _contains_any(lowered, _EXECUTION_VERBS)
        if execution_hits:
            return Intent(Mode.EXECUTION, 0.9,
                          [f"production verb: {', '.join(execution_hits[:3])}"])
        if _BRIEF_PRESENTATION.match(lowered):
            return Intent(Mode.EXECUTION, 0.85,
                          ["presenting a creative brief"])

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

    # 4. An explicit request to think. Beats everything below — "help me decide"
    #    is strategy whatever it happens to be about.
    reasoning_hits = _contains_any(lowered, _REASONING_INTENT)
    if reasoning_hits:
        return Intent(Mode.REASONING, 0.88,
                      [f"reasoning intent: {', '.join(reasoning_hits[:3])}"])

    # 5. Knowledge vs reasoning.
    #
    #    The verb cannot decide this. "Compare GPT and Claude" is a question
    #    about the world; "compare these two angles" is strategy about our work.
    #    Both are "compare". What the verb acts ON is the signal, so ownership
    #    markers ("our", "we", "this", "the client") are what separate them.
    owns = _contains_any(padded(lowered), _OWNERSHIP)
    analysis_hits = _contains_any(lowered, _AMBIGUOUS_ANALYSIS)

    if analysis_hits and not owns:
        # Explaining a concept, not deliberating about the studio's business.
        return Intent(Mode.KNOWLEDGE, 0.82,
                      [f"explanatory: {', '.join(analysis_hits[:2])}",
                       "no first-person reference to our own work"])

    if analysis_hits and owns:
        return Intent(Mode.REASONING, 0.85,
                      [f"analysis of our own work: {', '.join(owns[:2]).strip()}"])

    # 6. A question with no ownership marker is a request for information.
    if "?" in raw:
        if owns:
            return Intent(Mode.REASONING, 0.7,
                          ["question about our own work"])
        return Intent(Mode.KNOWLEDGE, 0.6, ["interrogative, no ownership"])

    # 6. Unclassified. Resolve upward: a substantive statement gets thought,
    #    and only genuinely tiny fragments fall back to conversation.
    if len(words) <= 3:
        return Intent(Mode.CONVERSATION, 0.5,
                      ["very short, no task signal"])
    return Intent(Mode.REASONING, 0.5, ["default: substantive input"])

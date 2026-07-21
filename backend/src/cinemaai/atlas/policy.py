"""The memory decision engine — can this turn be answered without a model?

Ordering, per the architecture:

    Memory → Knowledge → Tools → Reasoning → LLM → Response

The bar for answering from memory is set deliberately high. A wrong cached
answer is far more damaging than an avoided-call statistic is valuable: the
user sees Atlas confidently say something stale, and trust in the whole system
goes with it. Every threshold below is chosen to fail *towards* calling the
model.

Confidence is not the raw lexical score. That score is unbounded and rewards
short records, so a two-word memory could outrank a genuinely relevant one.
Instead:

    coverage  fraction of the user's meaningful terms present in the record
    strength  the index score, squashed into 0..1
    confidence = 0.7 * coverage + 0.3 * strength

Coverage dominates because it answers the question that actually matters: did
the user ask *this same thing* before? A record missing a query term is very
likely about something else, however high it scores.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass

from ..memory import MemoryHit, MemoryKind, MemoryManager, MemoryQuery
from .decisions import DecisionTrace, Verdict

#: Words carrying no topical signal — counting them in coverage would let an
#: unrelated record score highly just for containing "the" and "we".
_STOPWORDS = frozenset("""
a an and are as at be but by can could do does for from had has have how i if
in is it its me my of on or our should so than that the their them then there
these they this to us was we were what when where which who why will with
would you your
""".split())

_TOKEN_RE = re.compile(r"[a-z0-9']+")


def meaningful_terms(text: str) -> list[str]:
    """Topical terms only, deduplicated, order preserved."""
    seen: list[str] = []
    for token in _TOKEN_RE.findall((text or "").lower()):
        if token in _STOPWORDS or len(token) < 2:
            continue
        if token not in seen:
            seen.append(token)
    return seen


def normalize_utterance(text: str) -> str:
    """For exact-repeat detection: punctuation and spacing removed."""
    return " ".join(_TOKEN_RE.findall((text or "").lower()))


@dataclass(frozen=True)
class PolicyConfig:
    """Every threshold, in one place, all overridable per deployment."""

    #: Confidence needed to answer from memory with no model call.
    memory_answer_threshold: float = 0.85

    #: Below this, memory is not even worth injecting as prompt context.
    memory_context_threshold: float = 0.15

    #: How many memories to pull into the prompt when we do call a model.
    context_limit: int = 5

    #: Domains consulted before every model call, in priority order.
    consulted_kinds: tuple[str, ...] = (
        MemoryKind.CONVERSATION.value,
        MemoryKind.PROJECT.value,
        MemoryKind.CREATIVE.value,
        MemoryKind.BRAND.value,
        MemoryKind.SEMANTIC.value,
    )

    #: A cached answer shorter than this is treated as unusable — it is
    #: almost certainly a fragment rather than a real response.
    min_answer_chars: int = 24

    #: Memories older than this are still recalled as context but may never
    #: be replayed verbatim; the world moves and stale answers mislead.
    max_replay_age_days: int = 90


DEFAULT_POLICY = PolicyConfig()


def confidence_for(query: str, hit: MemoryHit) -> tuple[float, float, float]:
    """Return (confidence, coverage, strength) for one candidate memory."""
    terms = meaningful_terms(query)
    if not terms:
        return 0.0, 0.0, 0.0

    record_terms = set(meaningful_terms(hit.record.text))
    coverage = sum(1 for t in terms if t in record_terms) / len(terms)

    # The lexical scorer is roughly 0..1.5 in practice; squash rather than
    # clamp so ordering above 1.0 is preserved instead of flattened.
    strength = hit.score / (1.0 + hit.score)

    return 0.7 * coverage + 0.3 * strength, coverage, strength


class MemoryDecisionEngine:
    """Consults memory before any model call and decides whether one is needed."""

    def __init__(self, memory: MemoryManager,
                 policy: PolicyConfig | None = None) -> None:
        self.memory = memory
        self.policy = policy or DEFAULT_POLICY

    # ------------------------------------------------------------------ recall
    async def gather(self, utterance: str,
                     trace: DecisionTrace) -> list[MemoryHit]:
        """Search every relevant domain concurrently.

        Concurrent because the domains are independent: consulting five costs
        the slowest one rather than their sum, which is what keeps the
        memory-first policy free in latency terms.
        """
        started = time.perf_counter()
        hits = await self.memory.recall_across(
            list(self.policy.consulted_kinds),
            MemoryQuery(text=utterance, limit=self.policy.context_limit),
            limit=self.policy.context_limit * 2,
        )
        elapsed = (time.perf_counter() - started) * 1000

        trace.step(
            "Does memory contain anything relevant?",
            Verdict.HIT if hits else Verdict.MISS,
            detail=(f"{len(hits)} candidate memories across "
                    f"{len(self.policy.consulted_kinds)} domains"),
            ms=elapsed,
            data={"domains": list(self.policy.consulted_kinds),
                  "kinds": [h.record.kind.value for h in hits]},
        )
        return hits

    # ---------------------------------------------------------------- decision
    def can_answer_from_memory(self, utterance: str, hits: list[MemoryHit],
                               trace: DecisionTrace) -> MemoryHit | None:
        """Decide whether a stored answer may be replayed verbatim."""
        started = time.perf_counter()
        threshold = self.policy.memory_answer_threshold

        if not hits:
            trace.step("Can memory answer this outright?", Verdict.MISS,
                       detail="no candidates", threshold=threshold,
                       ms=(time.perf_counter() - started) * 1000)
            return None

        normalized = normalize_utterance(utterance)
        max_age_ms = self.policy.max_replay_age_days * 86_400_000
        now_ms = time.time() * 1000

        best: MemoryHit | None = None
        best_confidence = 0.0
        best_reason = ""

        for hit in hits:
            answer = (hit.record.payload or {}).get("atlasText") or ""
            confidence, coverage, _ = confidence_for(utterance, hit)

            # An exact repeat of a previous question is the one case where
            # replay is unambiguously right.
            if (normalized
                    and normalize_utterance(
                        (hit.record.payload or {}).get("userText") or "")
                    == normalized):
                confidence = max(confidence, 0.99)

            if confidence <= best_confidence:
                continue

            if len(answer.strip()) < self.policy.min_answer_chars:
                best_reason = "best match has no usable stored answer"
                continue
            if now_ms - hit.record.ts > max_age_ms:
                best_reason = "best match is too old to replay"
                continue

            best, best_confidence = hit, confidence

        elapsed = (time.perf_counter() - started) * 1000

        if best is not None and best_confidence >= threshold:
            trace.step(
                "Can memory answer this outright?", Verdict.HIT,
                detail="replaying a stored answer; no model call needed",
                score=best_confidence, threshold=threshold, ms=elapsed,
                data={"recordId": best.record.id,
                      "kind": best.record.kind.value},
            )
            return best

        trace.step(
            "Can memory answer this outright?", Verdict.MISS,
            detail=best_reason or "no candidate cleared the confidence bar",
            score=best_confidence, threshold=threshold, ms=elapsed,
        )
        return None

    def context_for(self, utterance: str, hits: list[MemoryHit],
                    trace: DecisionTrace) -> list[MemoryHit]:
        """Memories worth spending prompt tokens on.

        Weak matches are dropped rather than passed along: irrelevant context
        measurably degrades answers and costs tokens on every single turn.
        """
        started = time.perf_counter()
        floor = self.policy.memory_context_threshold

        keep = []
        for hit in hits:
            confidence, _, _ = confidence_for(utterance, hit)
            if confidence >= floor:
                keep.append(hit)

        keep = keep[:self.policy.context_limit]
        trace.step(
            "Which memories are worth prompt tokens?",
            Verdict.HIT if keep else Verdict.MISS,
            detail=f"{len(keep)} of {len(hits)} cleared the relevance floor",
            threshold=floor,
            ms=(time.perf_counter() - started) * 1000,
        )
        return keep

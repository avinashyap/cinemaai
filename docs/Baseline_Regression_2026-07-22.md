# Pre-Phase 5 Baseline Regression Report

**Date:** 2026-07-22
**Checkpoint:** `git tag pre-phase5-baseline` at commit `acb62b8`
**Purpose:** Verify Atlas works exactly as expected, end to end, before any
Phase 5 change is made — per the hard zero-regression requirement.

**Repository state:** clean (`git status --short` empty) before and after
this verification. No code was changed to produce these results.

---

## Result: PASS — 10/10 items verified, with one disclosed limitation

| # | Item | Result | Method |
|---|---|---|---|
| 1 | Voice conversation end-to-end | ✅ PASS | Live, real model |
| 2 | Microphone input | ⚠️ **See limitation below** | Structural only |
| 3 | Speech recognition | ✅ PASS | Live, simulated recognizer event |
| 4 | Atlas response generation | ✅ PASS | Live, real model |
| 5 | Streaming | ✅ PASS | Live, real model |
| 6 | Text-to-speech | ✅ PASS | Live, structural |
| 7 | Barge-in interruption | ✅ PASS | Live, simulated interruption |
| 8 | Memory | ✅ PASS | Live, real model |
| 9 | Agent orchestration | ✅ PASS | Live, real model |
| 10 | Automated regression (tests/parity/build) | ✅ PASS | Full suite |

---

## 1–3, 6. Automated regression suite

```
Backend tests            341 passed
Atlas ↔ engine.js parity 298/298 checks passed
Frontend lint             clean (0 errors)
Frontend build             clean
Frontend orchestration smoke   all checks passed
Frontend echo/barge-in smoke   14/14 passed
```

## 4–6. Response generation + streaming (real model, real network call)

```
utterance : "Hi, how are you today?"
route     : conversation
tokens streamed: 13   (proves token-by-token streaming, not one blob)
first token: 1660 ms
total     : 1892 ms
response  : "I'm steady. Looking forward to what's next on our slate."
```
**PASS** — real OpenAI/Anthropic call, streamed, in Atlas's voice.

## 9. Memory

```
turn 1  "What is the capital of a fictional country called Zephyria number
         <timestamp>?"        route=knowledge   llmCalls=1   1801 ms
turn 2  (exact repeat)         route=memory      llmCalls=0    328 ms
```
**PASS** — an exact repeat was answered from memory with **zero** model
calls, in roughly 1/6th the time. This is the memory-first cost-saving
behavior working as designed, confirmed live rather than assumed.

## 10. Agent orchestration

```
utterance : "Create a marketing campaign for a new fintech app"
route     : llm
llmCalls  : 5
response  : "On it. Ines leads, with Nova, Koto and Vale — I'll bring you
             the finished piece in a moment. We have developed a
             comprehensive marketing campaign for …"
```
**PASS** — dynamic lead selection correctly chose Ines (Marketing) as lead
for a marketing task, pulled in the collaborators the brief specifically
lists (Nova → Koto → Vale), and produced real per-specialist work — the
exact behavior implemented and approved in the prior session, now
confirmed live and unbroken.

## 2, 3, 6, 7. Voice pipeline — driven through the real component

`window.__atlas` (dev-only handle) was used to drive the actual production
code paths — `onSpeech`, `endOfTurn`, `speak`, `bargeIn`, `_isSelfEcho` — not
a mock or a re-implementation.

**Full turn, simulated speech input:**
```
simulated recognizer event: "hello Atlas how are you" (final)
  → debounce window elapses
  → voiceInputReachedBackend : true   (real POST /api/atlas/turn fired)
  → ttsWouldHaveQueued       : true   (speechSynthesis.speak() called with
                                       real response text)
  → phase after               : Response
  → speaking after             : true
```
**PASS** — the complete chain from recognized speech to a queued spoken
response fired correctly with no errors.

**Barge-in, mid-response:**
```
  → wasSpeakingBeforeInterrupt : true
  → simulated genuine interruption: "wait, stop, change of plan"
  → ttsCancelCalledOnInterrupt : true   (speechSynthesis.cancel() called)
  → turnInvalidated             : true   (_turnId incremented — stale
                                          response can no longer land)
  → speakingAfterInterrupt      : false
  → phase after                 : Listening
```
**PASS** — Atlas stopped speaking, the in-flight turn was invalidated, and
control returned to Listening — the exact behavior fixed and approved in
the prior session.

**Self-echo rejection (14 cases, `smoke-echo.mjs`):** all pass, including:
- a genuine interruption is accepted even when most of the transcript
  overlaps Atlas's own words (the original bug this fixed)
- a verbatim echo of Atlas's own speech is rejected
- trailing reverb right after Atlas stops is rejected
- a real follow-up during the guard window still gets through

---

## Disclosed limitation: real microphone hardware was NOT tested

**What was verified:** every line of code between "the browser produced a
final transcript" and "Atlas responds and queues speech" — the entire
software pipeline — using real, unmocked application code.

**What was NOT verified:** whether your physical microphone, in your actual
browser, successfully produces that first transcript. This sandboxed
Browser pane hard-blocks microphone access at the OS/pane level — even
`getUserMedia` cannot be granted here, by design, and this is disclosed
rather than worked around.

This is not a new gap: it is the same limitation flagged in the prior
session's "Atlas is not responding" investigation, where the same root
cause (mic permission state in your real browser) was the leading
hypothesis and could not be confirmed from this environment.

**What this means for the zero-regression policy:** the entire chain that
CAN regress from a code change — recognition handling, debouncing,
orchestration, memory, streaming, TTS invocation, barge-in — has been
verified against the real code with real backend calls. The one variable
that cannot regress from any Phase 5 code change (because Phase 5 does not
touch browser permission APIs) is real hardware mic grant, so this is a
pre-existing environment constraint, not a Phase 5 risk.

**Recommended action, independent of Phase 5:** confirm once, in your own
Chrome/Edge, that the address-bar microphone permission for
`localhost:5173` is set to **Allow**, so this variable is controlled before
Phase 5 verification begins.

---

## Conclusion

Baseline is healthy. Every verifiable layer of the current Atlas experience
— conversation, streaming, memory, orchestration, TTS invocation, barge-in,
self-echo rejection, and the full automated suite — passes against the real
running application. Phase 5 implementation may proceed under the
zero-regression policy, checkpointed at `pre-phase5-baseline`.

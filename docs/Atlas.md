# Atlas — the decision engine

Atlas owns every request entering CinemaAI. It is not a router that forwards
prompts to a model; it is the layer that decides whether a model is needed at
all.

The governing principle: **an external model is the last resort, not the first
move.**

---

## 0. The governing principle

**The priority order, and the tiebreaker for every decision:**

1. **Human conversation.** Talking to Atlas must feel like talking to a person —
   instant, natural, uninterrupted. This wins every conflict.
2. **Agent orchestration.** The team's real work, second — it serves the
   conversation, never delays it.
3. **Visual storytelling.** The galaxy supports what Atlas is already doing,
   third — it never gates speech and never competes with it.
4. Everything else is implementation detail.

When two goals conflict, the lower number wins. Audio before animation. A direct
answer before a summoned team. A calm interface before a busy one. This is why
speech is audio-first (the response starts the instant a sentence exists, not
when an animation permits), why Conversation and Knowledge answer directly with
no orchestration, and why the contextual panel only appears when there is
genuine coordination to show.

---

**The user is speaking with one intelligent person. That person is Atlas.**

Atlas is the face, the voice, the personality and the relationship. The six
specialists are Atlas's internal organisation — they support Atlas, they never
replace Atlas, and they never address the user. The user never speaks to
Mercer, never switches conversation, never feels handed off.

    "I'll have Mercer look into strategy."
    "Nova is reviewing similar projects."
    "Koto is already planning production."

The reference is JARVIS, not a dashboard: one conversation, one personality,
one trusted relationship, an invisible elite team working behind it. The user
should forget the specialists are separate models and simply experience Atlas
as extraordinarily capable.

**This principle outranks every other UI and interaction decision.** Three
rules follow from it, and all three are enforced by tests:

1. **One voice.** Every TTS call site uses `atlasVoice()`. The per-department
   entries in `VOICE` are internal thinking-style metadata for prompts; handing
   one to speech synthesis would put a second AI in the room.
2. **Specialists write to Atlas, never to the user.** `compose_specialist_prompt`
   produces an *internal brief*. Atlas reads it and speaks one synthesized
   reply. A specialist addressing the user would leak a second speaker.
3. **Atlas is always the grammatical subject.** The contextual panel reads
   "I've asked Mercer to take this", not "Mercer — Strategy Director".
   Synthesis names people, never departments: "Nova's on it", never
   "Creative is supporting".

---

## 1. Architecture

```
┌───────────────────────────────────────────────────────────────────────┐
│  React UI — presentation only                                         │
│  Mission Control · agent ring · timeline · voice · streaming display   │
└─────────────────────────────────┬─────────────────────────────────────┘
                                  │  utterance
┌─────────────────────────────────▼─────────────────────────────────────┐
│                              ATLAS                                    │
│                                                                       │
│  ┌─────────────┐   ┌──────────────────┐   ┌────────────────────────┐  │
│  │  PLANNING   │   │ DECISION ENGINE  │   │      EXECUTION         │  │
│  │             │   │                  │   │                        │  │
│  │ Reasoning   │   │ gather memory    │   │ replay from memory     │  │
│  │ Retrieval   │──▶│ score confidence │──▶│ deterministic synthesis│  │
│  │ Selection   │   │ decide the route │   │ stream from a model    │  │
│  │ Communicat. │   │ trace everything │   │ persist the turn       │  │
│  │ Validation  │   │                  │   │                        │  │
│  │ Synthesis   │   └──────────────────┘   └────────────────────────┘  │
│  └─────────────┘                                                      │
└───────┬──────────────────────┬────────────────────────┬───────────────┘
        │                      │                        │
┌───────▼───────┐   ┌──────────▼──────────┐   ┌─────────▼─────────┐
│ MemoryManager │   │  Knowledge index    │   │  LLM providers    │
│  six domains  │   │  8 documents        │   │  openai/anthropic │
└───────────────┘   └─────────────────────┘   └───────────────────┘
```

**Planning is pure.** `Atlas.orchestrate()` performs no I/O, calls no model and
touches no memory. It is a deterministic function of the utterance, which is
what makes it verifiable against the JavaScript engine that ships today —
`scripts/verify_atlas_parity.py` asserts 307 field-level equalities across 25
utterances.

---

## 1a. The Local Identity Layer

Atlas has permanent self-knowledge — who he is, the personality, CinemaAI's
mission, every specialist and what each solves, his capabilities, workflows and
philosophy. This is **not** conversation memory; it is a fixed, versioned layer
loaded at import (`cinemaai.atlas.identity`, v1.0.0) and answered by
deterministic pattern matching in **~0.03ms**.

**It sits before everything.** After intent classification, and before memory,
knowledge or any model, Atlas asks: *can I answer this from what I already know
about myself?* If yes, the answer is composed locally and the turn ends —
route `identity`, zero model calls.

```
utterance → classify intent → IDENTITY? ──yes──▶ answer locally, 0 model calls
                                   │no
                                   ▼
                          memory → knowledge → model
```

These never reach the cloud:

    Who are you?              Who is Mercer?           How many agents?
    What can you do?          Who leads strategy?      What does CinemaAI do?
    What is your mission?     What is your personality?
    What problems can your team solve?

**Precise, not eager.** The resolver answers only when confident the question is
about Atlas, the team or the company, and returns None otherwise — so
"who are our competitors" or "create a launch campaign" fall straight through to
normal handling. A missed identity question merely costs a model call; a false
positive would answer a real request with Atlas's biography, so it biases hard
toward precision.

**Data is the source of truth.** Names and roles are pulled from the shared
roster (they cannot drift from the ring), and identity-only fields — what each
specialist solves, the mission, the capabilities — live in `identity.py`.
Extending the team is a data edit; the resolver composes the prose. Bump
`IDENTITY_VERSION` on any change. The whole layer is readable at
`GET /api/atlas/identity`.

Enforced by `tests/test_identity.py`: every specified question resolves, every
real request falls through, answers stay in Atlas's first-person voice with
specialists in the third person, and an identity turn is proven never to call
the model (its test injects a stream that raises if touched).

## 1d. Deliverable production — the end-to-end experience

A real creative task is not answered in a paragraph. When intent is EXECUTION,
Atlas produces a structured, presentation-ready deliverable:

    Conversation → Planning → Collaboration → Creation → Review → Presentation

  * PLANNING — the plan's engaged specialists (capped at 3) become the section
    shells: Positioning & Strategy, Creative Direction, Production Plan, …
  * COLLABORATION — each specialist writes their real section, CONCURRENTLY, so
    the latency is the slowest one, not the sum. Grounded in that specialist's
    skill file when present, their domain brief otherwise.
  * CREATION — sections stream to the presentation surface live via the bus
    (`atlas_deliverable_section`), so the user watches the work assemble.
  * REVIEW — Atlas frames the finished piece in one closing call.
  * PRESENTATION — the frontend renders it as a designed document in CinemaAI's
    visual language (`DeliverablePresentation.jsx`), never raw markdown: model
    headings, bold and bullets are converted to styled elements.

Atlas narrates throughout: a templated intro is spoken the instant work begins
(real names, zero model latency in front of the first word), then the closing is
spoken over the finished piece. Every section is attributed to the specialist
who made it, but the header credits Atlas as director and the voice is always
his — the user watches one project led by Atlas.

Robust by construction: one failed section falls back to real in-domain text
rather than sinking the deliverable, and with no key the whole document is
produced from fallbacks so it is demoable offline. The `done` frame carries the
full deliverable; clients that do not render it ignore the key.

## 1c. Execution modes — classified before anything runs

Atlas decides how much machinery a request deserves BEFORE any of it starts.
Greeting someone should not wake six specialists, and **Mission Control must
never appear simply because the user asked a question.**

| Mode | Triggers | What runs |
|---|---|---|
| **Conversation** | greetings, thanks, praise, banter, identity | Atlas replies directly. No orchestration, **no memory**, no specialists, **no panel**. |
| **Knowledge** | "what is RAG", "explain MCP", "compare GPT and Claude" | Atlas answers directly. Memory consulted *quietly*. No specialists, **no panel**. |
| **Reasoning** | "help me decide", "analyse this", "compare these two angles" | Atlas thinks. Memory + knowledge consulted, panel shown, specialists may assist. |
| **Execution** | create, generate, build, produce, execute | Full orchestration — the specialist team collaborates. |

```
utterance ──▶ classify (pattern-based, NO model call, ~5 µs)
                  │
   ┌──────────────┼───────────────┬───────────────┐
   ▼              ▼               ▼               ▼
CONVERSATION  KNOWLEDGE      REASONING       EXECUTION
   │              │               └───────┬───────┘
   ▼              ▼                       ▼
 reply       answer + quiet         full lifecycle (§2)
 0 events    memory · 0 events      panel opens
```

**Why the classifier is not a model call.** A greeting must be answered
instantly — routing "hi" through a model just to discover it is a greeting adds
exactly the latency the mode exists to remove. And classification runs on every
request, so a model call here would be the one unavoidable LLM call in a system
whose premise is avoiding unavoidable LLM calls. Measured at **5 µs**.

### The hard case: Knowledge vs Reasoning

The verb cannot decide it. *"Compare GPT and Claude"* is a question about the
world; *"compare these two angles"* is strategy about our own work. Both are
"compare".

**What the verb acts ON is the signal.** First-person and deictic markers —
`our`, `we`, `my`, `this`, `these`, `the client`, `the campaign` — turn an
ambiguous analysis verb into deliberation about this studio's business:

| Utterance | Mode |
|---|---|
| explain how vector databases work | Knowledge |
| explain why **our** campaign underperformed | Reasoning |
| compare GPT and Claude | Knowledge |
| compare **our** two positioning angles | Reasoning |

### Three classification subtleties, each found by a failing case

- **A production verb inside a question is a noun, not an order.** *"What is a
  storyboard?"* contains `storyboard`; *"why do films use storyboards?"*
  contains it too. Checking execution verbs first sent both into full
  orchestration — precisely what the Mission Control rule forbids. An
  interrogative opener now suppresses the execution check.
- **Domain nouns are not production verbs.** `launch`, `film`, `script`, `edit`
  and `shoot` are absent from the execution list: *"plan the launch"* and
  *"what should we charge for a launch film"* are questions about work.
- **`make` is qualified** (`make a`, `make me`, …). Bare `make` classified
  *"does that make sense"* as a production request.

**Ambiguity resolves upward, never down.** Under-serving a real request is a
visible failure; over-serving a casual one costs a panel flash.

## 2. Request lifecycle

```
utterance
   │
   ▼
┌──────────────────────────────────────────┐
│ 1. PLAN            (pure, ~30 µs)        │
│    classify → retrieve → select →        │
│    connect → validate → synthesize       │
└────────────────────┬─────────────────────┘
                     │  emits: plan
                     ▼
┌──────────────────────────────────────────┐
│ 2. MEMORY          (~1.5 ms, concurrent) │
│    search 5 domains at once              │
└────────────────────┬─────────────────────┘
                     │
             ┌───────▼────────┐
             │ confidence ≥   │   yes    ┌────────────────────────┐
             │ threshold?     ├─────────▶│ REPLAY  route=memory   │
             └───────┬────────┘          │ 0 model calls          │
                     │ no                └────────────────────────┘
                     ▼
┌──────────────────────────────────────────┐
│ 3. CONTEXT                               │
│    keep only memories above the          │
│    relevance floor — weak context costs  │
│    tokens and degrades answers           │
└────────────────────┬─────────────────────┘
                     │
             ┌───────▼────────┐
             │ model          │   no     ┌────────────────────────┐
             │ configured?    ├─────────▶│ SYNTHESIS route=template│
             └───────┬────────┘          │ 0 model calls          │
                     │ yes               └────────────────────────┘
                     ▼
┌──────────────────────────────────────────┐
│ 4. LLM              route=llm            │
│    stream tokens through to the client   │
│    failure → fall back to synthesis      │
└────────────────────┬─────────────────────┘
                     ▼
┌──────────────────────────────────────────┐
│ 5. PERSIST                               │
│    after the response, never before      │
└────────────────────┬─────────────────────┘
                     ▼
              done + decision trace
```

Every route ends in the same frame shape, so the browser's SSE reader is
identical whether the answer came from memory, from synthesis, or from a model.

---

## 3. Memory flow

```
                     utterance
                         │
     ┌───────────────────┼───────────────────┬──────────┬──────────┐
     ▼                   ▼                   ▼          ▼          ▼
┌──────────┐      ┌──────────┐      ┌──────────┐ ┌─────────┐ ┌─────────┐
│conversat.│      │ project  │      │ creative │ │  brand  │ │semantic │
└────┬─────┘      └────┬─────┘      └────┬─────┘ └────┬────┘ └────┬────┘
     └─────────────────┴─────────────────┴────────────┴───────────┘
                         │  searched CONCURRENTLY
                         ▼           (cost = slowest, not the sum)
                 ┌───────────────┐
                 │ merged hits   │
                 └───────┬───────┘
                         ▼
        confidence = 0.7 × coverage + 0.3 × strength
                         │
          ┌──────────────┼──────────────┐
          ▼              ▼              ▼
     ≥ 0.85         ≥ 0.15         < 0.15
     replay        prompt context  discarded
```

**Coverage** is the fraction of the user's *meaningful* terms (stopwords
removed) present in the record. It dominates the formula because it answers the
question that actually matters: did the user ask this same thing before? A
record missing a query term is very likely about something else, however high
it scores.

**Strength** is the index score squashed to 0..1 via `s / (1 + s)` — squashed
rather than clamped so ordering above 1.0 is preserved.

---

## 4. Agent orchestration

```
utterance ──▶ Reasoning.classify()
                  scores all 8 knowledge documents by keyword hits
                          │
                          ▼
              Retrieval.select()
                  drop zero scores · drop Atlas-owned docs
                  sort by score, then priority (stable)
                  Playbook is always the fallback authority
                          │
                          ▼
              Selection.choose()
                  document owners, in order, become the engaged specialists
                  first owner leads · no signal → Strategy + Creative
                          │
                          ▼
              Communication.edges()
                  natural affinity pairs, PLUS the lead wired to everyone
                  (an engaged specialist must never look detached)
                          │
                          ▼
              Validation.confidence()   base + min(6, score×2), capped at 97
                          │
                          ▼
              Synthesis.respond()       names only, never department strings
```

Example — *"We just got a lead from a fintech founder — are they a fit, and how
would we price a launch film?"*

```
  documents  icp(2) · marketing(1) · creative(1) · services(1)
  engaged    [4, 0, 5, 1]      Orion · Mercer · Nova · Ines
  lead       4                 Orion (Sales)
  edges      4-0, 0-5, 4-1, 0-1, 4-5
  atlas      "Orion's on it — Qualified opportunity + relationship plan.
              Mercer and Nova and Ines are already weighing in."
```

---

## 5. The decision tree

```
                    ┌─────────────────┐
                    │ new utterance   │
                    └────────┬────────┘
                             ▼
              ┌──────────────────────────────┐
              │ Any relevant memory at all?  │
              └───────┬──────────────┬───────┘
                   no │              │ yes
                      ▼              ▼
              ┌────────────┐  ┌───────────────────────────┐
              │ no replay  │  │ Best candidate has:       │
              └─────┬──────┘  │  · a usable answer ≥24ch? │
                    │         │  · newer than 90 days?    │
                    │         │  · confidence ≥ 0.85?     │
                    │         └──────┬─────────────┬──────┘
                    │            all │             │ any failed
                    │                ▼             ▼
                    │        ┌───────────────┐  ┌──────────┐
                    │        │ REPLAY        │  │ no replay│
                    │        │ 0 model calls │  └────┬─────┘
                    │        └───────────────┘       │
                    └──────────────┬─────────────────┘
                                   ▼
                    ┌──────────────────────────────┐
                    │ Is a model configured?       │
                    └───────┬──────────────┬───────┘
                         no │              │ yes
                            ▼              ▼
                    ┌──────────────┐  ┌──────────────┐
                    │ SYNTHESIS    │  │ CALL MODEL   │
                    │ deterministic│  │ with context │
                    └──────────────┘  └──────────────┘
```

Every branch is recorded as a `DecisionStep` — the question, the verdict, the
score, the threshold and the time taken — and returned with the response. The
cost-saving claim is only credible if it is auditable.

**The bar is set to fail towards calling the model.** A wrong cached answer is
far more damaging than a wasted call: the user sees Atlas confidently state
something stale, and trust in the whole system goes with it.

---

## 6. Configuration

```bash
VITE_ORCHESTRATOR=local     # local (default) | backend
```

- **local** — `engine.js` composes the prompt in the browser and the backend
  streams a model. This is the shipped path and remains the default.
- **backend** — the raw utterance goes to Atlas, which may answer with no model
  call at all.

Thresholds are set in `PolicyConfig` and are per-deployment:

| Setting | Default | Meaning |
|---|---|---|
| `memory_answer_threshold` | 0.85 | confidence needed to replay an answer |
| `memory_context_threshold` | 0.15 | floor for spending prompt tokens |
| `context_limit` | 5 | memories injected into a prompt |
| `min_answer_chars` | 24 | shorter stored answers are unusable |
| `max_replay_age_days` | 90 | older memories inform, never replay |

---

## 7. Measured behaviour

`scripts/benchmark_atlas.py`:

| Metric | Result |
|---|---|
| Plan overhead (pure) | **30 µs** p50 · 76 µs p95 |
| Memory-answered turn | **1.6 ms** |
| Model-answered turn (250 ms provider) | 265 ms |
| Speedup on a memory hit | **161×** |
| Calls avoided, realistic session | **8/15 (53%)** |
| False replays | **0** |
| Near-miss precision | **6/6** |

The precision row matters more than the hit rate. A high hit rate achieved by
replaying answers to questions the user did not ask is a correctness failure,
not an optimisation, so the benchmark measures false replays explicitly:

```
[ok] replayed      how should we position the launch film   ← exact repeat
[ok] called model  how should we position the teaser film   ← different asset
[ok] called model  what should we charge for the launch film
[ok] called model  who should direct the launch film
[ok] called model  render the launch film in 4k
[ok] called model  should we position the campaign around price
```

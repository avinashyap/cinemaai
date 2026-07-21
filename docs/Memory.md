# CinemaAI Memory Architecture

The memory system is the reason Atlas can answer without calling a model. It
is built as three swappable interfaces and six semantic domains, so the
storage engine, the ranking strategy and the embedding vendor can each be
replaced independently — without touching Atlas, the API or the frontend.

---

## 1. Layers

```
┌──────────────────────────────────────────────────────────────────────┐
│  CALLERS            Atlas · agents · HTTP API                        │
│                     (talk only to MemoryManager)                     │
└───────────────────────────────┬──────────────────────────────────────┘
                                │
┌───────────────────────────────▼──────────────────────────────────────┐
│  MemoryManager            one entry point, six domains               │
│    .conversation  .long_term  .semantic  .project  .brand  .creative │
│    .recall_across([...])   .warm()   .stats()                        │
└───────────────────────────────┬──────────────────────────────────────┘
                                │
┌───────────────────────────────▼──────────────────────────────────────┐
│  MemoryCollection         remember() · recall() · forget()           │
│                           composes one of each interface below       │
└──────┬─────────────────────┬──────────────────────┬──────────────────┘
       │                     │                      │
┌──────▼────────┐   ┌────────▼─────────┐   ┌────────▼──────────────────┐
│ RecordStore   │   │ SearchIndex      │   │ EmbeddingProvider         │
│ (durability)  │   │ (ranking)        │   │ (representation)          │
├───────────────┤   ├──────────────────┤   ├───────────────────────────┤
│ JsonlRecord   │   │ Lexical  ◀ default│  │ Null      ◀ default       │
│ InMemory      │   │ Vector           │   │ Hashing                   │
│ ─────────────  │   │ Hybrid (RRF)     │   │ OpenAI                    │
│ future:       │   │ future:          │   │ future:                   │
│ SQLite, PG,   │   │ pgvector, FAISS, │   │ Voyage, Cohere,           │
│ S3            │   │ LanceDB, Chroma  │   │ local sentence models     │
└───────────────┘   └──────────────────┘   └───────────────────────────┘
```

Nothing above the interface line names a vendor, a model, a dimension count
or a file format. That is what makes the bottom row replaceable.

---

## 2. The six domains

Each is a separate collection, not a tag on a shared pile. Isolation is the
point: recalling brand rules must never surface yesterday's small talk.

| Domain | Holds | Why separate |
|---|---|---|
| **Conversation** | Every turn Atlas takes | High volume, recency-weighted. Read before each LLM call. |
| **Long-term** | Durable facts and preferences | Small enough to load wholesale into a prompt. |
| **Semantic** | Embedded knowledge chunks, documents | The Phase 4 knowledge engine builds here. |
| **Project** | Per-project decisions and milestones | Almost always filtered by project before ranking. |
| **Brand** | Voice, positioning, visual identity | Brand *constrains* work; it must not drift. |
| **Creative** | Concepts, treatments, rejections | Rejections matter — otherwise Atlas re-pitches what was killed. |

---

## 3. Recall flow

```
        user utterance
              │
              ▼
    ┌───────────────────┐
    │ MemoryQuery       │  text · limit · project · tags · since/until
    └─────────┬─────────┘
              │  filters applied FIRST — narrowing is also an optimisation
              ▼
    ┌───────────────────┐
    │ candidate records │
    └─────────┬─────────┘
              │
      ┌───────┴────────┐
      ▼                ▼
 ┌─────────┐     ┌──────────┐        embeddings only computed when an
 │ lexical │     │  vector  │◀────── embedder is enabled AND the index
 │ ranking │     │ ranking  │        actually requires them
 └────┬────┘     └────┬─────┘
      └───────┬───────┘
              ▼
      ┌───────────────┐
      │ RRF fusion    │  rank-based, so the two scales never need tuning
      └───────┬───────┘
              ▼
        ranked MemoryHits  (record + score + which index found it)
```

**Why Reciprocal Rank Fusion rather than a weighted sum.** Lexical overlap and
cosine similarity are not on comparable scales, so adding them means the
effective weighting drifts silently as either distribution changes. RRF uses
only rank position — it is scale-free, needs no per-collection tuning, and
naturally rewards a record that both strategies found.

---

## 4. Write flow

```
remember(text, project=, tags=, payload=)
        │
        ├─▶ embed text            (skipped entirely if no embedder)
        │        │
        │        └─ on failure → empty vector, write still proceeds
        │
        ├─▶ RecordStore.put()     durable, append-only JSONL
        │
        └─▶ SearchIndex.add()     immediately recallable
```

A failed embedding degrades ranking. It never loses the write — losing
semantic recall is recoverable, losing the user's memory is not.

---

## 5. Configuration

Everything is selected by name through the registry:

```bash
CINEMAAI_MEMORY_DIR=memory              # where records live
CINEMAAI_EMBEDDING_PROVIDER=null        # null | hashing | openai
CINEMAAI_MEMORY_INDEX=auto              # auto | lexical | vector | hybrid
```

`auto` picks `hybrid` when an embedder is enabled and `lexical` otherwise.
Two safety behaviours are deliberate:

- Configuring `openai` **without** a key falls back to `null` rather than
  raising. A missing key degrades recall; it must never take the API down.
- Configuring `vector` **without** an embedder falls back to `lexical`. A
  vector index with nothing to compare against returns *nothing at all*, which
  looks like data loss. Wrong-but-working beats silently empty.

### Turning on real embeddings

```bash
CINEMAAI_EMBEDDING_PROVIDER=openai
OPENAI_API_KEY=sk-...
```

No code change, no migration, no caller update. Read the performance note in
§7 first.

---

## 6. On-disk layout

```
memory/
├── collections/
│   ├── conversation.jsonl
│   ├── long_term.jsonl
│   ├── semantic.jsonl
│   ├── project.jsonl
│   ├── brand.jsonl
│   └── creative.jsonl
├── .migrated              marker — legacy import runs once
└── Memory/                legacy Node layout, left in place as a rollback
```

JSONL rather than one JSON array: appending is O(1) instead of rewriting the
file, and a torn final line from an interrupted write costs one record rather
than the whole collection. Both behaviours are covered by tests.

Data written by the old Node server is imported automatically on first boot.
The original files are **not** deleted, so rollback stays possible.

---

## 7. Performance

Measured on the development machine (`scripts/benchmark_memory.py`):

| Records | Write p50 | Recall p50 | Recall p95 |
|---|---|---|---|
| 100 | 0.30 ms | 0.25 ms | 0.41 ms |
| 500 | 0.39 ms | 1.13 ms | 2.29 ms |
| 1 000 | 0.32 ms | 2.28 ms | 5.32 ms |
| 5 000 | 0.32 ms | 13.44 ms | 16.15 ms |

Cold start — load and index 2 000 records across all six collections: **22 ms**.

Recall is O(n) over the collection. At present scale that is comfortably
inside the 1s voice budget, and recall runs *in parallel* with delegation
rather than ahead of it.

**Before enabling embeddings, read this.** Vector scoring is an exact
brute-force cosine scan in pure Python:

| Configuration | 1 000 records | extrapolated 10 000 |
|---|---|---|
| lexical | 2.1 ms | ~21 ms |
| hybrid, 256-dim | 30.6 ms | ~306 ms |
| hybrid, 1536-dim (OpenAI width) | 149.8 ms | **~1.5 s** |

At 1536 dimensions the linear scan crosses the 1s voice budget somewhere
around 10k conversation records. Two mitigations, both behind the existing
`SearchIndex` interface and therefore invisible to callers:

1. Vectorise the scan with numpy — 10–50× for one dependency.
2. Move to a real vector store (pgvector, LanceDB, Chroma).

Exact brute force was chosen deliberately for Phase 2: it is more accurate
than approximate search, needs no dependency or service, and the swap is a
config change when the data justifies it.

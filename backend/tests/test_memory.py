"""Memory system tests.

The point of this suite is not only that memory works, but that the seams hold:
swapping an embedder or an index must change ranking without changing any
caller. Several tests below therefore assert against the *interfaces* rather
than the default implementations.
"""
from __future__ import annotations

import pytest

from cinemaai.memory import (MemoryKind, MemoryManager, MemoryQuery,
                             MemoryRecord)
from cinemaai.memory.collections import ConversationMemory, MemoryCollection
from cinemaai.memory.providers.embeddings import (HashingEmbeddingProvider,
                                                  NullEmbeddingProvider)
from cinemaai.memory.providers.indexes import (HybridIndex, LexicalIndex,
                                               VectorIndex)
from cinemaai.memory.providers.stores import (InMemoryRecordStore,
                                              JsonlRecordStore)
from cinemaai.memory.registry import (UnknownProviderError, build_embedder,
                                      build_index)


@pytest.fixture
def manager(tmp_path) -> MemoryManager:
    return MemoryManager(tmp_path)


# ------------------------------------------------------------------- records
def test_record_round_trips_through_dict():
    record = MemoryRecord(text="a cinematic launch film",
                          kind=MemoryKind.CREATIVE, project="orbit",
                          tags=["film"], payload={"note": "kept"})
    restored = MemoryRecord.from_dict(record.to_dict())
    assert restored.id == record.id
    assert restored.kind is MemoryKind.CREATIVE
    assert restored.payload == {"note": "kept"}


def test_query_filters_are_applied_before_ranking():
    query = MemoryQuery(text="x", project="orbit", tags=["film"])
    assert query.matches(MemoryRecord(text="x", project="orbit",
                                      tags=["film"]))
    assert not query.matches(MemoryRecord(text="x", project="apex",
                                          tags=["film"]))
    assert not query.matches(MemoryRecord(text="x", project="orbit",
                                          tags=["audio"]))


# -------------------------------------------------------------------- stores
@pytest.mark.asyncio
async def test_jsonl_store_persists_across_instances(tmp_path):
    path = tmp_path / "c.jsonl"
    first = JsonlRecordStore(path)
    await first.put(MemoryRecord(text="survives restart", id="fixed"))

    second = JsonlRecordStore(path)
    assert (await second.get("fixed")).text == "survives restart"


@pytest.mark.asyncio
async def test_jsonl_store_survives_a_torn_final_line(tmp_path):
    """An interrupted write must cost one record, not the whole collection."""
    path = tmp_path / "c.jsonl"
    store = JsonlRecordStore(path)
    await store.put(MemoryRecord(text="good record", id="good"))
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"id": "torn", "text": "half')

    reopened = JsonlRecordStore(path)
    records = await reopened.all()
    assert [r.id for r in records] == ["good"]


@pytest.mark.asyncio
async def test_jsonl_store_replaces_rather_than_duplicates(tmp_path):
    store = JsonlRecordStore(tmp_path / "c.jsonl")
    await store.put(MemoryRecord(text="v1", id="same"))
    await store.put(MemoryRecord(text="v2", id="same"))

    records = await store.all()
    assert len(records) == 1
    assert records[0].text == "v2"


@pytest.mark.asyncio
async def test_jsonl_store_delete(tmp_path):
    store = JsonlRecordStore(tmp_path / "c.jsonl")
    await store.put(MemoryRecord(text="temp", id="gone"))
    assert await store.delete("gone") is True
    assert await store.delete("gone") is False
    assert await JsonlRecordStore(tmp_path / "c.jsonl").all() == []


# ------------------------------------------------------------------- indexes
def test_lexical_scoring_matches_the_original_js_formula():
    """Ranking parity with the shipped app is a hard requirement."""
    # hits / sqrt(len(entry_terms)) — 2 hits over 4 terms.
    assert LexicalIndex.score(["a", "b"], ["a", "b", "c", "d"]) == 1.0
    assert LexicalIndex.score([], ["a"]) == 0.0
    assert LexicalIndex.score(["a"], []) == 0.0


@pytest.mark.asyncio
async def test_lexical_empty_query_falls_back_to_recency():
    index = LexicalIndex()
    older = MemoryRecord(text="older", ts=1_000)
    newer = MemoryRecord(text="newer", ts=2_000)
    for record in (older, newer):
        await index.add(record)

    hits = await index.search(MemoryQuery(text=""), [older, newer])
    assert [h.record.text for h in hits] == ["newer", "older"]


@pytest.mark.asyncio
async def test_vector_index_ranks_by_cosine_similarity():
    index = VectorIndex()
    aligned = MemoryRecord(text="aligned", embedding=[1.0, 0.0])
    diagonal = MemoryRecord(text="diagonal", embedding=[0.7, 0.7])
    orthogonal = MemoryRecord(text="orthogonal", embedding=[0.0, 1.0])
    for record in (aligned, diagonal, orthogonal):
        await index.add(record)

    hits = await index.search(MemoryQuery(text="q"),
                              [aligned, diagonal, orthogonal],
                              query_vector=[1.0, 0.0])
    # Orthogonal scores zero and is dropped entirely.
    assert [h.record.text for h in hits] == ["aligned", "diagonal"]
    assert hits[0].score == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_vector_index_returns_nothing_without_a_query_vector():
    index = VectorIndex()
    record = MemoryRecord(text="x", embedding=[1.0])
    await index.add(record)
    assert await index.search(MemoryQuery(text="x"), [record]) == []


@pytest.mark.asyncio
async def test_hybrid_rewards_records_found_by_both_strategies():
    lexical, vector = LexicalIndex(), VectorIndex()
    hybrid = HybridIndex(lexical, vector)

    both = MemoryRecord(text="cinematic launch film", embedding=[1.0, 0.0])
    lexical_only = MemoryRecord(text="cinematic launch film",
                                embedding=[0.0, 1.0])
    vector_only = MemoryRecord(text="unrelated words", embedding=[1.0, 0.0])
    for record in (both, lexical_only, vector_only):
        await hybrid.add(record)

    hits = await hybrid.search(MemoryQuery(text="cinematic launch"),
                               [both, lexical_only, vector_only],
                               query_vector=[1.0, 0.0])
    assert hits[0].record is both
    assert hits[0].source == "hybrid"


@pytest.mark.asyncio
async def test_hybrid_degrades_to_lexical_when_vectors_are_absent():
    hybrid = HybridIndex(LexicalIndex(), VectorIndex())
    record = MemoryRecord(text="cinematic launch film")
    await hybrid.add(record)

    hits = await hybrid.search(MemoryQuery(text="cinematic"), [record])
    assert len(hits) == 1
    assert hits[0].source == "lexical"


# ---------------------------------------------------------------- embeddings
@pytest.mark.asyncio
async def test_null_provider_is_disabled_and_returns_empty_vectors():
    provider = NullEmbeddingProvider()
    assert provider.enabled is False
    assert await provider.embed(["a", "b"]) == [[], []]


@pytest.mark.asyncio
async def test_hashing_provider_is_deterministic_and_normalized():
    provider = HashingEmbeddingProvider(dimensions=64)
    first, second = await provider.embed(["launch film", "launch film"])
    assert first == second
    assert len(first) == 64
    assert sum(v * v for v in first) == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_embedding_provider_returns_one_vector_per_input():
    provider = HashingEmbeddingProvider(dimensions=16)
    assert len(await provider.embed(["a", "b", "c"])) == 3
    assert await provider.embed([]) == []


# ------------------------------------------------------------------ registry
def test_registry_builds_each_registered_embedder():
    assert build_embedder("null").enabled is False
    assert build_embedder("hashing", dimensions=32).dimensions == 32


def test_registry_rejects_an_unknown_embedder():
    with pytest.raises(UnknownProviderError):
        build_embedder("does-not-exist")


def test_registry_rejects_an_unknown_index():
    with pytest.raises(UnknownProviderError):
        build_index("does-not-exist", HashingEmbeddingProvider())


def test_auto_index_is_lexical_without_embeddings():
    assert build_index("auto", NullEmbeddingProvider()).name == "lexical"


def test_auto_index_is_hybrid_with_embeddings():
    assert build_index("auto", HashingEmbeddingProvider()).name == "hybrid"


def test_vector_index_downgrades_rather_than_returning_nothing():
    """Configuring vectors with no embedder must not silently break recall."""
    assert build_index("vector", NullEmbeddingProvider()).name == "lexical"


def test_openai_embedder_without_a_key_falls_back_to_null(monkeypatch):
    # The environment must be controlled explicitly. An empty api_key option
    # is indistinguishable from "not supplied", so the builder falls through to
    # OPENAI_API_KEY — which means this test silently passed only on machines
    # that happened to have no key configured.
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    provider = build_embedder("openai", api_key="")
    assert provider.enabled is False


def test_openai_embedder_uses_the_environment_key_when_none_is_passed(
        monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")
    provider = build_embedder("openai")
    assert provider.enabled is True
    assert provider.name == "openai"


# --------------------------------------------------------------- collections
@pytest.mark.asyncio
async def test_collection_remember_and_recall(manager):
    await manager.brand.remember("Our tone is restrained and cinematic.")
    hits = await manager.brand.recall("cinematic tone")
    assert len(hits) == 1
    assert hits[0].record.kind is MemoryKind.BRAND


@pytest.mark.asyncio
async def test_collections_are_isolated_from_each_other(manager):
    """Brand rules must never be diluted by unrelated chatter."""
    await manager.brand.remember("cinematic restraint")
    await manager.creative.remember("cinematic restraint")

    assert len(await manager.brand.recall("cinematic")) == 1
    assert len(await manager.conversation.recall("cinematic")) == 0


@pytest.mark.asyncio
async def test_conversation_indexes_both_sides_of_a_turn(manager):
    await manager.conversation.remember_turn(
        session_id="s1", user_text="what is the prediction gap",
        atlas_text="a memorable angle nobody expects", executives=["Mercer"])

    # Findable by the user's phrasing...
    assert await manager.conversation.recall("prediction gap")
    # ...and by Atlas's answer.
    assert await manager.conversation.recall("memorable angle")


@pytest.mark.asyncio
async def test_recall_respects_limit_and_project(manager):
    for i in range(6):
        await manager.project.remember(f"milestone {i} shipped",
                                       project="orbit" if i % 2 else "apex")

    assert len(await manager.project.recall("milestone", limit=2)) == 2
    scoped = await manager.project.recall(
        MemoryQuery(text="milestone", project="orbit", limit=10))
    assert all(h.record.project == "orbit" for h in scoped)


@pytest.mark.asyncio
async def test_forget_removes_from_store_and_index(manager):
    record = await manager.creative.remember("neon cyberpunk treatment")
    assert await manager.creative.recall("cyberpunk")

    assert await manager.creative.forget(record.id) is True
    assert await manager.creative.recall("cyberpunk") == []


@pytest.mark.asyncio
async def test_recall_across_merges_domains(manager):
    await manager.brand.remember("cinematic restraint is the house style")
    await manager.creative.remember("cinematic reference: Blade Runner")
    await manager.conversation.remember("unrelated small talk")

    hits = await manager.recall_across(["brand", "creative"], "cinematic")
    kinds = {h.record.kind for h in hits}
    assert kinds == {MemoryKind.BRAND, MemoryKind.CREATIVE}


@pytest.mark.asyncio
async def test_memory_survives_a_restart(tmp_path):
    first = MemoryManager(tmp_path)
    await first.brand.remember("the house style is restraint")

    second = MemoryManager(tmp_path)
    hits = await second.brand.recall("house style")
    assert hits and hits[0].record.text == "the house style is restraint"


@pytest.mark.asyncio
async def test_stats_reports_configuration_and_counts(manager):
    await manager.conversation.remember("one")
    stats = await manager.stats()
    assert stats["collections"]["conversation"]["records"] == 1
    assert set(stats["collections"]) == {k.value for k in MemoryKind}


# ------------------------------------------------------------ swappability
@pytest.mark.asyncio
async def test_the_same_collection_works_with_a_swapped_embedder(tmp_path):
    """The seam test: change the provider, change nothing else."""
    lexical_only = ConversationMemory(store=InMemoryRecordStore())
    assert lexical_only.index.name == "lexical"

    embedded = ConversationMemory(store=InMemoryRecordStore(),
                                  embedder=HashingEmbeddingProvider(64))
    assert embedded.index.name == "hybrid"

    # Identical calling code against both.
    for collection in (lexical_only, embedded):
        await collection.remember("a cinematic launch film for a fintech")
        hits = await collection.recall("cinematic launch")
        assert hits, f"{collection.index.name} returned nothing"


@pytest.mark.asyncio
async def test_embeddings_are_stored_when_a_provider_is_active(tmp_path):
    collection = MemoryCollection(store=InMemoryRecordStore(),
                                  embedder=HashingEmbeddingProvider(32))
    record = await collection.remember("vectors are populated")
    assert record.embedding and len(record.embedding) == 32


@pytest.mark.asyncio
async def test_a_failing_embedder_never_loses_the_write(tmp_path):
    """Losing semantic ranking is recoverable; losing the memory is not."""

    class BrokenEmbedder(HashingEmbeddingProvider):
        async def embed(self, texts):
            return [[] for _ in texts]

    collection = MemoryCollection(store=InMemoryRecordStore(),
                                  embedder=BrokenEmbedder(16))
    await collection.remember("still durable")

    assert len(await collection.all()) == 1
    assert await collection.recall("durable")

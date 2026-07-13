"""Knowledge registry: versioned standards as single source of truth."""
from __future__ import annotations

import pytest

from cinemaai.observability.knowledge import (KnowledgeNotFoundError,
                                              KnowledgeRegistry)

ROOT = "knowledge"


def test_both_standards_are_ingested():
    registry = KnowledgeRegistry(ROOT)
    assert set(registry.available()) == {"creative_standards",
                                         "production_standards"}


def test_documents_are_verbatim_not_rewritten():
    """Ingestion must not alter the source documents."""
    registry = KnowledgeRegistry(ROOT)
    creative = registry.load("creative_standards")
    production = registry.load("production_standards")
    assert creative.line_count == 1448
    assert production.line_count == 290
    assert creative.content_hash and production.content_hash


def test_version_resolution_and_pinning():
    registry = KnowledgeRegistry(ROOT)
    assert registry.available_versions("creative_standards") == ["v1.0"]
    assert registry.resolve_version("creative_standards") == "v1.0"

    pinned = KnowledgeRegistry(ROOT, pinned={"creative_standards": "v9.9"})
    with pytest.raises(KnowledgeNotFoundError, match="v9.9"):
        pinned.resolve_version("creative_standards")


def test_missing_document_fails_clearly():
    registry = KnowledgeRegistry(ROOT)
    with pytest.raises(KnowledgeNotFoundError, match="nonexistent"):
        registry.load("nonexistent")


def test_section_extraction_returns_a_slice_not_the_whole_corpus():
    registry = KnowledgeRegistry(ROOT)
    document = registry.load("creative_standards")
    sections = document.sections()
    assert len(sections) > 5

    slice_ = document.extract(["camera"])
    assert len(slice_) < len(document.text)     # a slice, not the whole document
    assert "camera" in slice_.lower()


def test_unmatched_keywords_degrade_to_full_text_not_empty():
    """A bad keyword must never leave an agent with no standards at all."""
    registry = KnowledgeRegistry(ROOT)
    document = registry.load("creative_standards")
    assert document.extract(["zzz-nonexistent"]) == document.text


def test_registry_caches_loads():
    registry = KnowledgeRegistry(ROOT)
    first = registry.load("production_standards")
    assert registry.load("production_standards") is first

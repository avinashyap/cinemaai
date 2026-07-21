"""CinemaAI memory system.

Six memory domains over three swappable interfaces (RecordStore, SearchIndex,
EmbeddingProvider). See docs/Memory.md for the architecture.
"""
from __future__ import annotations

from .collections import (BrandMemory, ConversationMemory, CreativeMemory,
                          LongTermMemory, MemoryCollection, ProjectMemory,
                          SemanticMemory)
from .interfaces import EmbeddingProvider, RecordStore, SearchIndex
from .manager import MemoryManager
from .registry import build_embedder, build_index
from .types import MemoryHit, MemoryKind, MemoryQuery, MemoryRecord

__all__ = [
    "BrandMemory", "ConversationMemory", "CreativeMemory", "LongTermMemory",
    "MemoryCollection", "ProjectMemory", "SemanticMemory",
    "EmbeddingProvider", "RecordStore", "SearchIndex",
    "MemoryManager", "build_embedder", "build_index",
    "MemoryHit", "MemoryKind", "MemoryQuery", "MemoryRecord",
]

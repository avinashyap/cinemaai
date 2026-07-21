"""Memory system benchmarks.

Answers the questions that decide whether this design survives Phase 3:
how long does recall take as the archive grows, and what does turning on
embeddings cost?

    python scripts/benchmark_memory.py
"""
from __future__ import annotations

import asyncio
import statistics
import sys
import tempfile
import time
from pathlib import Path

from cinemaai.memory import MemoryManager
from cinemaai.memory.providers.embeddings import (HashingEmbeddingProvider,
                                                  NullEmbeddingProvider)

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

VOCAB = ["launch", "film", "cinematic", "positioning", "prediction", "gap",
         "brand", "fintech", "campaign", "treatment", "render", "pipeline",
         "client", "proposal", "retainer", "concept", "story", "shot"]


def synthetic(i: int) -> str:
    words = [VOCAB[(i * 7 + j * 3) % len(VOCAB)] for j in range(12)]
    return " ".join(words)


async def timed(coro_factory, iterations: int) -> tuple[float, float]:
    samples = []
    for _ in range(iterations):
        start = time.perf_counter()
        await coro_factory()
        samples.append((time.perf_counter() - start) * 1000)
    samples.sort()
    p95 = samples[min(len(samples) - 1, int(len(samples) * 0.95))]
    return statistics.median(samples), p95


async def bench_scale(sizes: list[int], iterations: int = 30) -> None:
    print("\n--- recall latency vs archive size (lexical, no embeddings) ---")
    print(f"{'records':>10}{'write p50':>12}{'recall p50':>13}"
          f"{'recall p95':>13}")
    print("-" * 48)

    for size in sizes:
        with tempfile.TemporaryDirectory() as directory:
            manager = MemoryManager(directory, embedder=NullEmbeddingProvider())
            for i in range(size):
                await manager.conversation.remember(synthetic(i))

            write_p50, _ = await timed(
                lambda: manager.conversation.remember("a new cinematic turn"),
                min(iterations, 20))
            recall_p50, recall_p95 = await timed(
                lambda: manager.conversation.recall("cinematic launch film"),
                iterations)
            print(f"{size:>10}{write_p50:>12.2f}{recall_p50:>13.2f}"
                  f"{recall_p95:>13.2f}")


async def bench_indexes(size: int = 1000, iterations: int = 30) -> None:
    print(f"\n--- index comparison at {size} records ---")
    print(f"{'configuration':<34}{'write p50':>12}{'recall p50':>13}")
    print("-" * 59)

    configs = {
        "lexical (null embedder)": NullEmbeddingProvider(),
        "hybrid (hashing, 256d)": HashingEmbeddingProvider(256),
    }
    for label, embedder in configs.items():
        with tempfile.TemporaryDirectory() as directory:
            manager = MemoryManager(directory, embedder=embedder)
            for i in range(size):
                await manager.conversation.remember(synthetic(i))

            write_p50, _ = await timed(
                lambda: manager.conversation.remember("a new cinematic turn"),
                min(iterations, 20))
            recall_p50, _ = await timed(
                lambda: manager.conversation.recall("cinematic launch film"),
                iterations)
            print(f"{label:<34}{write_p50:>12.2f}{recall_p50:>13.2f}")


async def bench_startup(size: int = 2000) -> None:
    print(f"\n--- cold start (load + index {size} records) ---")
    with tempfile.TemporaryDirectory() as directory:
        manager = MemoryManager(directory)
        for i in range(size):
            await manager.conversation.remember(synthetic(i))

        reopened = MemoryManager(directory)
        start = time.perf_counter()
        await reopened.warm()
        elapsed = (time.perf_counter() - start) * 1000
        print(f"warm() over 6 collections: {elapsed:.1f} ms")


async def main() -> int:
    await bench_scale([100, 500, 1000, 5000])
    await bench_indexes()
    await bench_startup()
    print("\nTarget: recall must stay far below the 1s voice budget, since it "
          "runs in parallel with delegation on every turn.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

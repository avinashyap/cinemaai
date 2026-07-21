"""Atlas benchmarks: orchestration overhead and LLM calls avoided.

Answers the two questions Phase 3 is judged on:

  1. What does putting Atlas in front of every request cost in latency?
  2. How many model calls does memory actually save, and does it ever
     serve a wrong answer?

The second matters more. A high hit rate is worthless if it is achieved by
replaying answers to questions the user did not ask, so this measures false
replays explicitly rather than reporting a hit rate alone.

    python scripts/benchmark_atlas.py
"""
from __future__ import annotations

import asyncio
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from cinemaai.atlas import Atlas, Route  # noqa: E402
from cinemaai.memory import MemoryManager  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass


ANSWER = ("Lead with the prediction gap — the angle nobody expects, delivered "
          "in our cinematic language. Mercer has the positioning.")


def model(delay_ms: float = 0.0):
    """A stand-in model. `delay_ms` approximates real provider latency."""
    calls = {"n": 0}

    async def stream(_request):
        calls["n"] += 1
        if delay_ms:
            await asyncio.sleep(delay_ms / 1000)
        yield ANSWER

    return stream, calls


async def drain(atlas: Atlas, utterance: str, **kwargs) -> dict:
    last = {}
    async for event in atlas.run_turn(utterance, **kwargs):
        if event["type"] == "done":
            last = event
    return last


async def bench_overhead(iterations: int = 200) -> None:
    print("\n--- orchestration overhead (plan only, no I/O) ---")
    with tempfile.TemporaryDirectory() as directory:
        atlas = Atlas(MemoryManager(directory))
        utterance = ("We just got a lead from a fintech founder — are they a "
                     "fit, and how would we price a launch film?")

        samples = []
        for _ in range(iterations):
            start = time.perf_counter()
            atlas.orchestrate(utterance)
            samples.append((time.perf_counter() - start) * 1_000_000)
        samples.sort()
        p95 = samples[int(len(samples) * 0.95)]
        print(f"plan p50: {statistics.median(samples):.1f} µs   "
              f"p95: {p95:.1f} µs")


async def bench_turn_latency(iterations: int = 30) -> None:
    print("\n--- turn latency: memory hit vs model call ---")
    with tempfile.TemporaryDirectory() as directory:
        atlas = Atlas(MemoryManager(directory))
        # 250ms is a realistic time-to-first-token for a hosted model.
        atlas.stream_fn, _ = model(delay_ms=250)
        question = "how should we position the launch film"

        await drain(atlas, question)          # seed memory

        replay, fresh = [], []
        for i in range(iterations):
            start = time.perf_counter()
            result = await drain(atlas, question)
            elapsed = (time.perf_counter() - start) * 1000
            (replay if result["route"] == Route.MEMORY.value
             else fresh).append(elapsed)

            start = time.perf_counter()
            await drain(atlas, f"a brand new unrelated question number {i}")
            fresh.append((time.perf_counter() - start) * 1000)

        if replay:
            print(f"memory hit  p50: {statistics.median(replay):>7.1f} ms")
        if fresh:
            print(f"model call  p50: {statistics.median(fresh):>7.1f} ms")
        if replay and fresh:
            speedup = statistics.median(fresh) / statistics.median(replay)
            print(f"speedup        : {speedup:>7.1f}x")


async def bench_cost_saving() -> None:
    """Realistic session: repeats, rephrasings and genuinely new questions."""
    print("\n--- cost saving over a realistic session ---")

    unique = [
        "how should we position the launch film",
        "what should we charge for a sixty second spot",
        "where is the Aurora account in our process",
        "how do we render the final shot",
        "qualify this fintech lead for me",
    ]
    # Each unique question, then exact repeats (a user re-asking, a demo being
    # run twice, a page reload), then genuinely new questions.
    session = unique + unique + unique[:3] + [
        "plan the launch campaign for the brand film",
        "tighten the story so it lands emotionally",
    ]

    with tempfile.TemporaryDirectory() as directory:
        atlas = Atlas(MemoryManager(directory))
        atlas.stream_fn, calls = model()

        routes = {r.value: 0 for r in Route}
        wrong_replays = 0
        answers: dict[str, str] = {}

        for utterance in session:
            result = await drain(atlas, utterance)
            routes[result["route"]] += 1
            if result["route"] == Route.MEMORY.value:
                # A replay is only correct if this exact question was asked
                # before. Anything else is a false hit.
                if utterance not in answers:
                    wrong_replays += 1
            answers.setdefault(utterance, result["full"])

        total = len(session)
        avoided = routes[Route.MEMORY.value]
        print(f"turns              : {total}")
        print(f"model calls made   : {calls['n']}")
        print(f"answered by memory : {avoided}")
        print(f"calls avoided      : {avoided}/{total} "
              f"({avoided / total * 100:.0f}%)")
        print(f"false replays      : {wrong_replays}  "
              f"{'<-- CORRECTNESS FAILURE' if wrong_replays else '(none)'}")

        # At ~$0.01 per turn on a mid-tier model, over a demo session.
        print(f"cost at $0.01/call : ${calls['n'] * 0.01:.2f} "
              f"vs ${total * 0.01:.2f} unoptimised")


async def bench_precision() -> None:
    """The safety check: near-miss questions must NOT be replayed."""
    print("\n--- replay precision (near-miss questions) ---")
    seeded = "how should we position the launch film"
    probes = [
        ("how should we position the launch film", True),   # exact
        ("how should we position the teaser film", False),  # different asset
        ("what should we charge for the launch film", False),
        ("who should direct the launch film", False),
        ("render the launch film in 4k", False),
        ("should we position the campaign around price", False),
    ]

    with tempfile.TemporaryDirectory() as directory:
        atlas = Atlas(MemoryManager(directory))
        atlas.stream_fn, _ = model()
        await drain(atlas, seeded)

        correct = 0
        for probe, should_replay in probes:
            result = await drain(atlas, probe)
            replayed = result["route"] == Route.MEMORY.value
            ok = replayed == should_replay
            correct += ok
            mark = "ok  " if ok else "FAIL"
            verdict = "replayed" if replayed else "called model"
            print(f"  [{mark}] {verdict:<13} {probe}")
        print(f"precision: {correct}/{len(probes)}")


async def main() -> int:
    await bench_overhead()
    await bench_turn_latency()
    await bench_cost_saving()
    await bench_precision()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

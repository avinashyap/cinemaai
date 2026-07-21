"""Live end-to-end demonstration against a real model.

Drives real turns through the running API and shows, for each one: the mode
Atlas classified it as, the route it resolved through, how many orchestration
events reached Mission Control, the latency, and what Atlas actually said.

    python scripts/demo_live.py

Requires the API to be running (`cinemaai-api`) and a provider key in .env.
Makes genuine, billable calls — a handful of short turns.
"""
from __future__ import annotations

import asyncio
import json
import sys
import time

import httpx

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

BASE = "http://localhost:8787"

SCRIPT = [
    ("CONVERSATION", "Hi"),
    ("CONVERSATION", "How are you?"),
    ("CONVERSATION", "Tell me a joke."),
    ("KNOWLEDGE", "What is Docker?"),
    ("KNOWLEDGE", "Compare GPT and Claude."),
    ("REASONING", "Help me decide between two launch dates for the brand film"),
    ("EXECUTION", "Create a launch campaign for a fintech brand film."),
    ("EXECUTION", "Create a launch campaign for a fintech brand film."),  # repeat
]


async def listen(events: list, stop: asyncio.Event) -> None:
    async with httpx.AsyncClient(timeout=None) as client:
        async with client.stream("GET", f"{BASE}/api/orchestrate/stream") as r:
            async for line in r.aiter_lines():
                if line.startswith("data:"):
                    try:
                        events.append(json.loads(line[5:]))
                    except json.JSONDecodeError:
                        pass
                if stop.is_set():
                    break


async def turn(utterance: str) -> tuple[str, dict, float, float]:
    started = time.perf_counter()
    first_token = None
    mode, done = None, None
    async with httpx.AsyncClient(timeout=120) as client:
        async with client.stream("POST", f"{BASE}/api/atlas/turn",
                                 json={"utterance": utterance,
                                       "sessionId": "demo"}) as r:
            async for line in r.aiter_lines():
                if not line.startswith("data: "):
                    continue
                payload = json.loads(line[6:])
                if "intent" in payload:
                    mode = payload["intent"]["mode"]
                if "token" in payload and first_token is None:
                    first_token = (time.perf_counter() - started) * 1000
                if payload.get("done"):
                    done = payload
    total = (time.perf_counter() - started) * 1000
    return mode, done, first_token or total, total


def wrap(text: str, width: int = 74, indent: str = " " * 6) -> str:
    words, lines, line = text.split(), [], ""
    for w in words:
        if len(line) + len(w) + 1 > width:
            lines.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    if line:
        lines.append(line)
    return "\n".join(indent + ln for ln in lines)


async def main() -> int:
    events: list = []
    stop = asyncio.Event()
    listener = asyncio.create_task(listen(events, stop))
    await asyncio.sleep(1.0)

    print("\n" + "=" * 80)
    print("  CinemaAI — live demonstration against a real model")
    print("=" * 80)

    totals = {"llm": 0, "avoided": 0}

    for expected, utterance in SCRIPT:
        before = len(events)
        mode, done, first_ms, total_ms = await turn(utterance)
        await asyncio.sleep(0.8)
        panel = [e for e in events[before:]
                 if str(e.get("type", "")).startswith("atlas_")]

        trace = done.get("trace", {})
        totals["llm"] += trace.get("llmCalls", 0)
        totals["avoided"] += trace.get("llmCallsAvoided", 0)

        ok = (mode or "").upper() == expected
        print(f"\n{'─' * 80}")
        print(f'  USER   "{utterance}"')
        print(f"  MODE   {mode:<13} {'✓' if ok else '✗ expected ' + expected}")
        print(f"  ROUTE  {done['route']:<13} "
              f"llm calls: {trace.get('llmCalls', 0)}  "
              f"avoided: {trace.get('llmCallsAvoided', 0)}")
        print(f"  PANEL  {len(panel)} orchestration events"
              f"{'   (Mission Control stays hidden)' if not panel else ''}")
        print(f"  SPEED  first token {first_ms:.0f} ms · total {total_ms:.0f} ms")
        print("  ATLAS")
        print(wrap(done["full"].strip()))

    stop.set()
    listener.cancel()

    print(f"\n{'═' * 80}")
    turns = len(SCRIPT)
    print(f"  {turns} turns   ·   {totals['llm']} model calls   ·   "
          f"{totals['avoided']} avoided "
          f"({totals['avoided'] / turns * 100:.0f}%)")
    print("═" * 80 + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

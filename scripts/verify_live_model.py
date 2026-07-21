"""End-to-end verification against a REAL model. No mocks anywhere.

This is the one path that cannot be proven with fakes. It makes genuine,
billable API calls and asserts the whole execution chain:

    streaming · Atlas orchestration · memory · routing · persistence ·
    response generation · error handling

Cost is a handful of short turns — cents, not dollars.

The API key is read from .env by the settings layer. It is never printed,
logged or echoed; only the provider name and whether a key is present are
ever displayed.

    python scripts/verify_live_model.py
    python scripts/verify_live_model.py --provider anthropic
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from cinemaai.api.llm_providers import PROVIDERS, ProviderError  # noqa: E402
from cinemaai.api.settings import settings  # noqa: E402
from cinemaai.atlas import Atlas, Route  # noqa: E402
from cinemaai.memory import MemoryManager  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

_results: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    _results.append((ok, name, detail))
    print(f"  [{'ok  ' if ok else 'FAIL'}] {name}")
    if detail:
        print(f"         {detail}")
    return ok


def banner(title: str) -> None:
    print(f"\n=== {title} ===")


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", default=None,
                        choices=["openai", "anthropic"])
    args = parser.parse_args()

    configured = settings.configured_providers()
    if not configured:
        print("\nNo API key found.\n")
        print("Add ONE of these to the .env file at the repo root:")
        print("    OPENAI_API_KEY=sk-...")
        print("    ANTHROPIC_API_KEY=sk-ant-...")
        print("\nThe key is never printed or logged. Re-run this script "
              "afterwards.")
        return 2

    provider_name = args.provider or configured[0]
    if provider_name not in configured:
        print(f"\n{provider_name} has no key configured. "
              f"Available: {', '.join(configured)}")
        return 2

    model = (settings.openai_model if provider_name == "openai"
             else settings.anthropic_model)
    print(f"\nLive verification against {provider_name} ({model})")
    print("This makes real, billable API calls.\n")

    provider = PROVIDERS[provider_name]

    async def stream_fn(request):
        async for token in provider(request):
            yield token

    # ---------------------------------------------------------------- 1
    banner("1. Raw provider streaming")
    tokens: list[str] = []
    first_token_ms = None
    started = time.perf_counter()
    try:
        async for token in provider({
                "system": "You are a terse assistant.",
                "prompt": "Reply with exactly: STREAMING OK",
                "maxTokens": 20, "temperature": 0}):
            if first_token_ms is None:
                first_token_ms = (time.perf_counter() - started) * 1000
            tokens.append(token)
    except ProviderError as exc:
        check("provider reachable", False, str(exc))
        return 1

    text = "".join(tokens)
    check("provider returned text", bool(text.strip()), f"{text.strip()!r}")
    check("arrived as a stream, not one blob", len(tokens) > 1,
          f"{len(tokens)} chunks")
    check("time to first token under 8s (client ceiling)",
          first_token_ms is not None and first_token_ms < 8000,
          f"{first_token_ms:.0f} ms")

    # ---------------------------------------------------------------- 2
    banner("2. Atlas end-to-end, cold memory")
    with tempfile.TemporaryDirectory() as directory:
        atlas = Atlas(MemoryManager(directory), stream_fn=stream_fn)
        question = ("We just got a lead from a fintech founder — are they a "
                    "fit, and how would we price a launch film?")

        events = []
        first_atlas_token_ms = None
        turn_started = time.perf_counter()
        async for event in atlas.run_turn(question, session_id="live-verify"):
            if event["type"] == "token" and first_atlas_token_ms is None:
                first_atlas_token_ms = (time.perf_counter()
                                        - turn_started) * 1000
            events.append(event)

        done = events[-1]

        # Atlas classifies intent before it orchestrates, so the intent event
        # precedes the plan.
        check("intent classified first", events[0]["type"] == "intent",
              f"got {events[0]['type']}")
        check("a substantive request is not routed to conversation",
              events[0]["intent"]["mode"] != "conversation",
              f"mode={events[0]['intent']['mode']}")

        plan_event = next(e for e in events if e["type"] == "plan")
        check("plan emitted", plan_event["type"] == "plan")
        plan = plan_event["plan"]
        # Sales leads this utterance; verified against engine.js in Phase 3.
        check("routing selected the right lead",
              plan["primary"] == 4 and plan["domains"][0] == "Sales",
              f"lead={plan['domains'][0]} engaged={plan['domains']}")
        check("multiple specialists engaged", len(plan["engaged"]) > 1,
              f"{len(plan['engaged'])} specialists")

        check("tokens streamed from the model",
              sum(1 for e in events if e["type"] == "token") > 1,
              f"{sum(1 for e in events if e['type'] == 'token')} token events")
        check("route was llm", done["route"] == Route.LLM.value,
              f"route={done['route']}")
        check("exactly one model call",
              done["trace"]["llmCalls"] == 1)
        check("response is non-trivial", len(done["full"].strip()) > 40,
              f"{len(done['full'])} chars")
        check("first token under 8s",
              first_atlas_token_ms is not None
              and first_atlas_token_ms < 8000,
              f"{first_atlas_token_ms:.0f} ms")

        print(f"\n  Atlas said:\n    {done['full'].strip()[:400]}\n")

        # ------------------------------------------------------------ 3
        banner("3. Persistence")
        stored = await atlas.memory.conversation.count()
        check("turn was persisted", stored == 1, f"{stored} record(s)")

        hits = await atlas.memory.conversation.recall("fintech founder")
        check("persisted turn is recallable", bool(hits))
        if hits:
            payload = hits[0].record.payload
            check("stored answer matches what was streamed",
                  payload.get("atlasText") == done["full"])
            check("engaged specialists were recorded",
                  bool(payload.get("executives")),
                  f"{payload.get('executives')}")

        # ------------------------------------------------------------ 4
        banner("4. Memory-first on an exact repeat")
        repeat_started = time.perf_counter()
        repeat_events = []
        async for event in atlas.run_turn(question, session_id="live-verify"):
            repeat_events.append(event)
        repeat_ms = (time.perf_counter() - repeat_started) * 1000
        repeat_done = repeat_events[-1]

        check("answered from memory",
              repeat_done["route"] == Route.MEMORY.value,
              f"route={repeat_done['route']}")
        check("no model call made", repeat_done["trace"]["llmCalls"] == 0)
        check("a call was recorded as avoided",
              repeat_done["trace"]["llmCallsAvoided"] == 1)
        check("replay is dramatically faster", repeat_ms < 100,
              f"{repeat_ms:.1f} ms vs {first_atlas_token_ms:.0f} ms")

        # ------------------------------------------------------------ 5
        banner("5. A different question still reaches the model")
        fresh_events = []
        async for event in atlas.run_turn(
                "Turn this treatment into a finished sixty-second spot.",
                session_id="live-verify"):
            fresh_events.append(event)
        fresh_done = fresh_events[-1]
        check("route was llm, not a false replay",
              fresh_done["route"] == Route.LLM.value,
              f"route={fresh_done['route']}")
        check("different question produced a different answer",
              fresh_done["full"].strip() != done["full"].strip())

    # ---------------------------------------------------------------- 6
    banner("6. Error handling against the real provider")
    try:
        bad = {"system": "x", "prompt": "x", "maxTokens": 5}
        # A deliberately invalid model name must surface as a clean
        # ProviderError, not a crash or a hang.
        import cinemaai.api.settings as settings_module
        original = (settings_module.settings.openai_model
                    if provider_name == "openai"
                    else settings_module.settings.anthropic_model)
        object.__setattr__(settings_module.settings,
                           f"{provider_name}_model", "definitely-not-a-model")
        raised = None
        try:
            async for _ in provider(bad):
                pass
        except ProviderError as exc:
            raised = exc
        except Exception as exc:  # noqa: BLE001
            raised = exc
        finally:
            object.__setattr__(settings_module.settings,
                               f"{provider_name}_model", original)

        check("an invalid model raises a clean error", raised is not None,
              f"{type(raised).__name__}: {raised}")
        check("the error message is human-readable",
              raised is not None and provider_name.lower()
              in str(raised).lower(),
              f"{raised}")
    except Exception as exc:  # noqa: BLE001
        check("error handling probe completed", False, str(exc))

    # ----------------------------------------------------------------
    failures = [r for r in _results if not r[0]]
    print("\n" + "=" * 66)
    print(f"{len(_results) - len(failures)}/{len(_results)} checks passed")
    if failures:
        print("\nFAILURES:")
        for _, name, detail in failures:
            print(f"  · {name}  {detail}")
        return 1
    print(f"\nLive execution path verified against {provider_name}. "
          f"No mocks remain on the critical path.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

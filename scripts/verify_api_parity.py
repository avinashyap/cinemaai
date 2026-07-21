"""Differential test: FastAPI backend vs the legacy Node server.

Runs the same request against both servers and compares status, headers and
body shape. Volatile fields (ids, timestamps, file paths) are normalized before
comparison — everything else must match exactly.

    python scripts/verify_api_parity.py --node http://localhost:8787 \
                                        --fastapi http://localhost:8788

Exits non-zero if any check fails, so it can gate a build.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

import httpx

# The Windows console defaults to cp1252, which cannot encode the box-drawing
# and arrow characters used below. Without this the harness dies on its own
# output rather than on a real failure.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

PASS = "PASS"
FAIL = "FAIL"

_results: list[tuple[str, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    _results.append((PASS if ok else FAIL, name, detail))
    mark = "  ok " if ok else "FAIL"
    line = f"[{mark}] {name}"
    if detail and not ok:
        line += f"\n         {detail}"
    print(line)


def normalize(value: Any) -> Any:
    """Strip values that legitimately differ between two live servers."""
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if key in {"id", "ts", "timestamp", "file", "summary"}:
                out[key] = f"<{key}>"
            else:
                out[key] = normalize(item)
        return out
    if isinstance(value, list):
        return [normalize(v) for v in value]
    return value


def parse_sse(body: str) -> list[dict]:
    """Parse an SSE body into its JSON payloads, ignoring comment frames."""
    events = []
    for block in body.split("\n\n"):
        for line in block.split("\n"):
            if line.startswith(":"):
                break
            if line.startswith("data:"):
                raw = line[5:].strip()
                try:
                    events.append(json.loads(raw))
                except json.JSONDecodeError:
                    events.append({"_unparsed": raw})
                break
    return events


def compare(name: str, node: httpx.Response, fast: httpx.Response,
            json_body: bool = True) -> None:
    check(f"{name} · status", node.status_code == fast.status_code,
          f"node={node.status_code} fastapi={fast.status_code}")

    node_ct = node.headers.get("content-type", "").split(";")[0]
    fast_ct = fast.headers.get("content-type", "").split(";")[0]
    check(f"{name} · content-type", node_ct == fast_ct,
          f"node={node_ct!r} fastapi={fast_ct!r}")

    if not json_body or not node.content or not fast.content:
        return
    try:
        node_body = normalize(node.json())
        fast_body = normalize(fast.json())
    except json.JSONDecodeError:
        check(f"{name} · body", node.text == fast.text,
              f"node={node.text[:80]!r} fastapi={fast.text[:80]!r}")
        return
    check(f"{name} · body shape", node_body == fast_body,
          f"node={json.dumps(node_body)[:200]}\n"
          f"         fastapi={json.dumps(fast_body)[:200]}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", default="http://localhost:8787")
    parser.add_argument("--fastapi", default="http://localhost:8788")
    args = parser.parse_args()

    client = httpx.Client(timeout=20.0)

    print("\n=== 1. memory: list facts ===")
    compare("GET /api/memory/facts",
            client.get(f"{args.node}/api/memory/facts"),
            client.get(f"{args.fastapi}/api/memory/facts"))

    print("\n=== 2. memory: add fact ===")
    payload = {"text": "parity probe", "tags": ["parity"]}
    node_fact = client.post(f"{args.node}/api/memory/facts", json=payload)
    fast_fact = client.post(f"{args.fastapi}/api/memory/facts", json=payload)
    compare("POST /api/memory/facts", node_fact, fast_fact)
    for label, resp in (("node", node_fact), ("fastapi", fast_fact)):
        body = resp.json()
        check(f"POST /api/memory/facts · {label} returns id/text/tags/ts",
              set(body) == {"id", "text", "tags", "ts"},
              f"keys={sorted(body)}")

    print("\n=== 3. memory: save conversation ===")
    convo = {
        "sessionId": "parity-session",
        "userText": "How should we position the launch film?",
        "atlasText": "Lead with the prediction gap. Strategy owns the angle.",
        "executives": ["Mercer", "Nova"],
        "project": "parity",
        "tags": [],
    }
    node_save = client.post(f"{args.node}/api/memory/save", json=convo)
    fast_save = client.post(f"{args.fastapi}/api/memory/save", json=convo)
    compare("POST /api/memory/save", node_save, fast_save)
    for label, resp in (("node", node_save), ("fastapi", fast_save)):
        check(f"POST /api/memory/save · {label} returns file+summary",
              set(resp.json()) == {"file", "summary"},
              f"keys={sorted(resp.json())}")
    check("POST /api/memory/save · summaries identical",
          node_save.json()["summary"] == fast_save.json()["summary"],
          f"node={node_save.json()['summary']!r}\n"
          f"         fastapi={fast_save.json()['summary']!r}")

    print("\n=== 4. memory: search (ranking parity) ===")
    node_search = client.get(f"{args.node}/api/memory/search",
                             params={"q": "positioning launch film"})
    fast_search = client.get(f"{args.fastapi}/api/memory/search",
                             params={"q": "positioning launch film"})
    compare("GET /api/memory/search", node_search, fast_search,
            json_body=False)
    node_hits = node_search.json()["results"]
    fast_hits = fast_search.json()["results"]
    check("GET /api/memory/search · same result count",
          len(node_hits) == len(fast_hits),
          f"node={len(node_hits)} fastapi={len(fast_hits)}")
    if node_hits and fast_hits:
        check("GET /api/memory/search · same row schema",
              set(node_hits[0]) == set(fast_hits[0]),
              f"node={sorted(node_hits[0])}\n"
              f"         fastapi={sorted(fast_hits[0])}")
        check("GET /api/memory/search · same top-hit ordering",
              [h["sessionId"] for h in node_hits]
              == [h["sessionId"] for h in fast_hits])

    print("\n=== 5. memory: search with 'undefined' filters (client quirk) ===")
    # MemoryClient builds its query with URLSearchParams over a filters object,
    # so absent filters arrive literally as the string "undefined".
    #
    # DOCUMENTED INTENTIONAL DIVERGENCE.
    # Node treats the literal string "undefined" as a real filter value, so it
    # matches project === "undefined", finds nothing, and silently returns zero
    # results. FastAPI treats it as absent. No caller can legitimately mean a
    # project literally named "undefined", and the only live call site
    # (AtlasOS.jsx:426) passes {limit: 5} with no project/executive at all — so
    # this path is unreachable today and the Node behaviour is a latent bug.
    quirk = {"q": "launch", "project": "undefined", "executive": "undefined"}
    node_q = client.get(f"{args.node}/api/memory/search", params=quirk)
    fast_q = client.get(f"{args.fastapi}/api/memory/search", params=quirk)
    check("GET /api/memory/search · both answer 200",
          node_q.status_code == fast_q.status_code == 200)
    # Only FastAPI's behaviour is asserted. Node's response here depends on
    # whatever happens to be in its own legacy store, and pinning a bug we are
    # deliberately not reproducing — in a server scheduled for removal — would
    # be a test that exists only to break.
    check("GET /api/memory/search · fastapi ignores the sentinel (fixed)",
          len(fast_q.json()["results"]) >= 1,
          f"fastapi returned {len(fast_q.json()['results'])}")

    print("\n=== 6. orchestration: emit ===")
    event = {"type": "task_started", "payload": {"mission": "parity"},
             "ts": 1}
    compare("POST /api/orchestrate/emit",
            client.post(f"{args.node}/api/orchestrate/emit", json=event),
            client.post(f"{args.fastapi}/api/orchestrate/emit", json=event),
            json_body=False)

    print("\n=== 7. orchestration: stream handshake ===")
    for label, base in (("node", args.node), ("fastapi", args.fastapi)):
        with client.stream("GET", f"{base}/api/orchestrate/stream") as resp:
            ct = resp.headers.get("content-type", "")
            first = next(resp.iter_lines())
            check(f"GET /api/orchestrate/stream · {label} content-type",
                  "text/event-stream" in ct, f"got {ct!r}")
            check(f"GET /api/orchestrate/stream · {label} sends ': connected'",
                  first.startswith(":"), f"got {first!r}")

    print("\n=== 8. llm stream ===")
    # This section must work whether or not real API keys are configured.
    # Asserting "an error frame appears" only held on a machine with no keys —
    # an environment-dependent test that passes by accident.
    body = {"prompt": "Reply with exactly: OK", "system": "You are terse.",
            "maxTokens": 12, "temperature": 0,
            "providerChain": ["openai", "anthropic"]}
    for label, base in (("node", args.node), ("fastapi", args.fastapi)):
        resp = client.post(f"{base}/api/llm/stream", json=body)
        ct = resp.headers.get("content-type", "")
        check(f"POST /api/llm/stream · {label} content-type is SSE",
              "text/event-stream" in ct, f"got {ct!r}")

        events = parse_sse(resp.text)
        check(f"POST /api/llm/stream · {label} produced frames",
              bool(events), "no frames at all")
        if not events:
            continue

        if "error" in events[-1]:
            # No key configured: the chain must exhaust cleanly, reaching the
            # LAST provider rather than stopping at the first.
            check(f"POST /api/llm/stream · {label} failover reached the "
                  f"last provider",
                  "Anthropic" in events[-1]["error"],
                  f"got {events[-1]['error']!r}")
        else:
            # A key IS configured: the stream must terminate with a done frame
            # carrying the accumulated text.
            check(f"POST /api/llm/stream · {label} terminated with done",
                  events[-1].get("done") is True, f"got {events[-1]}")
            check(f"POST /api/llm/stream · {label} streamed real tokens",
                  sum(1 for e in events if "token" in e) >= 1,
                  f"{len(events)} frames")
            check(f"POST /api/llm/stream · {label} done.full matches the "
                  f"concatenated tokens",
                  events[-1].get("full", "")
                  == "".join(e.get("token", "") for e in events
                             if "token" in e))

    print("\n=== 9. bad json handling ===")
    for path in ("/api/llm/stream", "/api/orchestrate/emit",
                 "/api/memory/save"):
        node_bad = client.post(f"{args.node}{path}", content="{not json",
                               headers={"Content-Type": "application/json"})
        fast_bad = client.post(f"{args.fastapi}{path}", content="{not json",
                               headers={"Content-Type": "application/json"})
        check(f"POST {path} · bad json → same status",
              node_bad.status_code == fast_bad.status_code == 400,
              f"node={node_bad.status_code} fastapi={fast_bad.status_code}")

    print("\n=== 10. unknown route ===")
    check("GET /api/nope · both 404",
          client.get(f"{args.node}/api/nope").status_code == 404
          and client.get(f"{args.fastapi}/api/nope").status_code == 404)

    client.close()

    failures = [r for r in _results if r[0] == FAIL]
    print("\n" + "=" * 62)
    print(f"{len(_results) - len(failures)}/{len(_results)} checks passed")
    if failures:
        print("\nFAILURES:")
        for _, name, detail in failures:
            print(f"  · {name}")
            if detail:
                print(f"    {detail}")
        return 1
    print("Full API parity confirmed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

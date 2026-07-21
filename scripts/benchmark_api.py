"""Latency comparison: FastAPI backend vs the legacy Node server.

Measures the paths that sit in front of a user waiting for Atlas to respond.
Reports median and p95 over N iterations per endpoint.

    python scripts/benchmark_api.py --node http://localhost:8787 \
                                    --fastapi http://localhost:8788
"""
from __future__ import annotations

import argparse
import statistics
import sys
import time

import httpx

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass


def timed(fn, iterations: int) -> tuple[float, float]:
    samples = []
    for _ in range(iterations):
        start = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - start) * 1000)
    samples.sort()
    p95 = samples[min(len(samples) - 1, int(len(samples) * 0.95))]
    return statistics.median(samples), p95


def sse_first_frame(client: httpx.Client, base: str) -> None:
    """Time to the first orchestration frame — the streaming-start proxy."""
    with client.stream("GET", f"{base}/api/orchestrate/stream") as response:
        next(response.iter_lines())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--node", default="http://localhost:8787")
    parser.add_argument("--fastapi", default="http://localhost:8788")
    parser.add_argument("-n", "--iterations", type=int, default=50)
    args = parser.parse_args()

    client = httpx.Client(timeout=20.0)
    n = args.iterations

    convo = {
        "sessionId": "bench", "userText": "positioning for the launch film",
        "atlasText": "Lead with the prediction gap.",
        "executives": ["Mercer"], "project": "bench", "tags": [],
    }

    cases = {
        "POST /api/orchestrate/emit":
            lambda base: client.post(f"{base}/api/orchestrate/emit",
                                     json={"type": "bench", "payload": {}}),
        "GET  /api/memory/facts":
            lambda base: client.get(f"{base}/api/memory/facts"),
        "GET  /api/memory/search":
            lambda base: client.get(f"{base}/api/memory/search",
                                    params={"q": "launch film positioning"}),
        "POST /api/memory/save":
            lambda base: client.post(f"{base}/api/memory/save", json=convo),
        "SSE  first frame":
            lambda base: sse_first_frame(client, base),
    }

    print(f"\n{n} iterations per endpoint. Times in ms.\n")
    header = f"{'endpoint':<28}{'node p50':>10}{'fast p50':>10}" \
             f"{'node p95':>10}{'fast p95':>10}{'delta p50':>12}"
    print(header)
    print("-" * len(header))

    for name, call in cases.items():
        # Warm both paths so JIT/import costs don't land in the samples.
        call(args.node)
        call(args.fastapi)
        node_p50, node_p95 = timed(lambda: call(args.node), n)
        fast_p50, fast_p95 = timed(lambda: call(args.fastapi), n)
        delta = fast_p50 - node_p50
        sign = "+" if delta >= 0 else ""
        print(f"{name:<28}{node_p50:>10.2f}{fast_p50:>10.2f}"
              f"{node_p95:>10.2f}{fast_p95:>10.2f}{sign + f'{delta:.2f}':>12}")

    client.close()
    print("\nNote: both servers are local and unloaded; these measure fixed "
          "per-request overhead, not throughput under concurrency.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

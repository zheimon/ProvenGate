"""Measure the gate under concurrent requests: throughput and event-loop stall.

One event loop, in-process ASGI client, a scripted LangGraph refund agent with
no waiting in it (so the work is all CPU). Configurations:

  no_hook   no gate
  loop      ProvenGate(executor="loop")    agentest runs on the event loop
  thread    ProvenGate(executor="thread")  agentest runs in one worker thread (default)
  process   ProvenGate(executor=ProcessPoolExecutor(2))

For each: REQUESTS requests, at most CONCURRENCY in flight, all even order
numbers so every run passes. A heartbeat coroutine sleeps 1 ms in a loop and
records how late each wake-up is: that lateness is how long the event loop was
unable to run anything else.

Run:  .venv/bin/python bench/concurrency.py [requests] [concurrency]
Writes bench/concurrency_results.json.
"""

from __future__ import annotations

import asyncio
import json
import platform
import statistics
import sys
import time
import warnings
from concurrent.futures import ProcessPoolExecutor
from importlib import metadata
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests"))

import httpx
import structlog
from agents import make_app, mixed_langgraph_adapter
from fastagentic.decorators import reset_registries
from fastagentic.hooks.base import reset_hooks

from provengate import ProvenGate

WARMUP = 30


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(pct / 100 * (len(ordered) - 1)))]


async def run_config(gate: ProvenGate | None, requests: int, concurrency: int) -> dict[str, Any]:
    reset_registries()
    reset_hooks()
    app = make_app(mixed_langgraph_adapter(0.0), *([gate] if gate else [])).fastapi
    limit = asyncio.Semaphore(concurrency)
    latencies: list[float] = []
    lags: list[float] = []

    async def one(client: httpx.AsyncClient, n: int, record: bool) -> None:
        async with limit:
            started = time.perf_counter()
            resp = await client.post("/refund", json={"message": f"Refund order {n * 2}"})
            if record:
                latencies.append((time.perf_counter() - started) * 1000)
            assert resp.status_code == 200, resp.text

    async def heartbeat() -> None:
        while True:
            started = time.perf_counter()
            await asyncio.sleep(0.001)
            lags.append((time.perf_counter() - started - 0.001) * 1000)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            await asyncio.gather(*(one(client, n, False) for n in range(WARMUP)))
            beat = asyncio.create_task(heartbeat())
            started = time.perf_counter()
            await asyncio.gather(*(one(client, n, True) for n in range(requests)))
            elapsed = time.perf_counter() - started
            beat.cancel()
    return {
        "requests_per_second": round(requests / elapsed, 1),
        "request_ms": {
            "median": round(statistics.median(latencies), 2),
            "p95": round(percentile(latencies, 95), 2),
        },
        "event_loop_lag_ms": {
            "median": round(statistics.median(lags), 3),
            "p95": round(percentile(lags, 95), 3),
            "max": round(max(lags), 3),
        },
    }


async def main() -> int:
    requests = int(sys.argv[1]) if len(sys.argv) > 1 else 400
    concurrency = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    warnings.simplefilter("ignore")
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(50))

    results: dict[str, Any] = {}
    results["no_hook"] = await run_config(None, requests, concurrency)
    results["loop"] = await run_config(ProvenGate(executor="loop"), requests, concurrency)
    results["thread"] = await run_config(ProvenGate(executor="thread"), requests, concurrency)
    with ProcessPoolExecutor(max_workers=2) as pool:
        results["process_2_workers"] = await run_config(
            ProvenGate(executor=pool), requests, concurrency
        )

    out = {
        "requests": requests,
        "concurrency": concurrency,
        "warmup_requests": WARMUP,
        "results": results,
        "environment": {
            "python": platform.python_version(),
            "machine": platform.machine(),
            "system": platform.system(),
            "agentest-ai": metadata.version("agentest-ai"),
            "langgraph": metadata.version("langgraph"),
        },
    }
    Path(__file__).with_name("concurrency_results.json").write_text(
        json.dumps(out, indent=2) + "\n"
    )
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

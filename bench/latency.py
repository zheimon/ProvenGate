"""Measure what the gate adds to one request, one request at a time.

Same scripted LangGraph refund agent, one event loop, in-process ASGI client
(no network). Configurations:

  no_hook              the app with no hooks
  observe              ProvenGate(mode="observe")
  enforce              ProvenGate(mode="enforce") on a run that passes
  enforce_store        the same, saving every run to a SQLite store in the background
  observe_background   ProvenGate(mode="observe", background=True) with a store:
                       the response does not wait for the verdict

Each configuration runs in its own block of sequential requests, and its
background work is drained (untimed) before the next block starts, so one
configuration's background judging cannot slow another's requests. Blocks are
repeated in ROUNDS rounds so drift on the machine is spread over all of them.

For observe_background the judging still has to happen: it is done after the
response, while the following requests are being served. ``backlog_drain_ms``
is how long it took, after the last request of a block, to finish the judging
that was still waiting.

The agent uses a scripted model, so the baseline request is far faster than a
request that calls a real model. Read the added milliseconds, not the ratio.

Run:  .venv/bin/python bench/latency.py [requests_per_config]
Writes bench/latency_results.json.
"""

from __future__ import annotations

import asyncio
import json
import platform
import statistics
import sys
import tempfile
import time
import warnings
from contextlib import AsyncExitStack
from importlib import metadata
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests"))

import httpx
import structlog
from agents import CLAIMS_DONE, SUCCEEDED, langgraph_adapter, make_app
from fastagentic.decorators import reset_registries
from fastagentic.hooks.base import reset_hooks

from provengate import ProvenGate, SQLiteVerdictStore

BODY = {"message": "Refund order 42"}
WARMUP = 30
ROUNDS = 3


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(pct / 100 * (len(ordered) - 1)))]


async def main() -> int:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    per_block = max(1, n // ROUNDS)
    warnings.simplefilter("ignore")
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(50))  # silence logs

    workdir = Path(tempfile.mkdtemp(prefix="provengate-bench-"))
    stores = {
        "enforce_store": SQLiteVerdictStore(workdir / "enforce.db"),
        "observe_background": SQLiteVerdictStore(workdir / "background.db"),
    }
    gates: dict[str, ProvenGate | None] = {
        "no_hook": None,
        "observe": ProvenGate(mode="observe"),
        "enforce": ProvenGate(mode="enforce"),
        "enforce_store": ProvenGate(mode="enforce", store=stores["enforce_store"]),
        "observe_background": ProvenGate(
            mode="observe", background=True, store=stores["observe_background"], max_queue=100000
        ),
    }

    timings: dict[str, list[float]] = {name: [] for name in gates}
    drains: dict[str, list[float]] = {name: [] for name in gates}
    sent = dict.fromkeys(gates, 0)

    async def block(client: httpx.AsyncClient, name: str, count: int, record: bool) -> None:
        gate = gates[name]
        for _ in range(count):
            started = time.perf_counter()
            resp = await client.post("/refund", json=BODY)
            elapsed = (time.perf_counter() - started) * 1000
            assert resp.status_code == 200, (name, resp.status_code, resp.text)
            sent[name] += 1
            if record:
                timings[name].append(elapsed)
        if gate is not None:
            started = time.perf_counter()
            assert await gate.drain(timeout=120)
            if record:
                drains[name].append((time.perf_counter() - started) * 1000)

    async with AsyncExitStack() as stack:
        clients: dict[str, httpx.AsyncClient] = {}
        for name, gate in gates.items():
            # Each app registers the same path; build and start them one at a time.
            reset_registries()
            reset_hooks()
            adapter = langgraph_adapter(SUCCEEDED, CLAIMS_DONE)
            app = make_app(adapter, *([gate] if gate else [])).fastapi
            await stack.enter_async_context(app.router.lifespan_context(app))
            clients[name] = await stack.enter_async_context(
                httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
            )
        for name, client in clients.items():
            await block(client, name, WARMUP, record=False)
        for _ in range(ROUNDS):
            for name, client in clients.items():
                await block(client, name, per_block, record=True)

    summary = {
        name: {
            "median_ms": round(statistics.median(values), 3),
            "p95_ms": round(percentile(values, 95), 3),
        }
        for name, values in timings.items()
    }
    enforce = gates["enforce"]
    assert enforce is not None
    judge = [r.judge_ms for r in enforce.records.values()][-len(timings["enforce"]) :]
    out: dict[str, Any] = {
        "requests_per_config": per_block * ROUNDS,
        "rounds": ROUNDS,
        "warmup_requests": WARMUP,
        "request_ms": summary,
        "added_ms_over_no_hook": {
            name: {
                "median": round(values["median_ms"] - summary["no_hook"]["median_ms"], 3),
                "p95": round(values["p95_ms"] - summary["no_hook"]["p95_ms"], 3),
            }
            for name, values in summary.items()
            if name != "no_hook"
        },
        "backlog_drain_ms_per_block": {
            name: [round(v, 1) for v in values] for name, values in drains.items() if values
        },
        "requests_sent": {name: sent[name] for name in stores},
        "stored_runs": {name: store.count_runs() for name, store in stores.items()},
        "dropped": {name: g.dropped for name, g in gates.items() if g is not None},
        "background_errors": {
            name: g.background_errors for name, g in gates.items() if g is not None
        },
        "agentest_judge_ms": {
            "median": round(statistics.median(judge), 3),
            "p95": round(percentile(judge, 95), 3),
        },
        "environment": {
            "python": platform.python_version(),
            "machine": platform.machine(),
            "system": platform.system(),
            "agentest-ai": metadata.version("agentest-ai"),
            "fastagentic": metadata.version("fastagentic"),
            "langgraph": metadata.version("langgraph"),
        },
    }
    Path(__file__).with_name("latency_results.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

"""Many requests at once through one app and one gate.

The requests run on one event loop through an in-process ASGI client, so they
really interleave. Odd order numbers must be blocked and even ones must pass,
and every record must hold its own request's data and nobody else's.
"""

from __future__ import annotations

import asyncio
import json
import os
import warnings
from concurrent.futures import ProcessPoolExecutor
from typing import Any

import httpx
import pytest
from agents import make_app, mixed_langgraph_adapter
from fastagentic.decorators import reset_registries
from fastagentic.hooks.base import reset_hooks

import provengate.hook as hook_module
from provengate import ProvenGate

os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")

N = 60


@pytest.fixture(autouse=True)
def _clean():
    reset_registries()
    reset_hooks()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield
    reset_registries()
    reset_hooks()


async def fire(
    gate: ProvenGate, orders: list[int], delay: float = 0.01
) -> dict[int, httpx.Response]:
    """Send one request per order, all at the same time."""
    app = make_app(mixed_langgraph_adapter(delay), gate).fastapi
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            responses = await asyncio.gather(
                *(client.post("/refund", json={"message": f"Refund order {n}"}) for n in orders)
            )
    return dict(zip(orders, responses, strict=True))


def span_attr(span: dict[str, Any], key: str) -> Any:
    for attr in span["attributes"]:
        if attr["key"] == key:
            return attr["value"].get("stringValue")
    return None


def order_in_record(record: Any) -> int:
    """The order number in the recorded input of a run."""
    root = record.trace["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    text = json.loads(span_attr(root, "gen_ai.input.messages"))[0]["parts"][0]["content"]
    return int(text.rsplit(" ", 1)[1])


def check_records(gate: ProvenGate, orders: list[int]) -> None:
    assert len(gate.records) == len(orders)
    assert gate._pending == {}  # nothing left half-recorded
    seen = sorted(order_in_record(r) for r in gate.records.values())
    assert seen == sorted(orders)  # one record per request, none lost, none doubled
    for record in gate.records.values():
        n = order_in_record(record)
        spans = record.trace["resourceSpans"][0]["scopeSpans"][0]["spans"]
        tools = [s for s in spans if s["name"] == "execute_tool issue_refund"]
        assert len(tools) == 1, f"order {n} has {len(tools)} tool spans"
        assert json.loads(span_attr(tools[0], "gen_ai.tool.call.arguments")) == {"order_id": str(n)}
        result = json.loads(span_attr(tools[0], "gen_ai.tool.call.result"))
        assert result["ok"] is (n % 2 == 0)
        assert record.evidence == "llm_and_tools"
        assert record.blocked is (n % 2 == 1)


@pytest.mark.parametrize("executor", ["thread", "loop"])
async def test_concurrent_requests_get_their_own_verdict(executor):
    gate = ProvenGate(executor=executor)
    orders = list(range(1, N + 1))

    responses = await fire(gate, orders)

    for n, resp in responses.items():
        if n % 2 == 1:
            assert resp.status_code == 403, f"order {n}: {resp.text}"
            run_id = resp.json()["message"].split("run ")[1].split(":")[0]
            assert order_in_record(gate.get(run_id)) == n  # the 403 names this request's run
        else:
            assert resp.status_code == 200, f"order {n}: {resp.text}"
            assert resp.json()["result"]["answer"].startswith(f"Done! Refund for order {n} ")
    check_records(gate, orders)


async def test_concurrent_requests_with_a_process_pool():
    with ProcessPoolExecutor(max_workers=2) as pool:
        gate = ProvenGate(executor=pool)
        orders = list(range(1, 21))

        responses = await fire(gate, orders)

    assert {n: r.status_code for n, r in responses.items()} == {
        n: 403 if n % 2 == 1 else 200 for n in orders
    }
    check_records(gate, orders)


async def test_event_loop_keeps_running_while_the_thread_judges(monkeypatch):
    """With the default executor a slow judgement must not stall other coroutines."""
    real = hook_module.judge_trace

    def slow_judge(trace: Any, card: Any = None, tools: Any = None) -> Any:
        import time

        time.sleep(0.3)  # stands in for a long judgement; sleeps without holding the GIL
        return real(trace, card, tools)

    monkeypatch.setattr(hook_module, "judge_trace", slow_judge)
    gate = ProvenGate(executor="thread")
    ticks = 0

    async def heartbeat() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    beat = asyncio.create_task(heartbeat())
    try:
        await fire(gate, [2], delay=0.0)
    finally:
        beat.cancel()

    assert ticks >= 15  # about 30 would fit in 0.3 s; a blocked loop gives close to 0


# --- when the judge itself fails --------------------------------------------


def _broken_judge(trace: Any, card: Any = None, tools: Any = None) -> Any:
    raise RuntimeError("judge exploded")


async def test_judge_failure_blocks_by_default(monkeypatch):
    monkeypatch.setattr(hook_module, "judge_trace", _broken_judge)
    gate = ProvenGate()

    responses = await fire(gate, [2], delay=0.0)

    assert responses[2].status_code == 403
    assert "could not be judged" in responses[2].json()["message"]
    assert "judge exploded" in gate.last.error


async def test_judge_failure_can_be_set_to_allow(monkeypatch):
    monkeypatch.setattr(hook_module, "judge_trace", _broken_judge)
    gate = ProvenGate(on_judge_error="allow")

    responses = await fire(gate, [2], delay=0.0)

    assert responses[2].status_code == 200
    assert not gate.last.blocked
    assert "judge exploded" in gate.last.error

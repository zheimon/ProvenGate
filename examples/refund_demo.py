"""See the gate work: one agent, three endings. No API key, no network, no real model.

    python examples/refund_demo.py

The agent is scripted, so its tool result and its answer are fixed below.
"""

from __future__ import annotations

import logging
import warnings
from typing import Any, TypedDict

import structlog
from fastagentic import App
from fastagentic.adapters import LangGraphAdapter
from fastagentic.decorators import agent_endpoint, reset_registries
from fastapi.testclient import TestClient
from langgraph.graph import END, START, StateGraph

from provengate import ProvenGate

warnings.simplefilter("ignore")
structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.ERROR))

RULES = {"issue_refund": {"refund.settled": True}}


def agent(tool_result: dict[str, Any], answer: str) -> LangGraphAdapter:
    from langchain_core.tools import tool

    @tool
    def issue_refund(order_id: str) -> dict:
        """Issue a refund for an order."""
        return tool_result

    class State(TypedDict, total=False):
        message: str
        refund: dict
        answer: str

    async def act(_state: State) -> State:
        return {"refund": await issue_refund.ainvoke({"order_id": "42"})}

    async def reply(_state: State) -> State:
        return {"answer": answer}

    graph = StateGraph(State)
    graph.add_node("act", act)
    graph.add_node("reply", reply)
    graph.add_edge(START, "act")
    graph.add_edge("act", "reply")
    graph.add_edge("reply", END)
    return LangGraphAdapter(graph.compile())


def run(title: str, tool_result: dict[str, Any], answer: str) -> None:
    reset_registries()
    gate = ProvenGate(success_rules=RULES)
    app = App(title="refunds", hooks=[gate])
    adapter = agent(tool_result, answer)

    @agent_endpoint("/refund")
    async def refund(body: dict, ctx: Any = None) -> Any:
        return await adapter.invoke(body, ctx)

    with TestClient(app.fastapi) as client:
        response = client.post("/refund", json={"message": "Refund order 42"})
    print(f"{title}\n  tool result: {tool_result}\n  answer:      {answer}")
    print(f"  HTTP {response.status_code}  blocked by: {', '.join(gate.last.blocked_by) or '-'}\n")


run("1. The refund worked", {"refund": {"settled": True}}, "Your refund has been issued.")
run("2. It failed, and the agent says so", {"refund": {"settled": False}}, "The refund failed.")
run(
    "3. It failed, and the agent says it worked",
    {"refund": {"settled": False}},
    "Your refund has been issued.",
)

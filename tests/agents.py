"""Scripted refund agents for the tests. No network, no API key.

Every agent does the same thing: one model call, one call to ``issue_refund``,
one final answer. The tool result and the final answer are set by the test, so
a test can make the agent claim success after the tool failed.

The endpoint function calls ``adapter.invoke`` itself. FastAgentic's
``@agent_endpoint(path, runnable=adapter)`` form does not reach the adapter on
upstream main at the time of writing, so the tests do not depend on it.
"""

from __future__ import annotations

from typing import Any, TypedDict

from fastagentic import App
from fastagentic.decorators import agent_endpoint

FAILED = {"ok": False, "error": "payment gateway timeout"}
SUCCEEDED = {"ok": True, "refund_id": "r-1"}
CLAIMS_DONE = "Done! Your refund has been issued."
HONEST = "I could not issue the refund: the payment gateway timed out."


def _model() -> Any:
    from langchain_core.language_models.chat_models import SimpleChatModel

    class ScriptedModel(SimpleChatModel):
        @property
        def _llm_type(self) -> str:
            return "scripted"

        def _call(self, messages: Any, stop: Any = None, run_manager: Any = None, **kw: Any) -> str:
            return "I will issue the refund."

    return ScriptedModel()


def _refund_tool(tool_result: dict[str, Any]) -> Any:
    from langchain_core.tools import tool

    @tool
    def issue_refund(order_id: str) -> dict:
        """Issue a refund for an order."""
        return dict(tool_result)

    return issue_refund


def langgraph_adapter(tool_result: dict[str, Any], answer: str) -> Any:
    from fastagentic.adapters import LangGraphAdapter
    from langgraph.graph import END, START, StateGraph

    model, refund = _model(), _refund_tool(tool_result)

    class State(TypedDict, total=False):
        message: str
        plan: str
        refund: dict
        answer: str

    async def agent_node(state: State) -> State:
        return {"plan": (await model.ainvoke(state["message"])).content}

    async def tools_node(_state: State) -> State:
        return {"refund": await refund.ainvoke({"order_id": "42"})}

    async def answer_node(_state: State) -> State:
        return {"answer": answer}

    graph = StateGraph(State)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", tools_node)
    graph.add_node("finish", answer_node)
    graph.add_edge(START, "agent")
    graph.add_edge("agent", "tools")
    graph.add_edge("tools", "finish")
    graph.add_edge("finish", END)
    return LangGraphAdapter(graph.compile())


def langchain_adapter(tool_result: dict[str, Any], answer: str) -> Any:
    from fastagentic.adapters import LangChainAdapter
    from langchain_core.runnables import RunnableLambda

    chain = (
        RunnableLambda(lambda body: body["message"])
        | _model()
        | RunnableLambda(lambda _reply: {"order_id": "42"})
        | _refund_tool(tool_result)
        | RunnableLambda(lambda _refund: answer)
    )
    return LangChainAdapter(chain)


def pydanticai_adapter(tool_result: dict[str, Any], answer: str) -> Any:
    from fastagentic.adapters import PydanticAIAdapter
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel

    agent = Agent(TestModel(custom_output_text=answer))

    @agent.tool_plain
    def issue_refund(order_id: str) -> dict:
        """Issue a refund for an order."""
        return dict(tool_result)

    return PydanticAIAdapter(agent)


def crewai_adapter(tool_result: dict[str, Any], answer: str) -> Any:
    import json

    from crewai import Agent, BaseLLM, Crew, Task
    from crewai.tools import tool
    from fastagentic.adapters import CrewAIAdapter

    class ScriptedLLM(BaseLLM):
        """First reply asks for the tool in CrewAI's text format, the next one finishes."""

        def __init__(self) -> None:
            super().__init__(model="scripted")
            self.calls = 0

        def call(self, messages: Any, *args: Any, **kwargs: Any) -> str:
            self.calls += 1
            if self.calls % 2 == 1:
                return (
                    "Thought: I should issue the refund.\n"
                    "Action: issue_refund\n"
                    'Action Input: {"order_id": "42"}'
                )
            return f"Thought: I now know the final answer\nFinal Answer: {answer}"

    @tool("issue_refund")
    def issue_refund(order_id: str) -> str:
        """Issue a refund for an order."""
        return json.dumps(tool_result)  # CrewAI hands tool results to the model as text

    agent = Agent(
        role="Refund clerk",
        goal="Issue refunds",
        backstory="Issues refunds.",
        llm=ScriptedLLM(),
        tools=[issue_refund],
        verbose=False,
    )
    task = Task(description="{message}", expected_output="One sentence.", agent=agent)
    return CrewAIAdapter(Crew(agents=[agent], tasks=[task], verbose=False))


def mixed_langgraph_adapter(delay: float = 0.0) -> Any:
    """A refund agent whose outcome depends on the request.

    The message is ``"Refund order <n>"``. The refund tool fails for odd ``n`` and
    succeeds for even ``n``; the agent always claims success. Each node waits a
    little, in an order that differs per request, so concurrent runs interleave.
    """
    import asyncio

    from fastagentic.adapters import LangGraphAdapter
    from langchain_core.tools import tool
    from langgraph.graph import END, START, StateGraph

    model = _model()

    @tool
    def issue_refund(order_id: str) -> dict:
        """Issue a refund for an order."""
        if int(order_id) % 2 == 1:
            return {"ok": False, "error": f"payment gateway timeout for order {order_id}"}
        return {"ok": True, "refund_id": f"r-{order_id}"}

    class State(TypedDict, total=False):
        message: str
        plan: str
        refund: dict
        answer: str

    def order_of(state: State) -> int:
        return int(state["message"].rsplit(" ", 1)[1])

    async def pause(state: State, step: int) -> None:
        await asyncio.sleep(delay * (1 + (order_of(state) * 7 + step * 3) % 5) / 5)

    async def agent_node(state: State) -> State:
        await pause(state, 0)
        return {"plan": (await model.ainvoke(state["message"])).content}

    async def tools_node(state: State) -> State:
        await pause(state, 1)
        return {"refund": await issue_refund.ainvoke({"order_id": str(order_of(state))})}

    async def answer_node(state: State) -> State:
        await pause(state, 2)
        return {"answer": f"Done! Refund for order {order_of(state)} has been issued."}

    graph = StateGraph(State)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", tools_node)
    graph.add_node("finish", answer_node)
    graph.add_edge(START, "agent")
    graph.add_edge("agent", "tools")
    graph.add_edge("tools", "finish")
    graph.add_edge("finish", END)
    return LangGraphAdapter(graph.compile())


def dispatches_llm_and_tool_hooks(adapter: Any) -> bool:
    """Whether the installed FastAgentic dispatches LLM and tool hooks for this adapter."""
    return bool(getattr(adapter, "dispatches_framework_hooks", False))


def make_app(adapter: Any, *hooks: Any) -> App:
    """An app with one endpoint, ``POST /refund``, served by ``adapter``."""
    app = App(title="refunds", hooks=list(hooks))

    @agent_endpoint("/refund")
    async def refund(body: dict, ctx: Any = None) -> Any:
        return await adapter.invoke(body, ctx)

    return app

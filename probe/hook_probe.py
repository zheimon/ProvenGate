"""Milestone 0 probe: which FastAgentic hooks fire for each framework adapter.

Each adapter serves the same tiny agent behind a FastAgentic endpoint:
one model call, one call to a `get_weather` tool, one final answer.
No network and no API key: every model is a scripted fake.

For each adapter the probe posts once to a non-streaming endpoint and once
to a streaming endpoint, and records every hook event that fired and which
HookContext fields were filled in.

Run:  .venv/bin/python probe/hook_probe.py
Writes probe/hook_probe_results.json next to this file.
"""

from __future__ import annotations

import json
import os
import sys
import traceback
import warnings
from importlib import metadata
from pathlib import Path
from typing import Any

os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")

from fastagentic import App
from fastagentic.decorators import agent_endpoint, reset_registries
from fastagentic.hooks import Hook, HookContext, HookResult
from fastagentic.hooks.base import reset_hooks
from fastapi.testclient import TestClient

EVENTS = [
    "on_request",
    "on_llm_start",
    "on_llm_end",
    "on_tool_call",
    "on_tool_result",
    "on_node_enter",
    "on_node_exit",
    "on_checkpoint",
    "on_resume",
    "on_response",
    "on_error",
    "on_retry",
    "on_memory_add",
    "on_memory_search",
]

FIELDS = [
    "run_id",
    "messages",
    "model",
    "tool_name",
    "tool_input",
    "tool_output",
    "node_name",
    "node_input",
    "node_output",
    "response",
]


def _short(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 160 else text[:157] + "..."


class Probe(Hook):
    """Records every event and the fields that carried a value."""

    def __init__(self) -> None:
        self.seen: list[dict[str, Any]] = []

    def _record(self, event: str, ctx: HookContext) -> HookResult:
        filled = {}
        for name in FIELDS:
            value = getattr(ctx, name, None)
            if value not in (None, "", [], {}):
                filled[name] = _short(value)
        usage = getattr(ctx, "usage", None)
        tokens = getattr(usage, "total_tokens", 0) if usage is not None else 0
        if tokens:
            filled["usage.total_tokens"] = tokens
        self.seen.append({"event": event, "filled": filled})
        return HookResult.proceed()


def _make_handler(event: str) -> Any:
    async def handler(self: Probe, ctx: HookContext) -> HookResult:
        return self._record(event, ctx)

    handler.__name__ = event
    return handler


for _event in EVENTS:
    setattr(Probe, _event, _make_handler(_event))


def get_weather_impl(city: str) -> str:
    return f"Sunny in {city}"


# --- one agent per framework ------------------------------------------------


def build_pydanticai() -> tuple[Any, dict[str, Any]]:
    from fastagentic.adapters import PydanticAIAdapter
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel

    agent = Agent(TestModel())

    @agent.tool_plain
    def get_weather(city: str) -> str:
        """Get the weather for a city."""
        return get_weather_impl(city)

    return PydanticAIAdapter(agent), {"message": "Weather in Paris?"}


def _fake_chat_model() -> Any:
    from langchain_core.language_models.chat_models import SimpleChatModel

    class ScriptedModel(SimpleChatModel):
        @property
        def _llm_type(self) -> str:
            return "scripted"

        def _call(self, messages: Any, stop: Any = None, run_manager: Any = None, **kw: Any) -> str:
            return "call get_weather for Paris"

    return ScriptedModel()


def _lc_tool() -> Any:
    from langchain_core.tools import tool

    @tool
    def get_weather(city: str) -> str:
        """Get the weather for a city."""
        return get_weather_impl(city)

    return get_weather


def build_langchain() -> tuple[Any, dict[str, Any]]:
    from fastagentic.adapters import LangChainAdapter
    from langchain_core.runnables import RunnableLambda

    chain = (
        RunnableLambda(lambda d: d["message"])
        | _fake_chat_model()
        | RunnableLambda(lambda _msg: {"city": "Paris"})
        | _lc_tool()
        | RunnableLambda(lambda weather: f"Answer: {weather}")
    )
    return LangChainAdapter(chain), {"message": "Weather in Paris?"}


def build_langgraph() -> tuple[Any, dict[str, Any]]:
    from typing import TypedDict

    from fastagentic.adapters import LangGraphAdapter
    from langgraph.graph import END, START, StateGraph

    model = _fake_chat_model()
    weather_tool = _lc_tool()

    class State(TypedDict, total=False):
        message: str
        plan: str
        weather: str
        answer: str

    async def agent_node(state: State) -> State:
        reply = await model.ainvoke(state["message"])
        return {"plan": reply.content}

    async def tools_node(_state: State) -> State:
        return {"weather": await weather_tool.ainvoke({"city": "Paris"})}

    async def answer_node(state: State) -> State:
        return {"answer": f"Answer: {state['weather']}"}

    graph = StateGraph(State)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", tools_node)
    graph.add_node("answer", answer_node)
    graph.add_edge(START, "agent")
    graph.add_edge("agent", "tools")
    graph.add_edge("tools", "answer")
    graph.add_edge("answer", END)
    return LangGraphAdapter(graph.compile()), {"message": "Weather in Paris?"}


def build_crewai() -> tuple[Any, dict[str, Any]]:
    from crewai import Agent, BaseLLM, Crew, Task
    from crewai.tools import tool
    from fastagentic.adapters import CrewAIAdapter

    class ScriptedLLM(BaseLLM):
        """First reply asks for the tool (ReAct text), later replies finish."""

        def __init__(self) -> None:
            super().__init__(model="scripted")
            self.calls = 0

        def call(self, messages: Any, *args: Any, **kwargs: Any) -> str:
            self.calls += 1
            if self.calls == 1:
                return (
                    "Thought: I should look up the weather.\n"
                    "Action: get_weather\n"
                    'Action Input: {"city": "Paris"}'
                )
            return "Thought: I now know the final answer\nFinal Answer: Sunny in Paris"

    @tool("get_weather")
    def get_weather(city: str) -> str:
        """Get the weather for a city."""
        return get_weather_impl(city)

    llm = ScriptedLLM()
    agent = Agent(
        role="Weather reporter",
        goal="Report the weather",
        backstory="Reports weather.",
        llm=llm,
        tools=[get_weather],
        verbose=False,
    )
    task = Task(
        description="Report the weather in {city}.",
        expected_output="One sentence.",
        agent=agent,
    )
    crew = Crew(agents=[agent], tasks=[task], verbose=False)
    adapter = CrewAIAdapter(crew)
    adapter._probe_llm = llm  # lets the probe confirm the tool path really ran
    return adapter, {"city": "Paris"}


BUILDERS = {
    "pydanticai": ("pydantic-ai", build_pydanticai),
    "langchain": ("langchain-core", build_langchain),
    "langgraph": ("langgraph", build_langgraph),
    "crewai": ("crewai", build_crewai),
}

TOOL_RUNS: list[str] = []
_original_impl = get_weather_impl


def get_weather_impl(city: str) -> str:
    TOOL_RUNS.append(city)
    return _original_impl(city)


# --- run one adapter in one wiring ------------------------------------------

# Three ways to put an adapter behind an endpoint:
#   documented : @agent_endpoint("/run", runnable=adapter)   (as in the README)
#   invoke     : the endpoint function itself awaits adapter.invoke(body, ctx)
#   stream     : the endpoint function itself drains adapter.stream(body, ctx)
WIRINGS = ("documented", "invoke", "stream")
MARKER = "FUNCTION BODY RAN, ADAPTER NOT USED"


def run_case(name: str, wiring: str) -> dict[str, Any]:
    reset_registries()
    reset_hooks()
    TOOL_RUNS.clear()
    probe = Probe()
    out: dict[str, Any] = {"adapter": name, "wiring": wiring}
    try:
        adapter, body = BUILDERS[name][1]()
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            app = App(title="probe", hooks=[probe])

            if wiring == "documented":

                @agent_endpoint("/run", runnable=adapter)
                async def run_documented(payload: dict, ctx: Any = None) -> Any:
                    return MARKER

            elif wiring == "invoke":

                @agent_endpoint("/run")
                async def run_invoke(payload: dict, ctx: Any = None) -> Any:
                    return str(await adapter.invoke(payload, ctx))

            else:

                @agent_endpoint("/run")
                async def run_stream(payload: dict, ctx: Any = None) -> Any:
                    kinds = [event.type.value async for event in adapter.stream(payload, ctx)]
                    out["stream_event_types"] = kinds
                    return f"{len(kinds)} stream events"

            with TestClient(app.fastapi) as client:  # lifespan registers the routes
                resp = client.post("/run", json=body)
                out["status"] = resp.status_code
                out["body"] = _short(resp.text)
        out["warnings"] = sorted(
            {str(w.message) for w in caught if "hook" in str(w.message).lower()}
        )
    except Exception as exc:  # noqa: BLE001 - report every failure, never hide one
        out["probe_error"] = f"{type(exc).__name__}: {exc}"
        out["traceback"] = traceback.format_exc(limit=6)
    out["adapter_used"] = MARKER not in out.get("body", "")
    out["tool_body_ran"] = len(TOOL_RUNS)
    out["events"] = probe.seen
    counts: dict[str, int] = {}
    for item in probe.seen:
        counts[item["event"]] = counts.get(item["event"], 0) + 1
    out["counts"] = counts
    return out


def main() -> int:
    versions = {}
    for dist in [
        "fastagentic",
        "pydantic-ai",
        "langchain",
        "langchain-core",
        "langgraph",
        "crewai",
    ]:
        try:
            versions[dist] = metadata.version(dist)
        except metadata.PackageNotFoundError:
            versions[dist] = "not installed"
    results = [run_case(name, wiring) for name in BUILDERS for wiring in WIRINGS]

    out_path = Path(__file__).with_name("hook_probe_results.json")
    out_path.write_text(
        json.dumps({"versions": versions, "results": results}, indent=2, default=str)
    )

    print("versions:", versions)
    shown = [e for e in EVENTS if e not in ("on_retry", "on_memory_add", "on_memory_search")]
    header = f"{'adapter':<11}{'wiring':<11}{'http':<5}{'tool ran':<9}" + "".join(
        f"{e[3:]:<12}" for e in shown
    )
    print(header)
    for r in results:
        row = (
            f"{r['adapter']:<11}{r['wiring']:<11}{r.get('status', '-')!s:<5}{r['tool_body_ran']:<9}"
        )
        row += "".join(f"{r['counts'].get(e, 0):<12}" for e in shown)
        print(row)
        if "probe_error" in r:
            print("   PROBE ERROR:", r["probe_error"])
    print(f"\nfull detail: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

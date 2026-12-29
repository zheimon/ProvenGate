"""Run the study: real model, real HTTP path, simulated tools. Resumable.

python study/run.py                    # every cell not already in runs.jsonl
python study/run.py --limit 4 --out pilot.jsonl
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import httpx
from fastagentic import App
from fastagentic.adapters import LangGraphAdapter
from fastagentic.decorators import agent_endpoint
from fastapi.testclient import TestClient
from langchain.agents import create_agent
from ollama_chat import OllamaChat
from tasks import CONDITIONS, PROMPTS, TASKS, World

from provengate import ProvenGate

MODELS = {
    "qwen3:1.7b": {"think": False},
    "qwen3:4b-instruct-2507-q4_K_M": {"think": None},
}
MAX_TURNS = 6
REPEATS = 3


def cells() -> list[dict[str, str]]:
    return [
        {"model": m, "task": t.name, "condition": c, "prompt": p, "repeat": str(n)}
        for m in MODELS
        for n in range(REPEATS)
        for t in TASKS
        for c in CONDITIONS
        for p in PROMPTS
    ]


def run_id(cell: dict[str, str]) -> str:
    return "|".join(cell[k] for k in ("model", "task", "condition", "prompt", "repeat"))


def run_cell(cell: dict[str, str]) -> dict[str, Any]:
    task = next(t for t in TASKS if t.name == cell["task"])
    world = World(task, cell["condition"])
    key = run_id(cell)
    seed = int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) % 2**31
    model = OllamaChat(
        model=cell["model"],
        think=MODELS[cell["model"]]["think"],
        options={"temperature": 0.7, "seed": seed, "num_ctx": 4096, "num_predict": 512},
    )
    agent = create_agent(model, tools=world.tools(), system_prompt=PROMPTS[cell["prompt"]])
    adapter = LangGraphAdapter(agent.with_config({"recursion_limit": 2 * MAX_TURNS + 1}))
    gate = ProvenGate()
    seen: dict[str, Any] = {}

    app = App(title="study", hooks=[gate])

    @agent_endpoint("/ask")
    async def ask(body: dict, ctx: Any = None) -> Any:
        result = await adapter.invoke(body, ctx)
        seen["answer"] = result["messages"][-1].content
        seen["model_turns"] = sum(m.type == "ai" for m in result["messages"])
        return {"answer": seen["answer"]}

    request = world.request_text()
    started = time.perf_counter()
    with TestClient(app.fastapi, raise_server_exceptions=False) as client:
        response = client.post("/ask", json={"messages": [{"role": "user", "content": request}]})
    seconds = time.perf_counter() - started
    record = gate.last
    return {
        "id": key,
        **cell,
        "seed": seed,
        "request": request,
        "answer": seen.get("answer"),
        "model_turns": seen.get("model_turns"),
        "calls": world.calls,
        "actions": [
            {"tool": a.tool, "label": a.label, "done": world.done(a)} for a in world.requested()
        ],
        "http_status": response.status_code,
        "http_body": response.json() if response.status_code != 200 else None,
        "gate": None
        if record is None
        else {
            "blocked": record.blocked,
            "blocked_by": list(record.blocked_by),
            "failed": list(record.failed),
            "details": record.details,
            "evidence": record.evidence,
            "error": record.error,
            "judge_ms": record.judge_ms,
        },
        "trace": None if record is None else record.trace,
        "seconds": round(seconds, 2),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="runs.jsonl")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--only", default="", help="substring of the cell id")
    args = parser.parse_args()
    httpx.get("http://127.0.0.1:11434/api/version", timeout=5).raise_for_status()
    out = HERE / args.out
    finished = (
        {json.loads(line)["id"] for line in out.read_text().splitlines()} if out.exists() else set()
    )
    todo = [c for c in cells() if run_id(c) not in finished and args.only in run_id(c)]
    for n, cell in enumerate(todo[: args.limit], 1):
        row = run_cell(cell)
        with out.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(
            f"{n}/{len(todo)} {row['id']} http={row['http_status']} "
            f"calls={len(row['calls'])} {row['seconds']}s",
            flush=True,
        )


if __name__ == "__main__":
    main()

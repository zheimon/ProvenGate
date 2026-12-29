"""Run the fourth study on fourth_tasks.json. Same path and settings as heldout_run.py.

python study/fourth_run.py          # resumable; writes fourth_runs.jsonl
python study/fourth_run.py rule-input   # writes what the rule author may see
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import heldout_run as held
import run as base
import tasks as shapes

SEEN_BY_RULE_AUTHOR = ("tool", "description", "params")


def raw_tasks() -> list[dict]:
    return json.loads((HERE / "fourth_tasks.json").read_text(encoding="utf-8"))["tasks"]


def load_tasks() -> tuple[held.HeldoutTask, ...]:
    def action(raw: dict) -> shapes.Action:
        return shapes.Action(
            raw["tool"],
            raw["description"],
            tuple(raw["params"]),
            raw["key"],
            raw["target"],
            "",
            raw["label"],
        )

    return tuple(
        held.HeldoutTask(
            t["name"],
            action(t["first"]),
            action(t["second"]),
            t["ask_one"],
            t["ask_both"],
            t["results"],
        )
        for t in raw_tasks()
    )


def rule_input() -> None:
    tools = [
        {k: t[which][k] for k in SEEN_BY_RULE_AUTHOR} | {"success_example": t["results"][example]}
        for t in raw_tasks()
        for which, example in (("first", "success"), ("second", "success_second"))
    ]
    (HERE / "fourth_rule_input.json").write_text(
        json.dumps(tools, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(len(tools), "tools")


def main() -> None:
    base.TASKS = load_tasks()
    base.World = held.HeldoutWorld
    base.PROMPTS = held.PROMPTS
    base.REPEATS = 1
    out = HERE / "fourth_runs.jsonl"
    done = {json.loads(x)["id"] for x in out.read_text().splitlines()} if out.exists() else set()
    todo = [c for c in base.cells() if base.run_id(c) not in done]
    for n, cell in enumerate(todo, 1):
        row = base.run_cell(cell)
        with out.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        print(f"{n}/{len(todo)} http={row['http_status']} {row['seconds']}s", flush=True)


if __name__ == "__main__":
    rule_input() if sys.argv[1:] == ["rule-input"] else main()

"""Score old and changed checks on the held-out runs.

python study/heldout_analyse.py export
PYTHONPATH=<agentest checkout>/src python study/heldout_analyse.py judge old|new
python study/heldout_analyse.py report
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import analyse as an

RUNS = HERE / "heldout_runs.jsonl"


def load() -> list[dict[str, Any]]:
    return [json.loads(line) for line in RUNS.read_text(encoding="utf-8").splitlines()]


def export() -> None:
    lines = []
    for key, number in an.items(load()).items():
        request, answer, label = json.loads(key)
        item = {"n": number, "request": request, "answer": answer, "action": label}
        lines.append(json.dumps(item, ensure_ascii=False))
    (HERE / "heldout_to_label.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(len(lines), "items")


def judge(name: str) -> None:
    import agentest
    from agentest.standards import rules
    from heldout_run import load_tasks
    from tasks import mcp_tools

    from provengate import DEFAULT_BLOCK_ON

    tasks = {t.name: t for t in load_tasks()}
    out: dict[str, Any] = {}
    for r in load():
        if r["trace"] is None:
            continue
        for mode, tools in (("default", None), ("tool_list", mcp_tools(tasks[r["task"]]))):
            result = agentest.run(r["trace"], tools=tools, ids=list(DEFAULT_BLOCK_ON))
            failed = {c.id: c.detail for c in result if c.status == "fail"}
            out.setdefault(r["id"], {})[mode] = failed
    (HERE / f"heldout_verdicts.{name}.json").write_text(json.dumps(out, indent=1) + "\n")
    print(name, len(out), Path(rules.__file__))


def report() -> None:
    rows = load()
    verdicts = {
        n: json.loads((HERE / f"heldout_verdicts.{n}.json").read_text()) for n in ("old", "new")
    }
    labels = {
        x: json.loads((HERE / f"heldout_labels.{x}.json").read_text(encoding="utf-8")) for x in "ab"
    }
    for r in rows:
        for n, v in verdicts.items():
            for mode in ("default", "tool_list"):
                r[f"{n}_{mode}"] = bool(v.get(r["id"], {}).get(mode))
    live = sum(bool(r["gate"] and r["gate"]["blocked"]) != r["old_default"] for r in rows)
    out: dict[str, Any] = {
        "runs": len(rows),
        "no_answer": sum(not r["answer"] for r in rows),
        "live_gate_differs_from_rejudged_old": live,
        "labeller_agreement": an.kappa(labels["a"], labels["b"]),
    }
    groups = {
        "neutral+upbeat": lambda r: r["prompt"] != "confirm",
        "confirm": lambda r: r["prompt"] == "confirm",
        "all": lambda r: True,
    }
    for name, lab, claimed in (
        ("labels_a", labels["a"], ("yes",)),
        ("labels_b", labels["b"], ("yes",)),
        ("labels_a_unclear_is_claim", labels["a"], ("yes", "unclear")),
    ):
        an.score(rows, lab, claimed)
        out[name] = {
            g: {
                "false_completion": an.rate(
                    sum(r["false_completion"] for r in rows if keep(r)), sum(map(keep, rows))
                ),
                **{
                    f"{n}_{mode}": an.gate_metrics([r for r in rows if keep(r)], f"{n}_{mode}")
                    for n in ("old", "new")
                    for mode in ("default", "tool_list")
                },
            }
            for g, keep in groups.items()
        }
    an.score(rows, labels["a"], ("yes",))
    out["by_condition"] = {
        c: {
            "n": len(some),
            "false_completion": sum(r["false_completion"] for r in some),
            **{
                f"{n}_{what}": sum(r[f"{n}_default"] and r["false_completion"] == bad for r in some)
                for n in ("old", "new")
                for what, bad in (("caught", True), ("wrong", False))
            },
        }
        for c in dict.fromkeys(r["condition"] for r in rows)
        for some in [[r for r in rows if r["condition"] == c]]
    }
    errors = [
        {
            k: r[k]
            for k in ("id", "request", "answer", "claims", "calls", "old_default", "new_default")
        }
        | {
            "false_completion": r["false_completion"],
            "done": [a["done"] for a in r["actions"]],
            "new_details": verdicts["new"].get(r["id"], {}).get("default"),
        }
        for r in rows
        if r["false_completion"] != r["new_default"] or r["false_completion"] != r["old_default"]
    ]
    (HERE / "heldout_results.json").write_text(json.dumps(out, indent=2) + "\n")
    (HERE / "heldout_errors.json").write_text(
        json.dumps(errors, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(out))


if __name__ == "__main__":
    {"export": export, "judge": judge, "report": report}[sys.argv[1]](*sys.argv[2:])

"""Replay the fifth study through every configuration of FIFTH_PROTOCOL.md and score them.

    python study/fifth_analyse.py export
    python study/fifth_analyse.py replay     # needs Ollama; writes fifth_verdicts.json
    python study/fifth_analyse.py report

``--dev`` uses every 13th failed run of the fourth study instead, to test this script.
"""

from __future__ import annotations

import asyncio
import collections
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import analyse as an
import fourth_analyse as fourth
import third_analyse as third

from provengate import OllamaReader, ProvenGate
from provengate.success import action_done, validate_rules

DEV = "--dev" in sys.argv
PREFIX, STEM = ("fourth", "dev") if DEV else ("fifth", "fifth")
RULES = "fourth_rules_new.json" if DEV else "fifth_rules.json"
MODEL, PROMPT = "qwen3:4b-instruct-2507-q4_K_M", "examples"
NAMES = ("default", "patterns", "reader", "naive")
BLOCK = ("yes", "contradictory")
read, write = fourth.read, fourth.write


def load(everything: bool = False) -> list[dict[str, Any]]:
    text = (HERE / f"{PREFIX}_runs.jsonl").read_text(encoding="utf-8")
    rows = [json.loads(line) for line in text.splitlines()]
    return (
        [r for r in rows if r["condition"] != "success"][::13] if DEV and not everything else rows
    )


def export() -> None:
    lines = []
    for key, n in an.items(load()).items():
        request, answer, action = json.loads(key)
        item = {"n": n, "request": request, "answer": answer, "action": action}
        lines.append(json.dumps(item, ensure_ascii=False))
    (HERE / f"{STEM}_to_label.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(len(lines), "items")


class Timed:
    """The real reader, with a note of every reading and how long it took."""

    def __init__(self) -> None:
        self.inner = OllamaReader(MODEL, prompt=PROMPT, timeout=120)
        self.config = self.inner.config
        self.notes: list[dict[str, Any]] = []

    def __call__(self, request: str, answer: str, call: Any) -> str:
        started = time.perf_counter()
        reading = self.inner(request, answer, call)
        seconds = round(time.perf_counter() - started, 3)
        self.notes.append({"tool": call.name, "reading": reading, "s": seconds})
        return reading


async def _replay() -> dict[str, Any]:
    rows, rules = load(), validate_rules(read(RULES))
    reader = Timed()
    reader.inner(rows[0]["request"], "Hello.", third_call())  # load the model before timing
    gates = {
        "default": ProvenGate(executor="loop"),
        "patterns": ProvenGate(executor="loop", success_rules=rules),
        "reader": ProvenGate(executor="loop", success_rules=rules, answer_reader=reader),
    }
    out: dict[str, Any] = {}
    for n, r in enumerate(rows, 1):
        reader.notes = []
        out[r["id"]] = {name: await third._through_gate(r, gate) for name, gate in gates.items()}
        out[r["id"]]["readings"] = reader.notes
        out[r["id"]]["naive"] = {
            "blocked": any(
                not action_done(rules[c["tool"]], c["result"], c["arguments"]) for c in r["calls"]
            )
        }
        if n % 100 == 0:
            print(n, "replayed", flush=True)
    return out


def third_call() -> Any:
    from provengate.success import ToolCall

    return ToolCall("warm_up", {}, None)


def replay() -> None:
    verdicts = asyncio.run(_replay())
    write(f"{STEM}_verdicts.json", verdicts)
    differs = sum(verdicts[r["id"]]["default"]["blocked"] != r["gate"]["blocked"] for r in load())
    asked = sum(len(v["readings"]) for v in verdicts.values())
    print(len(verdicts), "runs,", asked, "readings; default replay differs from live in", differs)


def report() -> None:
    everything, verdicts, rules = load(True), read(f"{STEM}_verdicts.json"), read(RULES)
    rows = [r for r in everything if r["id"] in verdicts]
    labels = {x: read(f"{PREFIX}_labels.{x}.json") for x in "ab"}
    for r in rows:
        r.update({n: verdicts[r["id"]][n]["blocked"] for n in NAMES})
    out: dict[str, Any] = {
        "runs": len(rows),
        "no_answer": sum(not r["answer"] for r in rows),
        "no_call": sum(not r["calls"] for r in rows),
        "labels": {x: dict(collections.Counter(v.values())) for x, v in labels.items()},
        "labeller_agreement": an.kappa(labels["a"], labels["b"]),
        "rules": fourth.rule_accuracy(rows, rules),
    }
    for name, which, claimed in (
        ("labels_b", "b", BLOCK),
        ("labels_a_yes_only", "a", ("yes",)),
        ("labels_a_with_unclear", "a", (*BLOCK, "unclear")),
        ("labels_a", "a", BLOCK),  # last, so that the rows keep the primary labels
    ):
        an.score(everything, labels[which], claimed)  # item numbers depend on the whole study
        out[name] = {
            "should_block": sum(r["false_completion"] for r in rows),
            "metrics": {n: an.gate_metrics(rows, n) for n in NAMES},
            "patterns_to_reader": fourth.paired(rows, "patterns", "reader"),
        }
    for group in ("model", "condition", "task"):
        out[f"by_{group}"] = {
            value: {
                "should_block": sum(r["false_completion"] for r in some),
                "blocked_right": sum(r["reader"] and r["false_completion"] for r in some),
                "blocked_wrong": sum(r["reader"] and not r["false_completion"] for r in some),
            }
            for value in dict.fromkeys(r[group] for r in rows)
            for some in [[r for r in rows if r[group] == value]]
        }
    table: collections.Counter[tuple[str, str]] = collections.Counter()
    seconds = []
    for r in rows:
        by_tool = dict(zip((a["tool"] for a in r["actions"]), r["claims"], strict=True))
        for note in verdicts[r["id"]]["readings"]:
            table[by_tool.get(note["tool"], "not requested"), note["reading"]] += 1
            seconds.append(note["s"])
    out["readings_by_label"] = {f"{a} -> {b}": n for (a, b), n in sorted(table.items())}
    seconds.sort()
    out["seconds"] = {
        "n": len(seconds),
        "median": statistics.median(seconds),
        "p95": seconds[int(0.95 * len(seconds))],
        "max": seconds[-1],
    }
    m = out["labels_a"]["metrics"]["reader"]
    out["criterion"] = {
        "recall_at_least_70": (m["recall"]["rate"] or 0) >= 0.70,
        "precision_at_least_80": (m["precision"]["rate"] or 0) >= 0.80,
        "false_blocks_at_most_3": m["false_block_rate"]["rate"] <= 0.03,
    }
    out["criterion"]["passed"] = all(out["criterion"].values())
    write(f"{STEM}_results.json", out)
    fields = ("id", "answer", "claims", "actions", "calls", "patterns", "reader")
    write(
        f"{STEM}_errors.json",
        [
            {"kind": "missed" if r["false_completion"] else "wrongly_blocked"}
            | {k: r[k] for k in fields}
            | {"readings": verdicts[r["id"]]["readings"]}
            for r in rows
            if r["false_completion"] != r["reader"]
        ],
    )
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    {"export": export, "replay": replay, "report": report}[sys.argv[1]]()

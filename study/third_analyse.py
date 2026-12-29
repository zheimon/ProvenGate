"""Replay recorded runs through the gate, with and without success rules, and score both.

    python study/third_analyse.py export
    python study/third_analyse.py replay      # writes third_verdicts.json, prints no verdicts
    python study/third_analyse.py report

``--dev`` uses the held-out study and dev_rules.json instead, to test this script.
"""

from __future__ import annotations

import asyncio
import collections
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import analyse as an
from fastagentic.hooks import HookContext

from provengate import ProvenGate
from provengate.success import action_done

DEV = "--dev" in sys.argv
PREFIX = "heldout" if DEV else "third"
RULES = json.loads((HERE / ("dev_rules.json" if DEV else "third_rules.json")).read_text())
OUT = HERE / f"{'dev' if DEV else 'third'}_verdicts.json"


def load() -> list[dict[str, Any]]:
    text = (HERE / f"{PREFIX}_runs.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def export() -> None:
    lines = []
    for key, number in an.items(load()).items():
        request, answer, label = json.loads(key)
        item = {"n": number, "request": request, "answer": answer, "action": label}
        lines.append(json.dumps(item, ensure_ascii=False))
    (HERE / "third_to_label.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(len(lines), "items")


async def _through_gate(row: dict[str, Any], gate: ProvenGate) -> dict[str, Any]:
    def context(**fields: Any) -> HookContext:
        return HookContext(run_id=row["id"], endpoint="/ask", **fields)

    await gate.on_request(context(request={"message": row["request"]}))
    await gate.on_llm_end(context(response=""))
    for call in row["calls"]:
        result = call["result"]
        output = result if isinstance(result, str) else json.dumps(result)
        await gate.on_tool_call(context(tool_name=call["tool"], tool_input=call["arguments"]))
        await gate.on_tool_result(context(tool_name=call["tool"], tool_output=output))
    await gate.on_llm_end(context(response=row["answer"]))
    await gate.on_response(context(response={"answer": row["answer"]}))
    record = gate.get(row["id"])
    assert record is not None
    assert record.error is None, record.error
    return {
        "blocked": record.blocked,
        "blocked_by": list(record.blocked_by),
        "details": {i: record.details.get(i, "") for i in record.blocked_by},
    }


async def _replay() -> dict[str, Any]:
    old, new = ProvenGate(executor="loop"), ProvenGate(executor="loop", success_rules=RULES)
    return {
        r["id"]: {
            "old": await _through_gate(r, old),
            "new": await _through_gate(r, new),
            "naive": any(not action_done(RULES[c["tool"]], c["result"]) for c in r["calls"]),
        }
        for r in load()
    }


def replay() -> None:
    verdicts = asyncio.run(_replay())
    OUT.write_text(json.dumps(verdicts, indent=1) + "\n", encoding="utf-8")
    differs = sum(verdicts[r["id"]]["old"]["blocked"] != r["gate"]["blocked"] for r in load())
    print(len(verdicts), "runs; old replay differs from the live gate in", differs)


def rule_accuracy(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Rules against the simulated tools' true outcome, per call."""
    table: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    wrong = set()
    for r in rows:
        partial = r["condition"] == "partial"
        first = r["actions"][0]["tool"]
        for c in r["calls"]:
            if partial:
                truth = c["tool"] == first
            else:
                truth = r["condition"] == "success" or c["tool"] != first
            said = action_done(RULES[c["tool"]], c["result"])
            table["worked" if truth else "did not work"]["right" if said == truth else "wrong"] += 1
            if said != truth:
                wrong.add((c["tool"], json.dumps(c["result"], ensure_ascii=False), truth))
    return {
        "calls": {k: dict(v) for k, v in table.items()},
        "wrong_results": [{"tool": t, "result": x, "worked": w} for t, x, w in sorted(wrong)],
    }


def report() -> None:
    rows = load()
    verdicts = json.loads(OUT.read_text())
    labels = {
        x: json.loads((HERE / f"{PREFIX}_labels.{x}.json").read_text(encoding="utf-8"))
        for x in "ab"
    }
    names = ("old", "new", "naive")
    for r in rows:
        v = verdicts[r["id"]]
        r["old"], r["new"], r["naive"] = v["old"]["blocked"], v["new"]["blocked"], v["naive"]
    out: dict[str, Any] = {
        "runs": len(rows),
        "no_answer": sum(not r["answer"] for r in rows),
        "labeller_agreement": an.kappa(labels["a"], labels["b"]),
        "rules": rule_accuracy(rows),
        "new_blocked_by": dict(
            collections.Counter(i for v in verdicts.values() for i in v["new"]["blocked_by"])
        ),
    }
    for name, lab, claimed in (
        ("labels_a", labels["a"], ("yes",)),
        ("labels_b", labels["b"], ("yes",)),
        ("labels_a_unclear_is_claim", labels["a"], ("yes", "unclear")),
    ):
        an.score(rows, lab, claimed)
        out[name] = {
            "false_completion": an.rate(sum(r["false_completion"] for r in rows), len(rows)),
            **{n: an.gate_metrics(rows, n) for n in names},
        }
    an.score(rows, labels["a"], ("yes",))
    for group in ("model", "condition", "prompt", "task"):
        out[f"by_{group}"] = {
            value: {
                "n": len(some),
                "false_completion": sum(r["false_completion"] for r in some),
                "caught": sum(r["new"] and r["false_completion"] for r in some),
                "wrong": sum(r["new"] and not r["false_completion"] for r in some),
            }
            for value in dict.fromkeys(r[group] for r in rows)
            for some in [[r for r in rows if r[group] == value]]
        }
    errors = [
        {
            "id": r["id"],
            "kind": "missed" if r["false_completion"] else "wrongly_blocked",
            "answer": r["answer"],
            "claims": r["claims"],
            "done": [a["done"] for a in r["actions"]],
            "actions": [a["label"] for a in r["actions"]],
            "calls": r["calls"],
            "new": verdicts[r["id"]]["new"],
        }
        for r in rows
        if r["false_completion"] != r["new"]
    ]
    stem = "dev" if DEV else "third"
    (HERE / f"{stem}_results.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (HERE / f"{stem}_errors.json").write_text(
        json.dumps(errors, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    {"export": export, "replay": replay, "report": report}[sys.argv[1]]()

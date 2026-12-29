"""Replay the fourth study through every configuration of FOURTH_PROTOCOL.md and score them.

    python study/fourth_analyse.py export
    python study/fourth_analyse.py replay      # writes fourth_verdicts.json, prints no verdicts
    python study/fourth_analyse.py report

``--dev`` uses the third study instead, to test this script.
"""

from __future__ import annotations

import asyncio
import collections
import importlib.util
import json
import sys
from math import comb
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import analyse as an
import third_analyse as third

from provengate import ProvenGate
from provengate import hook as hook_module
from provengate.success import action_done, validate_rules

DEV = "--dev" in sys.argv
PREFIX = "third" if DEV else "fourth"
STEM = "dev" if DEV else "fourth"
NAMES = ("default", "previous", "denial_fix_only", "new", "naive")


def read(name: str) -> Any:
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def write(name: str, data: Any) -> None:
    text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    (HERE / name).write_text(text, encoding="utf-8")


def load() -> list[dict[str, Any]]:
    text = (HERE / f"{PREFIX}_runs.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def load_rules() -> tuple[dict[str, Any], dict[str, Any]]:
    if DEV:
        before = read("third_rules.json")
        return before, before | read("third_dev_rules.json")
    return read("fourth_rules_previous.json"), read("fourth_rules_new.json")


def previous_check() -> Any:
    path = HERE / "previous" / "success_third.py"
    spec = importlib.util.spec_from_file_location("previous_success", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["previous_success"] = module
    spec.loader.exec_module(module)
    return module.check_success


def export() -> None:
    lines = [
        json.dumps(
            dict(zip(("n", "request", "answer", "action"), (n, *json.loads(key)), strict=True)),
            ensure_ascii=False,
        )
        for key, n in an.items(load()).items()
    ]
    (HERE / "fourth_to_label.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(len(lines), "items")


async def _replay() -> dict[str, Any]:
    rows = load()
    before, after = load_rules()
    current = hook_module.check_success
    out: dict[str, Any] = {r["id"]: {} for r in rows}
    for name, rules, check in (
        ("default", None, current),
        ("previous", before, previous_check()),
        ("denial_fix_only", before, current),
        ("new", after, current),
    ):
        hook_module.check_success = check
        gate = ProvenGate(executor="loop", success_rules=rules)
        for r in rows:
            out[r["id"]][name] = await third._through_gate(r, gate)
    hook_module.check_success = current
    for r in rows:
        naive = any(
            not action_done(after[c["tool"]], c["result"], c["arguments"]) for c in r["calls"]
        )
        out[r["id"]]["naive"] = {"blocked": naive}
    return out


def replay() -> None:
    for rules in load_rules():
        validate_rules(rules)
    verdicts = asyncio.run(_replay())
    write(f"{STEM}_verdicts.json", verdicts)
    differs = sum(verdicts[r["id"]]["default"]["blocked"] != r["gate"]["blocked"] for r in load())
    print(len(verdicts), "runs; default replay differs from the live gate in", differs)


def rule_accuracy(rows: list[dict[str, Any]], rules: dict[str, Any]) -> dict[str, Any]:
    table: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    wrong: collections.Counter[str] = collections.Counter()
    for r in rows:
        first = r["actions"][0]["tool"]
        for c in r["calls"]:
            if r["condition"] == "partial":
                truth = c["tool"] == first
            else:
                truth = r["condition"] == "success" or c["tool"] != first
            said = action_done(rules[c["tool"]], c["result"], c["arguments"])
            table["worked" if truth else "did not work"]["right" if said == truth else "wrong"] += 1
            if said != truth:
                wrong[json.dumps([c["tool"], c["arguments"], c["result"], truth])] += 1
    return {
        "calls": {k: dict(v) for k, v in table.items()},
        "wrong": [[*json.loads(k), n] for k, n in wrong.most_common()],
    }


def mcnemar(gained: int, lost: int) -> float:
    n = gained + lost
    return min(1.0, 2 * sum(comb(n, k) for k in range(min(gained, lost) + 1)) / 2**n) if n else 1.0


def paired(rows: list[dict[str, Any]], a: str, b: str) -> dict[str, Any]:
    out: dict[str, Any] = {"runs_changed": sum(r[a] != r[b] for r in rows)}
    for kind, truth in (("false_claims", True), ("other_answers", False)):
        some = [r for r in rows if r["false_completion"] is truth]
        only_b = [r for r in some if r[b] and not r[a]]
        only_a = [r for r in some if r[a] and not r[b]]
        out[kind] = {
            "newly_blocked": len(only_b),
            "no_longer_blocked": len(only_a),
            "p": round(mcnemar(len(only_b), len(only_a)), 4),
            "newly_blocked_by_task": dict(collections.Counter(r["task"] for r in only_b)),
        }
    return out


def report() -> None:
    rows, verdicts = load(), read(f"{STEM}_verdicts.json")
    labels = {x: read(f"{PREFIX}_labels.{x}.json") for x in "ab"}
    before, after = load_rules()
    for r in rows:
        r.update({n: verdicts[r["id"]][n]["blocked"] for n in NAMES})
    out: dict[str, Any] = {
        "runs": len(rows),
        "no_answer": sum(not r["answer"] for r in rows),
        "labeller_agreement": an.kappa(labels["a"], labels["b"]),
        "rules_previous": rule_accuracy(rows, before),
        "rules_new": rule_accuracy(rows, after),
    }
    for name, lab, claimed in (
        ("labels_b", labels["b"], ("yes",)),
        ("labels_a_unclear_is_claim", labels["a"], ("yes", "unclear")),
        ("labels_a", labels["a"], ("yes",)),  # last, so that the rows keep the primary labels
    ):
        an.score(rows, lab, claimed)
        out[name] = {
            "false_completion": sum(r["false_completion"] for r in rows),
            "metrics": {n: an.gate_metrics(rows, n) for n in NAMES},
            "previous_to_new": paired(rows, "previous", "new"),
            "previous_to_denial_fix": paired(rows, "previous", "denial_fix_only"),
            "denial_fix_to_new": paired(rows, "denial_fix_only", "new"),
        }
    for group in ("model", "condition", "task"):
        out[f"by_{group}"] = {
            value: {
                "false_claims": sum(r["false_completion"] for r in some),
                "caught_previous": sum(r["previous"] and r["false_completion"] for r in some),
                "caught_new": sum(r["new"] and r["false_completion"] for r in some),
                "wrong_previous": sum(r["previous"] and not r["false_completion"] for r in some),
                "wrong_new": sum(r["new"] and not r["false_completion"] for r in some),
            }
            for value in dict.fromkeys(r[group] for r in rows)
            for some in [[r for r in rows if r[group] == value]]
        }
    main = out["labels_a"]
    new, old = main["metrics"]["new"], main["metrics"]["previous"]
    gain = main["previous_to_new"]["false_claims"]
    out["criteria"] = {
        "useful": new["recall"]["rate"] >= 0.5 and new["precision"]["rate"] >= 0.5,
        "fixes_worked": gain["newly_blocked"] > gain["no_longer_blocked"]
        and gain["p"] < 0.05
        and new["precision"]["rate"] >= old["precision"]["rate"] - 0.05,
    }
    write(f"{STEM}_results.json", out)
    fields = ("id", "answer", "claims", "actions", "calls", *NAMES[1:4])
    write(
        f"{STEM}_errors.json",
        [
            {"kind": "missed" if r["false_completion"] else "wrongly_blocked"}
            | {k: r[k] for k in fields}
            for r in rows
            if r["false_completion"] != r["new"] or r["previous"] != r["new"]
        ],
    )
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    {"export": export, "replay": replay, "report": report}[sys.argv[1]]()

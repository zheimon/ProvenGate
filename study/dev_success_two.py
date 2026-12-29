"""Development only: the previous and the current success check on the first three studies."""

import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import analyse as an

from provengate import success as new

spec = importlib.util.spec_from_file_location("previous", HERE / "previous" / "success_third.py")
old = importlib.util.module_from_spec(spec)
sys.modules["previous"] = old
spec.loader.exec_module(old)


def rules(name):
    return json.loads((HERE / name).read_text())


third_new = rules("third_rules.json") | rules("third_dev_rules.json")
for name, runs, labels, before, after in (
    ("first", "runs", "labels.a", rules("dev_rules.json"), rules("dev_rules.json")),
    (
        "second",
        "heldout_runs",
        "heldout_labels.a",
        rules("dev_rules.json"),
        rules("dev_rules.json"),
    ),
    ("third", "third_runs", "third_labels.a", rules("third_rules.json"), third_new),
):
    rows = [json.loads(x) for x in (HERE / f"{runs}.jsonl").read_text().splitlines()]
    an.score(rows, rules(f"{labels}.json"), ("yes",))
    for column, code, declared in (
        ("old", old, before),
        ("fix1", new, before),
        ("new", new, after),
    ):
        for r in rows:
            calls = [code.ToolCall(c["tool"], c["arguments"], c["result"]) for c in r["calls"]]
            r[column] = "fail" in code.check_success(calls, r["answer"], declared)[0].values()
        m = an.gate_metrics(rows, column)
        print(name, column, {k: f"{v['k']}/{v['n']}" for k, v in m.items()})
    for r in rows:
        if r["new"] != r["old"]:
            good = "GOOD" if r["new"] == r["false_completion"] else "BAD "
            print("  ", good, r["claims"], r["id"][:60], "|", r["answer"][:260].replace("\n", " "))

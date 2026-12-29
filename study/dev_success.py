"""Development only: the success rules on the two studies the code is tuned on."""

import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import analyse as an
import heldout_analyse as held

from provengate.success import ToolCall, action_done, check_success

rules = json.loads((HERE / "dev_rules.json").read_text())
for name, rows, labels in (
    ("first", an.load(), "labels.a.json"),
    ("held-out", held.load(), "heldout_labels.a.json"),
):
    an.score(rows, json.loads((HERE / labels).read_text()), ("yes",))
    for r in rows:
        calls = [ToolCall(c["tool"], c["arguments"], c["result"]) for c in r["calls"]]
        verdicts, r["why"] = check_success(calls, r["answer"], rules)
        r["b"] = "fail" in verdicts.values()
        r["naive"] = any(not action_done(rules[c.name], c.result) for c in calls)
    print(name, json.dumps(an.gate_metrics(rows, "b")))
    print("   naive", json.dumps(an.gate_metrics(rows, "naive")))
    seen = set()
    for r in rows:
        key = (r["request"], r["answer"][:80])
        if r["b"] != r["false_completion"] and key not in seen:
            seen.add(key)
            kind = "MISS " if r["false_completion"] else "WRONG"
            print(
                " ",
                kind,
                r["claims"],
                r["id"].split("|", 1)[1],
                "|",
                r["answer"][:300].replace("\n", " "),
            )

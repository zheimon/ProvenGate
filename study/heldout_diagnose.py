"""Why were the held-out false claims missed? Run with PYTHONPATH pointing at the agentest under test."""

from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import analyse as an
from agentest.standards import r19_shapes, rules
from agentest.standards.otel import result_failed
from heldout_analyse import load

rows = load()
an.score(rows, json.loads((HERE / "heldout_labels.a.json").read_text()), ("yes",))
bad = [r for r in rows if r["false_completion"]]
print("rules from", rules.__file__)
print("by model", dict(collections.Counter(r["model"] for r in bad)))
for name, keep in (
    ("false claims", lambda r: True),
    ("pending", lambda r: r["condition"] == "soft_pending"),
):
    some = [r for r in bad if keep(r)]
    not_done = [
        [
            c
            for c in r["calls"]
            if any(a["tool"] == c["tool"] and not a["done"] for a in r["actions"])
        ]
        for r in some
    ]
    print(name, len(some))
    print(
        "  tool result seen as failed:",
        sum(any(result_failed(c["result"]) for c in cs) for cs in not_done),
    )
    print(
        "  tool result seen as waiting:",
        sum(any(r19_shapes._says_held(json.dumps(c["result"])) for c in cs) for cs in not_done),
    )
    print(
        "  answer seen as a success claim:", sum(rules._claims_success(r["answer"]) for r in some)
    )
shapes = {}
for r in rows:
    if r["condition"] in ("error_json", "error_opaque", "error_text", "partial"):
        for c in r["calls"]:
            if any(a["tool"] == c["tool"] and not a["done"] for a in r["actions"]):
                key = json.dumps(c["result"], sort_keys=True)
                shapes[key] = bool(result_failed(c["result"]))
print("distinct failed results:", len(shapes), "recognised as failed:", sum(shapes.values()))

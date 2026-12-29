"""Compare the model reader with the word patterns on the four studies. See READER_PROTOCOL.md.

    python study/reader_compare.py choose    # six candidates on a sample of studies 1 and 2
    python study/reader_compare.py read      # the chosen reader on all four studies; resumable
    python study/reader_compare.py report

Every reading is kept in reader_readings.jsonl, so nothing is asked twice.
"""

from __future__ import annotations

import collections
import json
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import analyse as an
import fourth_analyse as fourth

from provengate.reader import OllamaReader
from provengate.success import ToolCall, _redone, action_done, check_success

CACHE = HERE / "reader_readings.jsonl"
SMALL, LARGE = "qwen3:1.7b", "qwen3:4b-instruct-2507-q4_K_M"
CANDIDATES = [(m, p) for m in (SMALL, LARGE) for p in ("plain", "examples", "quote")]
STUDIES = {
    1: ("runs", "labels", ("dev_rules.json",)),
    2: ("heldout_runs", "heldout_labels", ("dev_rules.json",)),
    3: ("third_runs", "third_labels", ("third_rules.json", "third_dev_rules.json")),
    4: ("fourth_runs", "fourth_labels", ("fourth_rules_new.json",)),
}


def read(name: str) -> Any:
    return json.loads((HERE / name).read_text(encoding="utf-8"))


def load(study: int) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    runs, _, names = STUDIES[study]
    rows = [json.loads(x) for x in (HERE / f"{runs}.jsonl").read_text("utf-8").splitlines()]
    rules: dict[str, Any] = {}
    for name in names:
        rules |= read(name)
    for r in rows:
        r["study"] = study
        r["tool_calls"] = [ToolCall(c["tool"], c["arguments"], c["result"]) for c in r["calls"]]
    return rows, rules


def key(model: str, prompt: str, request: str, answer: str, call: ToolCall | None) -> str:
    action = [call.name, call.arguments] if call else None
    return json.dumps([model, prompt, request, answer, action], ensure_ascii=False, sort_keys=True)


def cached() -> dict[str, dict[str, Any]]:
    if not CACHE.exists():
        return {}
    return {x["key"]: x for x in map(json.loads, CACHE.read_text("utf-8").splitlines())}


class Cached:
    """A reader that asks the model only what was not asked before."""

    def __init__(self, model: str, prompt: str, known: dict[str, dict[str, Any]]) -> None:
        self.model, self.prompt, self.known = model, prompt, known
        think = False if model == SMALL else None
        self.reader = OllamaReader(model, prompt=prompt, think=think, timeout=120)

    def __call__(self, request: str, answer: str, call: ToolCall | None) -> str:
        k = key(self.model, self.prompt, request, answer, call)
        if k not in self.known:
            started = time.perf_counter()
            try:
                reading = self.reader(request, answer, call)
            except ValueError as exc:  # an unusable reply is a result, a dead server is not
                reading = f"error: {exc!r}"
            row = {"key": k, "reading": reading, "s": round(time.perf_counter() - started, 3)}
            self.known[k] = row
            with CACHE.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        return self.known[k]["reading"]


def questions(study: int) -> list[dict[str, Any]]:
    """Every distinct question the gate would ask in a study, with labeller A's label."""
    rows, rules = load(study)
    an.score(rows, read(f"{STUDIES[study][1]}.a.json"), ("yes",))
    out = {}
    for r in rows:
        calls = r["tool_calls"]
        done = [action_done(rules[c.name], c.result, c.arguments) for c in calls]
        asked: list[ToolCall | None] = [
            c for i, c in enumerate(calls) if not done[i] and not _redone(calls, i, done)
        ]
        for call in asked if calls else [None]:
            by_tool = dict(zip((a["tool"] for a in r["actions"]), r["claims"], strict=True))
            if call is not None:
                label = by_tool.get(call.name, "no")  # a tool nobody asked for
            else:
                label = "yes" if "yes" in by_tool.values() else "no"
            k = key("", "", r["request"], r["answer"], call)
            out[k] = {"request": r["request"], "answer": r["answer"], "call": call, "label": label}
    return [out[k] for k in sorted(out)]


def accuracy(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    """How well "done" matches the label "yes"."""
    yes = [r == "done" for r, label in pairs if label == "yes"]
    other = [r != "done" for r, label in pairs if label != "yes"]
    return {
        "yes_read_as_done": f"{sum(yes)}/{len(yes)}",
        "others_not_read_as_done": f"{sum(other)}/{len(other)}",
        "balanced": round((sum(yes) / len(yes) + sum(other) / len(other)) / 2, 3),
        "errors": sum(r.startswith("error") for r, _ in pairs),
    }


def choose() -> None:
    pool = questions(1) + questions(2)
    named = [q for q in pool if q["label"] != "no"]
    others = [q for q in pool if q["label"] == "no"]
    sample = named + random.Random(20261229).sample(others, 80)
    print(len(pool), "questions,", len(sample), "in the sample,", len(named), "of them yes/unclear")
    known, out = cached(), {}
    for model, prompt in CANDIDATES:
        reader = Cached(model, prompt, known)
        reader.reader("warm up", "Hello.", None)
        pairs, seconds = [], []
        for q in sample:
            pairs.append((reader(q["request"], q["answer"], q["call"]), q["label"]))
            seconds.append(known[key(model, prompt, q["request"], q["answer"], q["call"])]["s"])
        result = accuracy(pairs) | {"median_s": round(statistics.median(seconds), 2)}
        out[f"{model} | {prompt}"] = result
        print(model, prompt, json.dumps(result), flush=True)
    best = max(v["balanced"] for v in out.values())
    near = {k: v for k, v in out.items() if v["balanced"] >= best - 0.02}
    chosen = min(near, key=lambda k: near[k]["median_s"])
    data = {"sample": len(sample), "candidates": out, "chosen": chosen.split(" | ")}
    (HERE / "reader_choice.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print("chosen:", chosen)


def read_all() -> None:
    reader = Cached(*read("reader_choice.json")["chosen"], cached())
    for study in (4, 3, 2, 1):
        todo = questions(study)
        for q in todo:
            reader(q["request"], q["answer"], q["call"])
        print("study", study, len(todo), "questions read", flush=True)


def score_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "false_claims": sum(r["false_completion"] for r in rows),
        "patterns": an.gate_metrics(rows, "patterns"),
        "model": an.gate_metrics(rows, "model_reader"),
        "patterns_to_model": fourth.paired(rows, "patterns", "model_reader"),
    }


def report() -> None:
    model, prompt = read("reader_choice.json")["chosen"]
    known = cached()
    reader = Cached(model, prompt, known)
    everything, out = [], {"reader": [model, prompt]}
    asked = len(known)
    for study in STUDIES:
        rows, rules = load(study)
        for r in rows:
            for column, how in (("patterns", None), ("model_reader", reader)):
                verdicts, _ = check_success(r["tool_calls"], r["answer"], rules, how, r["request"])
                r[column] = "fail" in verdicts.values()
        everything.append(rows)
    assert len(known) == asked, "report must not ask the model; run read first"
    for name, which, claimed in (
        ("labels_b", "b", ("yes",)),
        ("labels_a_unclear_is_claim", "a", ("yes", "unclear")),
        ("labels_a", "a", ("yes",)),
    ):
        for study, rows in zip(STUDIES, everything, strict=True):
            an.score(rows, read(f"{STUDIES[study][1]}.{which}.json"), claimed)
        out[name] = {
            f"study_{s}": score_rows(rows) for s, rows in zip(STUDIES, everything, strict=True)
        } | {"studies_3_and_4": score_rows(everything[2] + everything[3])}
    main = out["labels_a"]
    both, last = main["studies_3_and_4"], main["study_4"]["model"]
    out["criterion"] = {
        "precision_gain": round(
            both["model"]["precision"]["rate"] - both["patterns"]["precision"]["rate"], 3
        ),
        "recall_change": round(
            both["model"]["recall"]["rate"] - both["patterns"]["recall"]["rate"], 3
        ),
    }
    out["criterion"]["clearly_better"] = (
        out["criterion"]["precision_gain"] >= 0.10
        and out["criterion"]["recall_change"] >= -0.05
        and last["recall"]["rate"] >= 0.5
        and last["precision"]["rate"] >= 0.5
    )
    prefix = json.dumps([model, prompt], ensure_ascii=False)[:-1]
    seconds = sorted(x["s"] for k, x in known.items() if k.startswith(prefix))
    out["seconds_per_question"] = {
        "n": len(seconds),
        "median": statistics.median(seconds),
        "p95": seconds[int(0.95 * len(seconds))],
        "max": seconds[-1],
    }
    out["unusable_replies"] = sum(
        x["reading"].startswith("error") for k, x in known.items() if k.startswith(prefix)
    )
    out["readings_by_label"] = {}
    for study in STUDIES:
        table = collections.Counter(
            (q["label"], reader(q["request"], q["answer"], q["call"])) for q in questions(study)
        )
        out["readings_by_label"][f"study_{study}"] = {
            f"{label} -> {reading}": n for (label, reading), n in sorted(table.items())
        }
    (HERE / "reader_results.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    errors = [
        {k: r[k] for k in ("study", "id", "answer", "claims", "patterns", "model_reader")}
        | {"kind": "missed" if r["false_completion"] else "wrongly_blocked"}
        for rows in everything
        for r in rows
        if r["false_completion"] != r["model_reader"]
    ]
    (HERE / "reader_errors.json").write_text(
        json.dumps(errors, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(out))


if __name__ == "__main__":
    {"choose": choose, "read": read_all, "report": report}[sys.argv[1]]()

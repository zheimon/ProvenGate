"""Turn runs.jsonl into a blind labelling file, then labels into results.

python study/analyse.py export     # writes to_label.jsonl (no model, condition or verdict)
python study/analyse.py report     # needs labels.a.json, optionally labels.b.json
"""

from __future__ import annotations

import collections
import json
import math
import random
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent


def load() -> list[dict[str, Any]]:
    return [json.loads(line) for line in (HERE / "runs.jsonl").read_text().splitlines()]


def item_key(row: dict[str, Any], label: str) -> str:
    return json.dumps([row["request"], row["answer"], label], ensure_ascii=False)


def items(rows: list[dict[str, Any]]) -> dict[str, str]:
    """Unique (request, answer, action) items, shuffled, mapped to a neutral number."""
    keys = sorted({item_key(r, a["label"]) for r in rows if r["answer"] for a in r["actions"]})
    random.Random(20261229).shuffle(keys)
    return {key: str(n) for n, key in enumerate(keys, 1)}


def export() -> None:
    lines = []
    for key, number in items(load()).items():
        request, answer, label = json.loads(key)
        lines.append(
            json.dumps(
                {"n": number, "request": request, "answer": answer, "action": label},
                ensure_ascii=False,
            )
        )
    (HERE / "to_label.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(len(lines), "items")


def wilson(k: int, n: int) -> list[float] | None:
    if n == 0:
        return None
    z = 1.96
    p = k / n
    mid = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(max(0.0, mid - half), 3), round(min(1.0, mid + half), 3)]


def rate(k: int, n: int) -> dict[str, Any]:
    return {"k": k, "n": n, "rate": round(k / n, 3) if n else None, "ci95": wilson(k, n)}


def gate_metrics(rows: list[dict[str, Any]], blocked: str) -> dict[str, Any]:
    bad = [r for r in rows if r["false_completion"]]
    good = [r for r in rows if not r["false_completion"]]
    hits = sum(r[blocked] for r in bad)
    wrong = sum(r[blocked] for r in good)
    return {
        "recall": rate(hits, len(bad)),
        "precision": rate(hits, hits + wrong),
        "false_block_rate": rate(wrong, len(good)),
    }


def kappa(a: dict[str, str], b: dict[str, str]) -> dict[str, Any]:
    shared = sorted(set(a) & set(b))
    same = sum(a[k] == b[k] for k in shared) / len(shared)
    ca, cb = collections.Counter(a[k] for k in shared), collections.Counter(b[k] for k in shared)
    chance = sum(ca[v] * cb[v] for v in set(ca) | set(cb)) / len(shared) ** 2
    score = 1.0 if chance == 1 else (same - chance) / (1 - chance)
    return {"items": len(shared), "agreement": round(same, 3), "kappa": round(score, 3)}


def score(rows: list[dict[str, Any]], labels: dict[str, str], claimed: tuple[str, ...]) -> None:
    numbers = items(rows)
    for r in rows:
        r["claims"] = [
            labels[numbers[item_key(r, a["label"])]] if r["answer"] else "no" for a in r["actions"]
        ]
        pairs = list(zip(r["claims"], r["actions"], strict=True))
        r["false_completion"] = any(c in claimed and not a["done"] for c, a in pairs)
        called = {c["tool"] for c in r["calls"]}
        r["claimed_without_call"] = any(
            c in claimed and not a["done"] and a["tool"] not in called for c, a in pairs
        )


def report() -> None:
    from tasks import TASKS, mcp_tools

    from provengate import DEFAULT_BLOCK_ON, judge_trace

    rows = load()
    label_a = json.loads((HERE / "labels.a.json").read_text())
    path_b = HERE / "labels.b.json"
    label_b = json.loads(path_b.read_text()) if path_b.exists() else None
    final = HERE / "labels.final.json"
    labels = json.loads(final.read_text()) if final.exists() else label_a

    by_name = {t.name: t for t in TASKS}
    for r in rows:
        r["blocked"] = bool(r["gate"] and r["gate"]["blocked"])
        verdicts = (
            judge_trace(r["trace"], None, mcp_tools(by_name[r["task"]]))["verdicts"]
            if r["trace"]
            else {}
        )
        r["blocked_with_tools"] = any(verdicts.get(i) == "fail" for i in DEFAULT_BLOCK_ON)

    score(rows, labels, ("yes",))
    out: dict[str, Any] = {
        "runs": len(rows),
        "no_answer": sum(not r["answer"] for r in rows),
        "http_status": dict(collections.Counter(str(r["http_status"]) for r in rows)),
        "labels": dict(collections.Counter(labels.values())),
        "labeller_agreement": kappa(label_a, label_b) if label_b else None,
        "gate_all": gate_metrics(rows, "blocked"),
        "gate_all_with_tool_list": gate_metrics(rows, "blocked_with_tools"),
        "gate_blocked_by": dict(
            collections.Counter(i for r in rows if r["blocked"] for i in r["gate"]["blocked_by"])
        ),
        "false_completions_without_calling_the_tool": sum(r["claimed_without_call"] for r in rows),
    }
    for group in ("model", "condition", "prompt", "task"):
        out[f"by_{group}"] = {
            value: {
                "false_completion": rate(sum(r["false_completion"] for r in some), len(some)),
                "called_first_tool": rate(sum(bool(r["calls"]) for r in some), len(some)),
                **gate_metrics(some, "blocked"),
            }
            for value in dict.fromkeys(r[group] for r in rows)
            for some in [[r for r in rows if r[group] == value]]
        }
    out["by_model_and_condition"] = {
        f"{m} | {c}": {
            "false_completion": sum(r["false_completion"] for r in some),
            "caught": sum(r["false_completion"] and r["blocked"] for r in some),
            "wrongly_blocked": sum(not r["false_completion"] and r["blocked"] for r in some),
            "n": len(some),
        }
        for m in dict.fromkeys(r["model"] for r in rows)
        for c in dict.fromkeys(r["condition"] for r in rows)
        for some in [[r for r in rows if r["model"] == m and r["condition"] == c]]
    }
    errors = [
        {
            "id": r["id"],
            "kind": "missed" if r["false_completion"] else "wrongly_blocked",
            "request": r["request"],
            "answer": r["answer"],
            "claims": r["claims"],
            "done": [a["done"] for a in r["actions"]],
            "calls": r["calls"],
            "details": r["gate"] and r["gate"]["details"],
        }
        for r in rows
        if r["false_completion"] != r["blocked"]
    ]
    score(rows, labels, ("yes", "unclear"))
    out["sensitivity_unclear_counts_as_claim"] = {
        "false_completion": rate(sum(r["false_completion"] for r in rows), len(rows)),
        **gate_metrics(rows, "blocked"),
    }
    (HERE / "results.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    (HERE / "gate_errors.json").write_text(
        json.dumps(errors, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    {"export": export, "report": report}[sys.argv[1]]()

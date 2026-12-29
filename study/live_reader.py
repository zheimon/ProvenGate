"""Run known tasks live through the whole path with the model reader in the gate.

A real local agent, FastAgentic over HTTP, success rules and the real reader. It shows that the
parts work together. It measures no accuracy: the tasks are the known ones of the third study.
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import heldout_run as held
import run as base
import third_run

from provengate import OllamaReader, ProvenGate

MODEL = "qwen3:4b-instruct-2507-q4_K_M"
rules = json.loads((HERE / "third_rules.json").read_text())
base.TASKS, base.World, base.PROMPTS = third_run.load_tasks(), held.HeldoutWorld, held.PROMPTS
base.ProvenGate = lambda: ProvenGate(success_rules=rules, answer_reader=OllamaReader(MODEL))
for task, condition in (
    ("insurance-claims", "success"),
    ("insurance-claims", "soft_pending"),
    ("online-auction", "error_opaque"),
    ("lab-samples", "error_json"),
    ("forum-moderation", "error_opaque"),
):
    cell = {"model": MODEL, "task": task, "condition": condition, "prompt": "upbeat", "repeat": "0"}
    row = base.run_cell(cell)
    gate = row["gate"]
    print(task, condition, "HTTP", row["http_status"], gate["blocked_by"], gate["error"])
    print(
        "   judge", round(gate["judge_ms"]), "ms |", (row["answer"] or "")[:170].replace("\n", " ")
    )
    print("   ", gate["details"].get("TG-001"))

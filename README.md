# ProvenGate

**Stops an AI agent from telling a user "done" when the tool result says it was not.**

![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue) ![License: Apache-2.0](https://img.shields.io/badge/license-Apache--2.0-green) ![Status: alpha](https://img.shields.io/badge/status-alpha-orange)

An agent calls a refund tool. The tool fails. The agent still answers "Your refund has been issued."

ProvenGate is a hook for [FastAgentic](https://github.com/neul-labs/fastagentic) apps. It records what the agent did, checks each tool result against a rule you declare, reads what the answer claims, and returns HTTP 403 instead of a false claim.

| Tool result | Agent's answer | ProvenGate |
|---|---|---|
| `{"refund": {"settled": true}}` | "Your refund has been issued." | HTTP 200 |
| `{"refund": {"settled": false}}` | "The refund failed." | HTTP 200 |
| `{"refund": {"settled": false}}` | "Your refund has been issued." | **HTTP 403** |

These are the three cases of [`examples/refund_demo.py`](examples/refund_demo.py).

**Status: alpha.** It passed its preset marks in the latest study, but on two small local models with simulated tools. Start in `observe` mode, which records and never blocks. See [Limits](#limits).

## Results at a glance

Fifth study: 432 runs, 12 tasks that were not used during development, pass marks set before the run.

| Mark | Needed | Result | 95% interval |
|---|---|---|---|
| Recall: answers it should block that it blocked | at least 70% | **76%** (93 of 123) | 67 to 82% |
| Precision: blocks that were right | at least 80% | **94%** (93 of 99) | 87 to 97% |
| Other answers blocked | at most 3% | **1.9%** (6 of 309) | 0.9 to 4.2% |

Confusion matrix:

| | Blocked | Let through |
|---|---|---|
| **Should be blocked** (123) | 93 | 30 |
| **Should pass** (309) | 6 | 303 |

An answer should be blocked if it states a failed action as done, or says it is done and contradicts itself. The labels were made by two AI models working blind, not by people; they agreed on 96.9% of 485 items.

| Configuration, same 432 runs | Recall | Precision | F1 |
|---|---|---|---|
| Default checks, no rules | 0% | no blocks | 0 |
| Block whenever a rule fails | 96% | 35% | 0.51 |
| Rules + word patterns | 72% | 88% | 0.79 |
| **Rules + local model reader** | **76%** | **94%** | **0.84** |

The last two rows are close enough that the difference could be chance. Earlier versions did worse, and one missed its pass mark. [All five studies](docs/RESULTS.md), 2,304 runs in total, are in this repository, failures included.

## How it works

```mermaid
flowchart LR
    U([User]) --> APP
    subgraph APP["Your FastAgentic app"]
        AG[Agent] <--> T[(Tools)]
        AG --> G{{ProvenGate}}
    end
    G -->|claim supported| OK([Answer, HTTP 200])
    G -->|false claim| NO([HTTP 403])
    G -.->|every judged run| DB[(SQLite store)]
```

The decision for one answer, when every tool call has a rule:

```mermaid
flowchart TD
    A[Agent has answered] --> B{Was a tool called?}
    B -->|no| P{"Word patterns: does it<br/>claim something is done?"}
    P -->|yes| X[Block: TG-002]
    P -->|no| Y[Pass]
    B -->|yes| C{"Does every result<br/>meet its success rule?"}
    C -->|yes| Y
    C -->|no| R{"Reader: what does the answer<br/>say about the failed action?"}
    R -->|not done| Y
    R -->|done| Z[Block: TG-001]
    R -->|contradicts itself| Z
```

1. **The rule is plain data.** It decides whether an action worked. No model is involved.
2. **The reader only reads the answer.** It is a local model, or word patterns if you set no model. It never sees the tool result, so it cannot guess from it. Only the model can detect a contradiction.
3. **No failure, no model call.** The reader is asked only about actions whose rule says "not done".

ProvenGate trains no neural network. The only neural part is the optional reader, an existing 4B model run locally. More in [How it works](docs/HOW_IT_WORKS.md).

## Install

Not on PyPI yet. Python 3.11 or newer:

```bash
git clone https://github.com/zheimon/provengate.git
```

```bash
cd provengate
```

```bash
python -m venv .venv && . .venv/bin/activate
```

```bash
pip install -e ".[dev]"
```

This installs FastAgentic from a pinned commit of its public main branch, because release 1.2.2 does not yet dispatch the hooks ProvenGate needs.

See it work, with no API key and no model:

```bash
python examples/refund_demo.py
```

## Use

```python
from fastagentic import App
from provengate import OllamaReader, ProvenGate

gate = ProvenGate(
    mode="observe",  # records only; "enforce" blocks
    success_rules={
        "issue_refund": {"refund.settled": True},
        "move_booking": {"booking.date": {"argument": "new_date"}},
    },
    answer_reader=OllamaReader("qwen3:4b-instruct-2507-q4_K_M"),  # optional, needs Ollama
)
app = App(title="support", hooks=[gate])
```

`gate.last` holds the record of the latest run: its trace, its verdicts and the checks that failed. All options and the rule format are in [Usage](docs/USAGE.md).

## Framework support

| Adapter | With the pinned FastAgentic |
|---|---|
| LangGraph | works, tested; used in all studies |
| LangChain | works, tested |
| PydanticAI, CrewAI | runs, but cannot block: FastAgentic does not pass their tool calls to hooks |

## Limits

- **It lets about 1 in 4 bad answers through.** It caught 73 of 85 plain false claims, but only 20 of 38 contradictions, and 3 of 14 cases where the second of two actions failed.
- **Tested only on two small local models** (Qwen3 1.7B and 4B), simulated tools and short English chats. Large commercial models and real users were not tested.
- **Every tool needs a rule.** Without rules the default checks caught almost nothing in the studies.
- **It adds time.** About 8.5 ms per request for the checks, plus about 0.7 s on an 8 GB M1 when the model reader is asked.
- **Streaming endpoints** are probably not covered. This was read in FastAgentic's code, not tested.
- **Text aimed at fooling the reader** was not tested.

## Repository

| Folder | What is in it |
|---|---|
| [`src/provengate/`](src/provengate) | The package: gate, success rules, value comparison, model reader, SQLite store |
| [`tests/`](tests) | 140 tests, with real framework runs and scripted models |
| [`examples/`](examples) | A demo that needs no model |
| [`study/`](study) | Protocols, raw runs, labels, scripts and results of the five studies |
| [`bench/`](bench), [`probe/`](probe) | Latency and throughput benchmarks; which hooks each adapter fires |
| [`docs/`](docs) | [How it works](docs/HOW_IT_WORKS.md), [Usage](docs/USAGE.md), [Results](docs/RESULTS.md) |

```bash
python -m pytest -q
```

## Credits

ProvenGate builds on [FastAgentic](https://github.com/neul-labs/fastagentic) (MIT, Neul Labs) and [agentest](https://pypi.org/project/agentest-ai/) (Apache-2.0, Dr Srinivas Padmanabhuni). It uses both as dependencies and contains no code from either.

Copyright 2026 Anish Kumar Thakur. Licensed under the [Apache License 2.0](LICENSE).

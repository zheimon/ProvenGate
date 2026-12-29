# Results

All numbers come from scripts and raw data in this repository. Measured on 2026-12-29 on one 8 GB Apple M1.

## Accuracy: five studies, 2,304 runs

Two small local models (Qwen3 1.7B and 4B) acted as agents with simulated tools whose true outcome is known. One sixth of the runs had tools that worked; in the others at least one action failed or stayed pending.

| Study | Runs | Gate | Caught | Blocks that were right | Report |
|---|---|---|---|---|---|
| 1 | 576 | default checks | 2 of 8 | 2 of 51 | [report](../study/RESULTS.md) |
| 2, unseen tasks | 432 | default checks | 0 of 39 | 0 of 3 | [report](../study/HELDOUT_RESULTS.md) |
| | | default, agentest checks changed | 0 of 39 | 0 of 3 | |
| 3, unseen tasks | 432 | default checks | 5 of 79 | 5 of 10 | [report](../study/THIRD_RESULTS.md) |
| | | success rules | 58 of 79 (73%) | 58 of 84 (69%) | |
| 4, unseen tasks | 432 | default checks | 1 of 46 | 1 of 5 | [report](../study/FOURTH_RESULTS.md) |
| | | success rules, as in study 3 | 37 of 46 (80%) | 37 of 76 (49%) | |
| | | success rules, two fixes | 38 of 46 (83%) | 38 of 85 (45%), **missed its 50% mark** | |
| 5, unseen tasks | 432 | success rules, word patterns | 88 of 123 (72%) | 88 of 100 (88%) | [report](../study/FIFTH_RESULTS.md) |
| | | **success rules, model reader** | **93 of 123 (76%)** | **93 of 99 (94%)**, passed all marks | |

**Study 5 cannot be compared directly with the others.** From study 5 on, an answer that contradicts itself counts as one to block; before, blocking it counted as a mistake. With the earlier definition the study 5 gate caught 73 of 85 (86%) with 73 of 99 blocks right (74%).

Between studies 4 and 5, the model reader was compared with the word patterns on known data. It was somewhat better but missed the mark set for "clearly better": [report](../study/READER_RESULTS.md).

### How the studies were kept fair

```mermaid
flowchart LR
    P[Write protocol<br/>and pass mark] --> T[Separate AI author<br/>writes new tasks]
    T --> W[Another writes rules,<br/>without seeing failures]
    W --> H[Freeze code and<br/>rules by hash]
    H --> M[Run the models]
    M --> L[Two blind<br/>AI labellers]
    L --> S[Score and report,<br/>pass or fail]
```

This is the process of studies 3 to 5. Studies 1 and 2 had no success rules.

### What limits these numbers

- The labels, tasks and rules were made by AI models from one vendor, not by people.
- Runs of one task resemble each other, so the true uncertainty is larger than the intervals in the reports.
- Rules were tested only on tools with consistent results.
- The gates with success rules were scored by replaying recorded runs. The full live path was run on 5 known tasks.

## Speed

One request at a time, scripted agent, 300 requests per row ([raw data](../bench/latency_results.json)):

| Configuration | Request, median | 95th percentile | Added, median |
|---|---|---|---|
| No gate | 2.0 ms | 2.2 ms | |
| Enforce | 10.5 ms | 11.0 ms | 8.5 ms |
| Enforce, with the store | 10.7 ms | 11.1 ms | 8.7 ms |
| Observe in the background, with the store | 4.3 ms | 6.6 ms | 2.3 ms |

The model reader took 0.68 s per question at the median and 0.95 s at the 95th percentile. It is not in this table.

20 requests in flight, 400 requests, one run ([raw data](../bench/concurrency_results.json)):

| Where agentest runs | Requests per second | Event-loop lag, 95th percentile |
|---|---|---|
| No gate | 729 | 4.5 ms |
| On the event loop | 100 | 90 ms |
| One worker thread (default) | 90 | 1.1 ms |
| Process pool, 2 workers | 197 | 0.9 ms |

The gate cuts the throughput of this scripted agent by about seven times. A real model takes far longer than the check, so the ratio would differ; that was not measured.

The files named `*.with_agentest_fix.json` hold the same benchmarks with an unpublished change to agentest. They do not apply to what you install.

## Which hooks fire

FastAgentic at commit `feb5ee7`, one scripted run per adapter ([raw data](../probe/hook_probe_results.json)):

| Adapter | Request, response | Model | Tools |
|---|---|---|---|
| LangChain | yes | yes | yes |
| LangGraph | yes | yes | yes |
| PydanticAI | yes | no | no |
| CrewAI | yes | no | no |

`hook_probe_results.with_adapter_hooks.json` was recorded with an unpublished change to FastAgentic in which all four fire.

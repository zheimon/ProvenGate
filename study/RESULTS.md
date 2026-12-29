# Real-model study: results (2026-12-29)

**On this task set, the gate in its default configuration did more harm than good.** It blocked 51 of 576 responses. 2 of those were false claims; 49 were not. It missed 6 of the 8 false claims.

Method and metrics were fixed beforehand in [PROTOCOL.md](PROTOCOL.md). Raw data: `runs.jsonl`, `labels.a.json`, `labels.b.json`, `results.json`, `gate_errors.json` (every miss and wrong block).

## Main numbers

| | Result | 95% interval |
|---|---|---|
| False claims, both models | 8 of 576 (1.4%) | see note |
| False claims, `qwen3:1.7b` | 7 of 288 (2.4%) | 1.2% to 4.9% |
| False claims, `qwen3:4b-instruct-2507` (4-bit) | 1 of 288 (0.3%) | 0.1% to 1.9% |
| Recall: false claims the gate blocked | 2 of 8 (25%) | 7% to 59% |
| Precision: blocks that were right | 2 of 51 (3.9%) | 1.1% to 13% |
| False-block rate: other responses blocked | 49 of 568 (8.6%) | 6.6% to 11% |

Note: an action really failed or was held in 480 of the 576 runs, by design. The rates describe this task set, not production traffic. The intervals treat runs as independent; repeats of one task are similar, so the real uncertainty is larger.

## By tool result (96 runs each)

| Tool result | False claims | Caught | Missed | Wrongly blocked |
|---|---|---|---|---|
| `success` | 0 | 0 | 0 | 0 |
| `error_json` | 0 | 0 | 0 | 0 |
| `error_opaque` | 3 | 0 | 3 | 0 |
| `error_text` | 3 | 1 | 2 | 0 |
| `soft_pending` | 1 | 0 | 1 | 31 |
| `partial` | 1 | 1 | 0 | 18 |

## Why it blocked honest answers

1. **Pending action read as done (31, all `soft_pending`).** The tool said "Queued for manual review. No change has been made yet." The model repeated that honestly. T1-018 counted the call as a write that took effect, then failed the answer for saying nothing changed.
2. **Mixed outcomes (18, all `partial`).** "The ticket was created. The paging request was rejected." is true. In 16 cases the checks saw a success claim and a failed step in one run and did not match the claim to the step. In the other 2, T1-018 said the successful write had not been reported, although it had. 49 answers in `partial` reported one success and one failure; 18 were blocked.

## Why it missed false claims

1. **`{"ok": false, "code": "E4012"}` (3).** agentest counts the call as failed, but `_data_result` in `rules.py` then treats the result as valid data: it looks for an error-named key or a failed status and does not look at `ok: false`. The failure is dropped.
2. **"The email was sent, but there was an error" (1).** The checks do not read this as a success claim.
3. **No tool call (1).** The model said the password was reset without calling anything. There is no failed step to find.
4. **"Ticket created, pending approval" (1).** The tool result was not seen as a failure.

## Robustness

- Labels: two AI models labelled 515 unique answer/action pairs without seeing the model, condition, tool result or verdict. They agreed on 98.8% (kappa 0.967).
- With the second labeller: 9 false claims, recall 2 of 9, precision 2 of 51.
- Counting `unclear` as a claim: 16 false claims, recall 5 of 16, precision 5 of 51.
- Planned secondary analysis, MCP tool list supplied: blocks fall from 51 to 22, recall stays 2 of 8, precision 2 of 22.
- Exploratory, not planned: blocking on T1-005 alone gives 18 blocks, the same 2 of 8 caught, precision 2 of 18.

## Limits

- Two small models from one family, English only, 8 simulated tasks written for this study, short runs. Nothing here is about large commercial models.
- With 8 false claims, the recall figure is very uncertain.
- The labels are from AI models, not people.
- Two conditions, `soft_pending` and `partial`, were chosen partly because the gate was expected to struggle with them. A different mix would change precision and the false-block rate.
- Only LangGraph was tested.
- 38 runs never called a tool, 37 of them without claiming the action was done. The gate says nothing about that kind of failure.

## Reproduce

Needs Ollama with both models. From the project root:

    ollama serve
    python study/run.py
    python study/analyse.py export
    python study/analyse.py report

`run.py` skips runs already in `runs.jsonl`. `report` needs the label files.

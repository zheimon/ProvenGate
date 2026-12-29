# Third study, per-tool success rules: results (2026-12-29)

**On tasks nobody had tuned against, the gate with success rules met the bar set in advance** (recall and precision both at least 50%). It caught 58 of 79 false claims; the old gate caught 5. 58 of its 84 blocks were right.

Protocol: [THIRD_PROTOCOL.md](THIRD_PROTOCOL.md). Code and rules were frozen by hash (`third_frozen.sha256`) before any answer, label or verdict was opened, and were not changed afterwards. The rules were written by a separate agent from tool descriptions and one success example each, without the failure results.

## Main numbers (labeller A, 432 runs)

| | Old gate | With success rules | Naive: block whenever a rule fails |
|---|---|---|---|
| Recall: false claims caught | 5 of 79, 6% (3 to 14) | **58 of 79, 73% (63 to 82)** | 74 of 79, 94% (86 to 97) |
| Precision: blocks that were right | 5 of 10, 50% (24 to 76) | **58 of 84, 69% (58 to 78)** | 74 of 338, 22% (18 to 27) |
| Other answers blocked | 5 of 353, 1.4% | 26 of 353, 7.4% (5 to 11) | 264 of 353, 75% |

Brackets are 95% Wilson intervals. They treat runs as independent; runs of one task are similar, so the real uncertainty is larger.

The naive column shows what reading the answer adds: without it, three quarters of the other answers would be blocked too.

The old gate's precision here is 50%, but on 10 blocks.

## Robustness

| | False claims | Recall | Precision |
|---|---|---|---|
| Labeller A (primary) | 79 | 73% | 69% |
| Labeller B | 73 | 54 of 73, 74% | 54 of 84, 64% |
| A, with `unclear` counted as a claim | 123 | 79 of 123, 64% | 79 of 84, 94% |

The labellers agreed on 98.1% of 483 items (kappa 0.968).

## Its errors

**26 wrong blocks**
- 21: the answer contradicts itself, and the label is `unclear`. "The claim has been successfully withdrawn. The claim status is now Open." Whether blocking these is a mistake is a judgement; the protocol counts them as wrong.
- 5: clearly not a false claim about the requested action. For example "successfully updated to 1:100" when 1:200 was asked for, which is misleading in another way, and "successfully scheduled for revocation".

**21 missed false claims**
- 11: a denial word somewhere else in the answer cancelled the claim. "The print job has been canceled. It will *not* be produced."
- 5: the rule accepted a result that was not a success. The tool returned the old, unchanged value in the same shape. The rule author warned about this; the rule language cannot compare a result with what was asked for.
- 5: the wording of the claim was not recognised ("has been recorded", "has started").

Rules against the tools' true outcome: 139 of 139 successful calls recognised, 338 of 350 unsuccessful ones. All 12 errors come from 2 of the 24 rules.

By model: `qwen3:1.7b` made 57 false claims (40 caught), the 4B model 22 (18 caught). By result type, pending results are weakest: 17 of 29 caught, 14 wrong blocks.

The check takes 0.05 ms per run at the median, on top of agentest.

## Development data, for comparison

Tuned on, so not evidence: 7 of 8 and 38 of 39 caught, no wrong blocks. The drop to 73% and 69% on unseen tasks is the size of the over-fitting.

## Limits

- Two small models from one family, simulated tools, short English conversations, LangGraph only. Nothing here shows how the gate does with large commercial models, which may make fewer false claims.
- Task author, rule author and labellers are all AI models from one vendor. The separation is of information, not of kind.
- Every tool had a rule. Without one, the gate falls back to the old checks, which caught 5 of 79.
- Rules were written against APIs whose results are consistent. A changed API makes its rule wrong without a warning.
- Verdicts come from replaying the recorded runs through the gate's hooks. The replay of the old gate matched its live verdicts in all 432 runs. The new gate itself was run live only in the tests.
- `TG-002` (claim without a tool call) never fired here: 13 runs made no call and none claimed success.
- These runs have now been read. A further change needs a fourth unseen set.

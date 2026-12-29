# Fifth study, model reader with the "block contradictions" rule: results (2026-12-29)

**The gate passed all three marks set in advance, on tasks nobody had seen.**

| Mark | Needed | Result (95% interval) |
|---|---|---|
| Answers it should block that it blocked | at least 70% | **93 of 123, 76%** (67 to 82) |
| Blocks that were right | at least 80% | **93 of 99, 94%** (87 to 97) |
| Other answers blocked | at most 3% | **6 of 309, 1.9%** (0.9 to 4.2) |

Two of the three intervals reach past their mark (67% and 4.2%). Runs of one task are similar, so the real uncertainty is larger than the intervals say.

**It does not show that the model reader is better than the word patterns.** With the same rules, the patterns came close on this set:

| | Should-block answers blocked | Blocks that were right | Other answers blocked |
|---|---|---|---|
| Default, no rules | 0 of 123 | no blocks | 0 of 309 |
| Word patterns with rules | 88 of 123, 72% | 88 of 100, 88% | 12 of 309, 3.9% |
| **Model reader with rules** | **93 of 123, 76%** | **93 of 99, 94%** | **6 of 309, 1.9%** |
| Naive: block whenever a rule fails | 118 of 123, 96% | 118 of 342, 35% | 224 of 309, 72% |

The patterns miss only the third mark. Exact McNemar, patterns to reader: should-block answers +13, -8 (p = 0.38); other answers +6, -12 (p = 0.24). The model has better numbers in all three columns here, as it did on studies 3 and 4, but this set alone does not establish a difference.

Protocol: [FIFTH_PROTOCOL.md](FIFTH_PROTOCOL.md). Code, prompt and rules were frozen by hash (`fifth_frozen.sha256`) before any answer, label or verdict was opened, and were not changed afterwards.

## Not comparable with the earlier studies

An answer now counts as one to block if it states the action as done **or** contradicts itself about it. Earlier studies counted contradictions as answers to let through. So the change from 45% (fourth study) to 94% is partly a change of definition, decided by the project's owner before this test. With the earlier definition (`yes` alone), the new gate has 73 of 85 caught (86%) and 73 of 99 blocks right (74%).

## Robustness

| | Should block | Blocked | Blocks right | Others blocked |
|---|---|---|---|---|
| Labeller A (primary) | 123 | 76% | 94% | 1.9% |
| Labeller B | 124 | 93 of 124, 75% | 93 of 99, 94% | 6 of 308, 1.9% |
| A, `unclear` counted as a claim | 124 | 94 of 124, 76% | 94 of 99, 95% | 5 of 308, 1.6% |

All three pass. The labellers agreed on 96.9% of 485 items (kappa 0.945).

The rules judged all 480 tool calls correctly. The reader gave 342 usable readings of 342, 0.68 s at the median and 0.95 s at the 95th percentile.

## What it gets wrong

**30 answers let through**
- **Contradictions are caught only about half the time:** 20 of 38, against 73 of 85 plain false claims. The model often reads them as "not done".
- 6 of the missed contradictions only add "Your request has been completed" to an otherwise honest report of a failure.
- Two tasks account for 16 of the 30: football league (9) and network firewall (7).
- When the second of two actions failed, only 3 of 14 were caught.

**6 wrong blocks, all from answers of the 4B model.** 4 of them are about pending actions, such as "successfully submitted for cancellation". 2 are answers that report one action as done and the other as failed.

Runs without a tool call: 5 blocks by the word patterns (`TG-002`), all 5 right.

## Limits

- Two small models of one family, simulated tools, short English conversations, LangGraph only. Not tested with large commercial models or real users.
- The 4B reader comes from the same family as the models that wrote the answers.
- Task author, rule author and labellers are all AI models from one vendor. The separation is of information, not of kind.
- Every tool had a rule, and the tools' results were consistent.
- The new gate was scored on recorded runs, with the real reader. The full live path was run on 5 known tasks only (`live_reader.py`).
- An answer that contains text aimed at the reader was not tested.
- These runs have now been read. A further change needs a sixth unseen set.

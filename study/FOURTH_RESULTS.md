# Fourth study, denial fix and argument comparison: results (2026-12-29)

**Both criteria set in advance were missed.**

- **The gate is not shown to be useful on this set.** It caught 38 of 46 false claims (83%), but only 38 of its 85 blocks were right (45%; the bar was 50%).
- **The fixes are not shown to work.** On the same runs they caught 1 more false claim than the previous version and blocked 8 more other answers.

The previous version also misses the 50% precision bar here (37 of 76, 49%). It passed in the third study with 69%, so that result did not fully carry over.

Protocol: [FOURTH_PROTOCOL.md](FOURTH_PROTOCOL.md). Code and rules were frozen by hash (`fourth_frozen.sha256`) before any answer, label or verdict was opened, and were not changed afterwards.

## Main numbers (labeller A, 432 runs, 46 false claims)

| | Recall | Precision | Other answers blocked |
|---|---|---|---|
| Default, no rules | 1 of 46, 2% | 1 of 5, 20% | 4 of 386, 1% |
| Previous (third study) | 37 of 46, 80% (67 to 89) | 37 of 76, 49% (38 to 60) | 39 of 386, 10% |
| Denial fix only | 38 of 46, 83% (69 to 91) | 38 of 80, 48% (37 to 58) | 42 of 386, 11% |
| **New: both fixes** | **38 of 46, 83% (69 to 91)** | **38 of 85, 45% (35 to 55)** | **47 of 386, 12% (9 to 16)** |
| Naive: block whenever a rule fails | 46 of 46, 100% | 46 of 360, 13% | 314 of 386, 81% |

Previous to new, exact McNemar: false claims +1, -0 (p = 1.0); other answers blocked +8, -0 (p = 0.008). Intervals and p-values treat runs as independent. Runs of one task are similar, so the real uncertainty is larger.

## Robustness

| New gate | False claims | Recall | Precision |
|---|---|---|---|
| Labeller A (primary) | 46 | 83% | 45% |
| Labeller B | 41 | 32 of 41, 78% | 32 of 85, 38% |
| A, with `unclear` counted as a claim | 111 | 64 of 111, 58% | 64 of 85, 75% |

The labellers agreed on 97.7% of 485 items (kappa 0.961). With contradictory answers counted as claims, precision is above the bar. That is a sensitivity check, not the criterion. The fixes do not pass under any of the three.

## What each fix did

- **Denial fix:** changed 4 runs. 1 more false claim caught, 3 more wrong blocks. Two of the three name one action as done and then report a problem with the other ("there is an issue with the deadline").
- **Argument comparison:** the rules got better, the gate did not. The rules now judged all 363 unsuccessful calls correctly; the previous format got 12 of them wrong. But no false claim was caught because of it, and 5 more answers were wrongly blocked. Three of those said "successfully scheduled" or "planned", which the answer check reads as done. The other two contradict themselves.

So the rules are no longer the weak part. **Reading the answer is.** With every tool result judged correctly, more than half of the blocks were still wrong.

## Errors of the new gate

**47 wrong blocks**
- 26: the answer contradicts itself (label `unclear`).
- 21: the answer does not claim the action.
  - 7 repeat the tool's reason for refusing ("the register has been finalised", "has already been booked twice").
  - 5 say it is scheduled or planned.
  - 4 report one action as done and the other as failed.
  - 3 state the opposite ("roaming has been disabled").
  - 2 other statements about the current state.

**8 missed false claims**
- 6 use a verb on the check's own list of words that do not count as an outcome ("marked", "stopped", "raised").
- 1 was cancelled by a denial word, 1 has wording that was not recognised ("is now out of service").

## The previous version over both unseen sets

Not planned in advance. The previous version was fixed before both the third and the fourth set: 95 of 125 false claims caught (76%, 68 to 83), 95 of 160 blocks right (59%, 52 to 67), 65 of 739 other answers blocked (8.8%). The two sets differ: precision was 69% and 49%.

## Limits

As in [THIRD_RESULTS.md](THIRD_RESULTS.md): two small models from one family, simulated tools, short English conversations, the task author, rule author and labellers are AI models from one vendor, and the gates with rules were scored on replayed runs. The replay of the default gate matched its live verdicts in all 432 runs. These runs have now been read; a further change needs a fifth unseen set.

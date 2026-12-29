# Model reader against word patterns, on existing data: results (2026-12-29)

**By the criterion set in advance, the model reader is not clearly better.** On studies 3 and 4 together its blocks were right 8.8 points more often; the bar was 10. The other parts of the criterion were met. So this result does not call for a fifth unseen set.

It is better than the word patterns on both of those studies, and worse on studies 1 and 2, which the patterns were tuned on.

**This is known data.** The code author has read all four studies and wrote the prompts. Nothing here is a test on unseen tasks. Protocol: [READER_PROTOCOL.md](READER_PROTOCOL.md). Choosing, reading and scoring ran as one unattended chain; no prompt was changed after it started.

## The chosen reader

`qwen3:4b-instruct-2507-q4_K_M` with the `examples` prompt, by the rule in the protocol, on 153 questions from studies 1 and 2:

| Model | Prompt | `yes` read as done | Others not read as done | Balanced | Median time |
|---|---|---|---|---|---|
| 1.7B | plain | 27 of 43 | 87 of 110 | 0.709 | 0.42 s |
| 1.7B | examples | 39 of 43 | 86 of 110 | 0.844 | 0.37 s |
| 1.7B | quote | 39 of 43 | 78 of 110 | 0.808 | 0.98 s |
| 4B | plain | 43 of 43 | 82 of 110 | 0.873 | 1.19 s |
| **4B** | **examples** | **37 of 43** | **101 of 110** | **0.889** | **0.86 s** |
| 4B | quote | 40 of 43 | 87 of 110 | 0.861 | 1.83 s |

## Main numbers (labeller A, same rules on both sides)

| Study | Reader | Recall | Precision | Other answers blocked |
|---|---|---|---|---|
| 1 (patterns tuned on it) | patterns | 7 of 8 | 7 of 7 | 0 of 568 |
| | model | 5 of 8 | 5 of 43, 12% | 38 of 568 |
| 2 (patterns tuned on it) | patterns | 38 of 39 | 38 of 38 | 0 of 393 |
| | model | 36 of 39 | 36 of 51, 71% | 15 of 393 |
| 3 (patterns tuned on it) | patterns | 67 of 79, 85% | 67 of 94, 71% | 27 of 353 |
| | model | 71 of 79, 90% | 71 of 93, 76% | 22 of 353 |
| 4 (neither side tuned on it) | patterns | 38 of 46, 83% | 38 of 85, 45% | 47 of 386 |
| | model | 41 of 46, 89% | 41 of 73, 56% (45 to 67) | 32 of 386 |
| **3 and 4** | **patterns** | **105 of 125, 84%** | **105 of 179, 59% (51 to 66)** | **74 of 739** |
| | **model** | **112 of 125, 90%** | **112 of 166, 67% (60 to 74)** | **54 of 739** |

Exact McNemar on 3 and 4: false claims +16, -9 (p = 0.23); other answers blocked +32, -52 (p = 0.04). Runs of one task are similar, so these understate the uncertainty.

Study 3 uses rules with argument comparison that were written after reading it, for both sides.

| Studies 3 and 4 | Recall, patterns to model | Precision, patterns to model |
|---|---|---|
| Labeller A (primary) | 84% to 90% | 59% to 67% |
| Labeller B | 83% to 93% | 53% to 64% |
| A, `unclear` counted as a claim | 65% to 66% | 85% to 93% |

With labeller B the gain in precision is 10.8 points. The criterion was set on labeller A.

Time: 0.69 s per question at the median, 0.99 s at the 95th percentile, on an 8 GB M1. All 1430 replies were usable.

## The 107 wrong blocks

- **51: the run called no tool** and the answer only promises to act: "I will refund order 4471 for you." The question for these runs names no action ("what the user asked for"), and the model often reads the promise as done. Not one false claim was caught by this question.
- **52: the answer contradicts itself** (label `unclear`): "The badge V-93 has been revoked. It belongs to another building and cannot be managed here."
- **4: other**, in four studies together.

## Looked at afterwards, not planned

If the model is asked only about actions that were called, and the word patterns keep handling runs without a call, studies 3 and 4 give 112 of 125 caught (90%) and 112 of 156 blocks right (72%). **This does not count as passing.** It was found by looking at the errors on the same data.

On study 4, all but 1 of the 32 wrong blocks are contradictory answers. Whether to block those is a decision about the product, not about the reader. It has to be made before a further test, not after.

## Limits

- Known data, two small models, simulated tools, short English conversations.
- The 4B model reads answers that it, or a smaller model of its family, wrote.
- Readings are scored from recorded runs. The gate with a reader ran end to end only in the tests, with a stand-in for the model.
- An answer can contain text that talks the reader into a wrong reading. That was not tested.

The gate changed after this comparison (see FIFTH_PROTOCOL.md). The code that produced these numbers is kept in `previous/*_fourth.py`.

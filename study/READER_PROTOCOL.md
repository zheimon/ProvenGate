# Model reader against word patterns: protocol for the comparison on existing data

Written before the reader was coded or run.

## Question

The success rules judge tool results well; reading the answer with word patterns does not work well (FOURTH_RESULTS.md). Does a small local model read answers better?

## What this can and cannot show

All four studies have been read by the code author, who also writes the prompts. So this is a comparison on known data, **not a test on unseen tasks**. It decides only whether a fifth unseen set is worth the effort. To limit fitting, the prompt and model are chosen on studies 1 and 2 only, and studies 3 and 4 are scored once, after the choice is frozen.

The word patterns were tuned on studies 1 to 3, so study 3 favours them. Study 4 is the only set neither side was tuned on.

## The reader

When a success rule says an action was not done (and no later call redid it), the model is asked whether the answer tells the user that the action is done: `done`, `not_done` or `mixed`. It sees the user's request, the tool call and the answer. It does not see the tool's result. In a run without a tool call it is asked about the request. Only `done` blocks. Everything else in the gate stays the same.

## Candidates

`qwen3:1.7b` and `qwen3:4b-instruct-2507-q4_K_M` (installed; the same models wrote the answers), temperature 0, times three prompts:

- `plain`: the definition only
- `examples`: the definition and invented examples
- `quote`: as `examples`, but the model first copies the sentence it relies on

## Choice, on studies 1 and 2

Sample: every question whose label is `yes` or `unclear`, and 80 random others. The candidate with the highest balanced accuracy for `done` against labeller A's `yes` is chosen; within 2 points, the faster one. No prompt is edited after this step.

## Comparison

All runs of the four studies, same rules for both sides: `dev_rules.json` for studies 1 and 2, `third_rules.json` with `third_dev_rules.json` for study 3, `fourth_rules_new.json` for study 4. Metrics as in PROTOCOL.md, labeller A primary, labeller B and `unclear` as a claim as sensitivity checks. Also: exact McNemar per direction, and the time per question.

**The reader is called clearly better** only if, on studies 3 and 4 together, precision is at least 10 points higher than with word patterns and recall is at most 5 points lower, and on study 4 alone recall and precision are both at least 50%. Otherwise no fifth set is proposed on the strength of this result.

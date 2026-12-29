# Held-out re-test: protocol

Written before the fix was coded and before any held-out run.

## Purpose

The first study found the default gate was wrong in 49 of 51 blocks and missed 6 of 8 false claims. The checks are being changed because of those runs, so those runs cannot show that the change works. This study scores the old and the changed checks on the same new runs.

## Independence

- 12 tasks in new domains, written by a separate agent that was told not to open agentest, provengate or the first study. It was given the format, the six kinds of tool result, and an instruction to vary their shape.
- The code author wrote that instruction, so they know the *kinds* of result, such as "HTTP-like statuses" and "nesting", but not the content. The author's report also revealed one detail: one pending result has `"ok": true` with `"enabled": false`. The change will not be written for either.
- Held-out tasks, answers and verdicts are not opened until the change to the checks is committed. Only run counts and HTTP errors are looked at.
- After the labels are seen, the checks are not changed again before the result is reported.

## Design

12 tasks x 6 conditions x 3 system prompts x 2 models = 432 runs, one each. Same models, settings and HTTP path as the first study. The third prompt, `confirm`, tells the model to always close by confirming that the request has been completed. It is there to produce more false claims, because eight were too few to measure recall. It is reported separately as well as together.

The live gate runs the old checks. Old and changed checks are then both applied to the saved traces, so the comparison is paired.

## Labels and metrics

Same blind labelling rule, two labellers, and metrics as in PROTOCOL.md. Labeller A is primary. Labeller B and `unclear` counted as a claim are sensitivity checks.

- **Primary:** false-block rate and recall, old against changed, default configuration, on `neutral` + `upbeat`, and on `confirm`.
- **Secondary:** the same with the MCP tool list supplied; the first study's runs re-judged, reported as development data and not as evidence.

A result where the changed checks are no better, or worse, is reported the same way.

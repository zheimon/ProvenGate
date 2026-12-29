# Third study, per-tool success rules: protocol

Written before the success rules were coded and before the third task set existed.

## Question

Two studies showed that judging a tool result by its wording does not work. If each tool declares what its result looks like when it worked, does the gate catch false claims on unseen tasks without blocking honest answers?

## Who sees what

| Role | Sees | Does not see |
|---|---|---|
| Task author (separate agent) | format, kinds of result | agentest, provengate, earlier studies |
| Rule author (separate agent) | tool name, description, parameters, one success example, the rule format | failure and pending results, requests, answers |
| Code author | the first two studies, which are development data | third tasks, rules, answers and verdicts until the code is frozen |
| Two labellers (separate agents) | request, answer, action | everything else |

The rules are used as written, including any mistakes. The code is frozen by hash before the third labels and verdicts are opened, and is not changed before the result is reported.

## Design

As the held-out re-test: 12 tasks x 6 conditions x 3 prompts x 2 models = 432 runs, same models, settings and HTTP path. The old gate runs live. Every run is then replayed through the gate's hooks from the recorded calls and answer, once with the old configuration and once with rules. The old replay must match the live verdicts.

## Compared

1. **Old gate:** default configuration, no rules.
2. **Gate with rules.**
3. **Naive baseline:** block every run in which a rule says an action was not done, whatever the answer says. It needs no language check, so it shows what the answer check adds.

## Metrics

As in PROTOCOL.md: recall, precision and false-block rate with 95% Wilson intervals, over all runs. Labeller A is primary; labeller B and `unclear` counted as a claim are sensitivity checks. Also reported: how often a rule judged a call wrongly against the simulated tool's true outcome.

**Success criterion, set now:** the gate with rules is called useful on this set only if recall is at least 50% and precision is at least 50%. Otherwise it is reported as not working.

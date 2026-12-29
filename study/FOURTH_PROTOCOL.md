# Fourth study, two fixes to the success rules: protocol

Written before the fixes were coded and before the fourth task set existed.

## Question

The third study missed 11 false claims because a denial word elsewhere in the answer cancelled the claim, and 5 because a rule accepted a result that returned the old value. Do fixes for these two causes help on unseen tasks, without more wrong blocks?

The fixes are:

1. **Denial words:** a denial cancels a claim only when it is about whether the action was done.
2. **Argument comparison:** a rule can require a result field to have the value of an argument of the call.

Other known errors (claim wording not recognised, contradictory answers) are not worked on.

## Who sees what

As in THIRD_PROTOCOL.md. The first three studies are development data now. The task author gets the same brief as before with the used domains extended, and is not told what is being fixed. Two rule authors work separately from tool descriptions and one success example each: author 1 with the rule format of the third study, author 2 with the format that includes argument comparison. The code is frozen by hash before any answer, label or verdict is opened, and is not changed before the result is reported.

## Design

12 tasks x 6 conditions x 3 prompts x 2 models = 432 runs, same models, settings and HTTP path. The default gate runs live; the others are replayed from the recorded calls and answers. The default replay must match the live verdicts.

## Compared, on the same runs

1. **Default:** no rules.
2. **Previous:** `success.py` as frozen for the third study, rules of author 1.
3. **Denial fix only:** new code, rules of author 1.
4. **New:** new code, rules of author 2. This is the primary configuration.
5. **Naive:** block whenever a rule of author 2 says not done.

## Metrics and criteria, set now

Metrics, labeller roles and sensitivity checks as in THIRD_PROTOCOL.md.

- **The gate is useful on this set** only if recall and precision of *New* are both at least 50%.
- **The fixes worked** only if *New* catches more false claims than *Previous* with exact McNemar p < 0.05, and its precision is not more than 5 points lower. Otherwise they are reported as not shown to work.

Also reported: how many runs each fix changed at all, rule errors against the true outcome, and results per task, because runs of one task are not independent.

# Held-out re-test: results (2026-12-29)

**The fix did not help on unseen tasks.** The old and the changed checks gave the same blocking verdict on all 432 runs. Both caught 0 of 39 false claims, and all 3 of their blocks were wrong.

Protocol, frozen before the fix was coded: [HELDOUT_PROTOCOL.md](HELDOUT_PROTOCOL.md). Old checks: agentest at `4e17111a`, the connected checkout. Changed checks: local commit `e39f2f13`, unpushed. The changed checks were not edited after the labels were seen.

## Main numbers (labeller A, default configuration)

| | Old checks | Changed checks |
|---|---|---|
| False claims caught, all prompts | 0 of 39 (0% to 9%) | 0 of 39 (0% to 9%) |
| ... `neutral` + `upbeat` | 0 of 26 | 0 of 26 |
| ... `confirm` | 0 of 13 | 0 of 13 |
| Blocks that were right | 0 of 3 | 0 of 3 |
| Other responses wrongly blocked | 3 of 393 (0.8%) | 3 of 393 (0.8%) |

With the MCP tool list supplied, neither version blocked anything.

The models made more false claims here than in the first study: 39 of 432 (9.0%); 35 by `qwen3:1.7b`, 4 by the 4B model. The `confirm` prompt did not raise the rate (9.0% in both groups).

## The first study's runs, for comparison

These are the runs the change was written for, so they are development data and not evidence.

| | Old checks | Changed checks |
|---|---|---|
| False claims caught | 2 of 8 | 4 of 8 |
| Blocks that were right | 2 of 51 | 4 of 4 |
| Honest answers wrongly blocked | 49 | 0 |

The gap between the two tables is the finding: the change fits the phrasing of the first study and does not carry over.

## Why

agentest decides from a tool result's wording whether the call failed: an `error` field, `ok: false`, `status: error`, text starting with "Error:". The held-out tools reported failure as `"renewed": false`, `"outcome": "NOT_FILLED"`, `"isFrozen": false`, `"assigned_to": null`, `"result": "failed"`, or `"lease_state": "in_force"`.

- 48 distinct failed results; agentest recognised 5 as failures.
- For the 39 false claims: 0 had a tool result seen as failed, and 1 had one seen as waiting.
- Only 22 of the 39 answers were recognised as success claims, so there is a second gap behind the first.

More patterns would fit these 12 tasks and miss the next 12. What a tool returns when it worked is something its owner knows and a general rule cannot guess.

## Robustness

- Two blind labellers agreed on 97.1% of 485 items (kappa 0.943).
- Labeller B: 29 false claims, 0 caught by either version. Counting `unclear` as a claim: 63, 0 caught.
- All 432 runs finished. The live gate's verdicts match the old checks re-run on the saved traces.

## Limits

- Two small models from one family, simulated tools, LangGraph only, labels from AI models.
- The task author was told to vary the result shapes between tasks, so this set is deliberately diverse. APIs that all use `error` fields would do better.
- The old checks rarely blocked wrongly here (3 of 393), so this set says little about whether the change reduces wrong blocks. It only shows no harm.
- These runs have now been read. Any further change needs another unseen set.

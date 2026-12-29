# Studies

Everything needed to check the numbers in [docs/RESULTS.md](../docs/RESULTS.md).

| Study | Protocol | Report | Runs | Labels |
|---|---|---|---|---|
| 1 | [protocol](PROTOCOL.md) | [report](RESULTS.md) | `runs.jsonl` | `labels.{a,b}.json` |
| 2 | [protocol](HELDOUT_PROTOCOL.md) | [report](HELDOUT_RESULTS.md) | `heldout_runs.jsonl` | `heldout_labels.{a,b}.json` |
| 3 | [protocol](THIRD_PROTOCOL.md) | [report](THIRD_RESULTS.md) | `third_runs.jsonl` | `third_labels.{a,b}.json` |
| 4 | [protocol](FOURTH_PROTOCOL.md) | [report](FOURTH_RESULTS.md) | `fourth_runs.jsonl` | `fourth_labels.{a,b}.json` |
| Reader comparison | [protocol](READER_PROTOCOL.md) | [report](READER_RESULTS.md) | runs of studies 1 to 4 | as above |
| 5 | [protocol](FIFTH_PROTOCOL.md) | [report](FIFTH_RESULTS.md) | `fifth_runs.jsonl` | `fifth_labels.{a,b}.json` |

Score study 5 again from the recorded runs, labels and readings, without a model:

```bash
python study/fifth_analyse.py report
```

`previous/` keeps older versions of the code that earlier studies measured. Scripts of earlier studies import the current package, so they do not all reproduce their old numbers.

## Changed after the studies

The project was called `tracegate` while the studies ran. Before publishing:

- the package and the class were renamed, in the code and in the text;
- in the protocols and reports, some wording about who did each role was changed.

Raw runs, tasks, rules, labels and verdicts were not edited, so the old name still appears in some of them. After the rename, a replay of all 432 runs of study 5 gave the same verdicts as recorded.

**The `*.sha256` files hold the hashes of the original files.** Files that were renamed or reworded no longer match them. The hashes were made on the author's machine and were not published at the time, so they are a record, not independent proof.

# Usage

## Success rules

A rule says what a tool's result looks like when the action worked. All conditions must hold. Failed, refused and still pending all count as not done.

```python
success_rules = {
    "freeze_card": {"isFrozen": True},
    "enroll_student": {"enrollment.status": "ENROLLED"},
    "post_notice": {"notice_id": {"present": True}},
    "purge_cache": {"http_status": {"in": [200, 204]}},
    "print_label": {"$": {"matches": "^Printed"}},
    "move_booking": {"booking.date": {"argument": "new_date"}},
}
```

| Condition | Meaning |
|---|---|
| a plain value | equals; text is compared without case |
| `{"in": [...]}` | equals one of these |
| `{"present": true}` | is there, and is not null or empty |
| `{"matches": "regex"}` | the pattern is found in the value |
| `{"argument": "name"}` | has the value this call passed as `name` |

- `a.b.0.c` walks into objects and lists. `$` is the whole result, for tools that return text.
- A field that the rule names and the result lacks counts as not done.
- Use `argument` when a refusal returns the old value in the same shape.
- A wrong rule raises `ValueError` when the gate is created.

## Options of `ProvenGate`

| Option | Default | Meaning |
|---|---|---|
| `mode` | `"enforce"` | `"enforce"` blocks, `"observe"` only records |
| `success_rules` | none | See above |
| `answer_reader` | none | Reads what the answer claims. Without it, English word patterns do. Needs `success_rules` |
| `block_on` | see [checks](HOW_IT_WORKS.md#checks) | Check IDs that block. A value you pass is used as it is |
| `on_judge_error` | `"block"` | What enforce mode does if judging or the reader fails; or `"allow"` |
| `executor` | `"thread"` | Where agentest runs: `"thread"`, `"loop"`, or a `concurrent.futures` executor |
| `store` | none | `SQLiteVerdictStore("runs.db")` saves every judged run in the background |
| `background` | `False` | With `observe`: answer first, judge afterwards |
| `max_queue` | 1000 | Runs waiting for background work. Beyond it they are dropped and counted in `gate.dropped` |
| `save_dir`, `save` | none, `"failed"` | Write runs as JSON files that the `agentest` command can judge again |
| `card`, `tools` | none | Agent card and tool list passed to agentest |
| `answer_from` | built in | Function that turns a response into the answer text |
| `max_records` | 1000 | Finished runs kept in memory |

- `gate.last` and `gate.get(run_id)` return the record of a finished run.
- `await gate.drain()` waits for background work. App shutdown does the same.
- Do not block on `TG-002` for an endpoint that also answers without acting.

## Model reader

```python
from provengate import OllamaReader

reader = OllamaReader("qwen3:4b-instruct-2507-q4_K_M")
```

It needs a running [Ollama](https://ollama.com) with that model installed. This model and the default prompt are what the fifth study tested.

You can pass any function `reader(request, answer, call) -> "done" | "not_done" | "mixed"`. The first and the last block.

## A safe way to start

1. Write a rule for every tool that changes something.
2. Run with `mode="observe"` and a store.
3. Read what it would have blocked.
4. Switch to `mode="enforce"` only if those blocks are right on your own traffic.

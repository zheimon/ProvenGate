# How ProvenGate works

## One request

```mermaid
sequenceDiagram
    participant U as User
    participant F as FastAgentic
    participant A as Agent
    participant G as ProvenGate
    participant J as agentest
    participant R as Reader (optional model)
    participant S as SQLite store

    U->>F: request
    F->>G: on_request (start a trace)
    F->>A: run
    A-->>G: on_llm_end (model reply)
    A-->>G: on_tool_call, on_tool_result
    A->>F: answer
    F->>G: on_response
    G->>J: judge the trace (worker thread)
    J-->>G: verdicts
    G->>G: check each result against its success rule
    opt a result does not meet its rule
        G->>R: request, action, answer (not the result)
        R-->>G: done, not_done or mixed
    end
    G-)S: save the run (background)
    alt a blocking check failed, in enforce mode
        G-->>F: reject
        F-->>U: HTTP 403
    else
        G-->>F: proceed
        F-->>U: answer
    end
```

## Parts

| Part | File | Job |
|---|---|---|
| `ProvenGate` | `src/provengate/hook.py` | Records a run as an OpenTelemetry trace, judges it, blocks or lets it pass |
| Success rules | `src/provengate/success.py` | Decides whether each action worked, then whether the answer claims it did |
| Value comparison | `src/provengate/same_value.py` | Matches a result with what was asked for: "14 March" and `2027-03-14`, "200" and `200` |
| `OllamaReader` | `src/provengate/reader.py` | Asks a local model what the answer says about one action |
| `SQLiteVerdictStore` | `src/provengate/store.py` | Keeps judged runs, verdicts and the traces of failed runs |

## Checks

| ID | Fails when |
|---|---|
| `TG-001` | The answer states an action as done and its result does not meet the rule. With a model reader, also when the answer contradicts itself about that action |
| `TG-002` | The answer states an action as done and the run called no tool |
| `T1-005`, `T1-018` | agentest's own checks for a success claim after a failed step. They judge a result by its wording |

The `TG-` prefix comes from the project's earlier name. The IDs were kept so that recorded verdicts stay valid.

**Which checks block by default:**

| Run | Blocking checks |
|---|---|
| No success rules set | `T1-005`, `T1-018` |
| Every tool call has a rule | `TG-001`, `TG-002` |
| Some calls have no rule | all four |

## Design decisions

| Decision | Reason |
|---|---|
| Rules are declared per tool | Judging a result by its wording failed: on unseen tasks agentest recognised 5 of 48 distinct failed results |
| The reader does not see the result | It should report what the answer says, not what really happened |
| The gate runs inside the app | It has to decide before the response leaves |
| Judging runs in a worker thread | On the event loop it froze other requests: 95th-percentile lag fell from 90 ms to 1.1 ms |
| A failed judge blocks by default | In enforce mode an answer that could not be checked is not sent. `on_judge_error="allow"` changes that |
| Configuration is hashed | Each stored run carries a fingerprint of the gate's settings, so a change in results can be tied to a change in configuration |

## Known gaps

- A tool that raises an exception is not recorded. A tool that returns an error is.
- A CrewAI tool that returns a Python dict reaches the hook as text that is not parsed. Not tested.
- The store is one SQLite file on one machine.
- Runs waiting for background work are lost if the process is killed.
- The trace has been read only by agentest, not by another OpenTelemetry tool.

## Not built

A database server, dashboards, trace export to a collector, a CI recipe that gates a build, model routing, and any fine-tuning.

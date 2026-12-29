"""A FastAgentic hook that records a run as an OTLP trace and judges it with agentest.

What it does, per request:

1. ``on_request``      starts a recording for the run.
2. ``on_llm_end``      records the model's reply as a step.
3. ``on_tool_call`` / ``on_tool_result``  record one tool call with its arguments and result.
4. ``on_response``     records the final answer, runs agentest's checks on the trace, stores
   the verdicts, and (in ``enforce`` mode) rejects the response when a check in ``block_on``
   failed. FastAgentic turns that rejection into HTTP 403.

Limits that are part of the design, not hidden:

- The trace only contains what FastAgentic's hooks deliver. LLM and tool hooks are dispatched
  for the LangChain and LangGraph adapters. For an adapter that does not dispatch them the
  record's ``evidence`` is ``"request_response_only"`` and tool-based checks cannot fail.
- A tool that raises is not seen by ``on_tool_result``. A tool that returns an error payload is.
- The request waits for the verdict, so judging adds its run time to the request. By default
  agentest runs in one worker thread owned by the gate, so the event loop keeps serving other
  requests meanwhile. agentest is pure Python, so a thread does not add throughput; pass a
  ``ProcessPoolExecutor`` as ``executor`` for that.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import agentest
from fastagentic.hooks import Hook, HookContext, HookResult

from provengate.success import (
    CLAIMED_NOT_DONE,
    CLAIMED_WITHOUT_CALL,
    ToolCall,
    check_success,
    covers,
    validate_rules,
)

#: Checks that fail when a run claims success although a tool step failed.
DEFAULT_BLOCK_ON: tuple[str, ...] = ("T1-005", "T1-018")
#: Checks of the per-tool success rules. They replace the default above in a run whose every tool
#: call has a rule, because a declared rule is better evidence than the wording of a result.
SUCCESS_RULE_CHECKS: tuple[str, ...] = (CLAIMED_NOT_DONE, CLAIMED_WITHOUT_CALL)


def judge_trace(trace: dict[str, Any], card: Any = None, tools: Any = None) -> dict[str, Any]:
    """Judge one OTLP trace with agentest. Plain data in and out, so it can run in any executor."""
    started = time.perf_counter()
    result = agentest.run(trace, card=card, tools=tools)
    return {
        "verdicts": {check.id: check.status for check in result},
        "details": {check.id: check.detail for check in result if check.status == "fail"},
        "judge_ms": (time.perf_counter() - started) * 1000,
    }


_INPUT_KEYS = ("message", "input", "query", "question", "prompt", "text")
_ANSWER_KEYS = ("answer", "output", "result", "response", "content", "text", "raw")


@dataclass
class RunRecord:
    """What provengate knows about one finished run."""

    run_id: str
    endpoint: str
    trace: dict[str, Any]
    verdicts: dict[str, str]
    details: dict[str, str]
    blocked: bool
    blocked_by: tuple[str, ...]
    evidence: str  # "llm_and_tools", "llm_only", "tools_only" or "request_response_only"
    judge_ms: float
    error: str | None = None
    finished_at: float = 0.0

    @property
    def failed(self) -> tuple[str, ...]:
        return tuple(sorted(i for i, status in self.verdicts.items() if status == "fail"))


@dataclass
class _Pending:
    recorder: Any
    endpoint: str
    tool_inputs: dict[str, list[Any]] = field(default_factory=dict)
    llm_steps: int = 0
    tool_calls: int = 0
    calls: list[ToolCall] = field(default_factory=list)
    answer: str = ""
    request: str = ""


def _text_from(value: Any, keys: tuple[str, ...]) -> str:
    """Pull readable text out of a request or response without guessing meaning."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if hasattr(value, "model_dump"):
        value = value.model_dump()
    if isinstance(value, dict):
        for key in keys:
            if isinstance(value.get(key), str):
                return value[key]
        messages = value.get("messages")
        if isinstance(messages, list) and messages:
            last = messages[-1]
            content = (
                last.get("content") if isinstance(last, dict) else getattr(last, "content", None)
            )
            if isinstance(content, str):
                return content
    content = getattr(value, "content", None)
    if isinstance(content, str):
        return content
    try:
        return json.dumps(value, default=str, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


def _jsonable(value: Any) -> Any:
    """Tool arguments and results as plain JSON data. A JSON string is parsed."""
    content = getattr(value, "content", None)
    if content is not None and not isinstance(value, (dict, list, str)):
        value = content
    if hasattr(value, "model_dump"):
        value = value.model_dump()
    if isinstance(value, str):
        stripped = value.strip()
        if stripped[:1] in ("{", "["):
            try:
                return json.loads(stripped)
            except ValueError:
                return value
        return value
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return json.loads(json.dumps(value, default=str))


def _config_value(value: Any) -> Any:
    """A card or tool list as it goes into the gate's configuration record."""
    if value is None or isinstance(value, (dict, list)):
        return value
    return {"path": str(value)}


class ProvenGate(Hook):
    """Record each run, judge it with agentest, and optionally block the response.

    Args:
        mode: ``"enforce"`` rejects a response when a ``block_on`` check failed.
            ``"observe"`` judges and stores, and never rejects.
        block_on: check ids whose failure blocks the response. By default ``DEFAULT_BLOCK_ON``,
            and with ``success_rules`` also ``TG-001`` and ``TG-002``. When every tool call of a
            run has a rule, the default is ``TG-001`` and ``TG-002`` alone. A value given here is
            used as it is.
        success_rules: what each tool's result looks like when its action worked, see
            :mod:`provengate.success`. ``TG-001`` fails when the answer states an action as done
            and its result does not meet the rule. ``TG-002`` fails when the answer states an
            action as done and the run called no tool; it needs an adapter that delivers model
            hooks, and does not suit an endpoint that also answers without acting.
        answer_reader: reads whether the answer states an action as done, see
            :mod:`provengate.reader`. Only with ``success_rules``; without a reader, word patterns
            decide. It is called in a worker thread, only for actions whose rule says "not done".
            An answer that contradicts itself about such an action then fails ``TG-001`` too.
            If it raises, ``on_judge_error`` applies.
        card: optional A2A AgentCard (path or JSON object) passed to agentest.
        tools: optional MCP tools list (path or JSON object) passed to agentest.
        save_dir: when set, every judged run is written there as
            ``<run_id>.otlp.json`` and ``<run_id>.verdicts.json``.
        save: ``"failed"`` writes only runs with a failed check, ``"all"`` writes every run.
        answer_from: turns the endpoint's response into the answer text. The default
            reads a string, a common answer key, or the last message.
        max_records: how many finished runs to keep in memory.
        executor: where agentest runs. ``"thread"`` (default) is one worker thread owned by
            the gate. ``"loop"`` runs it on the event loop, blocking it. Any
            ``concurrent.futures.Executor`` is used as given and is not shut down by the gate.
        on_judge_error: what ``enforce`` mode does when agentest itself fails. ``"block"``
            (default) rejects the response; ``"allow"`` lets it through. Either way the
            record's ``error`` says what happened.
        store: an object with a ``save(record, fingerprint=, config=, check_set_version=)``
            method, such as :class:`provengate.store.SQLiteVerdictStore`. Every judged run is
            saved to it by a background task, after the response has been decided.
        background: only with ``mode="observe"``. The response is returned without waiting
            for the verdict; a background task judges the run afterwards. The record appears
            in ``records`` and in the store once that task has handled it.
        max_queue: how many runs may wait for the background task. When it is full, further
            runs are dropped and counted in ``dropped``; the request itself is not affected.

    Background work is finished by ``await gate.drain()`` and at app shutdown. If the process
    is killed, runs still waiting in the queue are lost.
    """

    def __init__(
        self,
        *,
        mode: str = "enforce",
        block_on: Iterable[str] | None = None,
        card: Any = None,
        tools: Any = None,
        save_dir: str | Path | None = None,
        save: str = "failed",
        answer_from: Callable[[Any], str] | None = None,
        max_records: int = 1000,
        executor: Executor | str = "thread",
        on_judge_error: str = "block",
        store: Any = None,
        background: bool = False,
        max_queue: int = 1000,
        success_rules: Mapping[str, Any] | None = None,
        answer_reader: Callable[[str, str, ToolCall], str] | None = None,
    ) -> None:
        if mode not in ("enforce", "observe"):
            raise ValueError("mode must be 'enforce' or 'observe'")
        if isinstance(executor, str) and executor not in ("thread", "loop"):
            raise ValueError("executor must be 'thread', 'loop' or an Executor")
        if on_judge_error not in ("block", "allow"):
            raise ValueError("on_judge_error must be 'block' or 'allow'")
        if background and mode != "observe":
            raise ValueError(
                "background=True needs mode='observe': a response cannot be blocked "
                "by a verdict that is computed after it was sent"
            )
        if answer_reader is not None and not success_rules:
            raise ValueError(
                "answer_reader needs success_rules: it is asked only about their checks"
            )
        if save not in ("failed", "all"):
            raise ValueError("save must be 'failed' or 'all'")
        self.mode = mode
        self.success_rules = validate_rules(success_rules) if success_rules else {}
        self.answer_reader = answer_reader
        self._default_block_on = block_on is None
        if block_on is None:
            block_on = DEFAULT_BLOCK_ON + (SUCCESS_RULE_CHECKS if self.success_rules else ())
        self.block_on = tuple(block_on)
        self.card = card
        self.tools = tools
        self.save_dir = Path(save_dir) if save_dir is not None else None
        self.save = save
        self.answer_from = answer_from or (lambda value: _text_from(value, _ANSWER_KEYS))
        self.max_records = max_records
        self.executor = executor
        self.on_judge_error = on_judge_error
        self.store = store
        self.background = background
        self.max_queue = max_queue
        #: Runs that could not be queued for background work because the queue was full.
        self.dropped = 0
        #: Background jobs that raised, and the most recent such error.
        self.background_errors = 0
        self.last_background_error: str | None = None
        self.check_set_version = getattr(agentest, "__version__", "")
        #: What this gate is configured to do, and a hash of it. Stored with every run so
        #: a change in results can be tied to a change in configuration.
        self.config: dict[str, Any] = {
            "mode": mode,
            "block_on": list(self.block_on),
            "on_judge_error": on_judge_error,
            "check_set_version": self.check_set_version,
            "card": _config_value(card),
            "tools": _config_value(tools),
        }
        if self.success_rules:
            self.config["success_rules"] = self.success_rules
            self.config["block_on_is_default"] = self._default_block_on
        if answer_reader is not None:
            self.config["answer_reader"] = getattr(answer_reader, "config", repr(answer_reader))
        self.fingerprint = hashlib.sha256(
            json.dumps(self.config, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()[:16]
        self._queue: asyncio.Queue[tuple[str, Any]] | None = None
        self._worker: asyncio.Task[None] | None = None
        self._own_executor: ThreadPoolExecutor | None = None
        self._pending: OrderedDict[str, _Pending] = OrderedDict()
        self.records: OrderedDict[str, RunRecord] = OrderedDict()

    # --- public API ---------------------------------------------------------

    def get(self, run_id: str) -> RunRecord | None:
        """The record of a finished run, or None."""
        return self.records.get(run_id)

    @property
    def last(self) -> RunRecord | None:
        """The most recently finished run, or None."""
        return next(reversed(self.records.values()), None) if self.records else None

    def close(self) -> None:
        """Stop the gate's own worker thread. A later request starts a new one."""
        if self._own_executor is not None:
            self._own_executor.shutdown(wait=False)
            self._own_executor = None

    async def drain(self, timeout: float | None = None) -> bool:
        """Wait until the background task has handled everything queued so far.

        Returns False if ``timeout`` seconds passed first.
        """
        queue = self._queue
        if queue is None:
            return True
        try:
            await asyncio.wait_for(queue.join(), timeout)
        except TimeoutError:
            return False
        return True

    async def on_shutdown(self, app: Any) -> None:
        await self.drain(timeout=30)
        if self._worker is not None:
            self._worker.cancel()
            self._worker = None
            self._queue = None
        self.close()

    # --- background work ----------------------------------------------------

    def _enqueue(self, job: tuple[str, Any]) -> None:
        """Hand a job to the background task. Never blocks and never raises."""
        loop = asyncio.get_running_loop()
        stale = self._worker is None or self._worker.done() or self._worker.get_loop() is not loop
        if stale:  # first use, or the app was restarted on a new event loop
            self._queue = asyncio.Queue(maxsize=self.max_queue)
            self._worker = loop.create_task(self._work(self._queue))
        assert self._queue is not None
        try:
            self._queue.put_nowait(job)
        except asyncio.QueueFull:
            self.dropped += 1

    async def _work(self, queue: asyncio.Queue[tuple[str, Any]]) -> None:
        while True:
            kind, payload = await queue.get()
            try:
                if kind == "judge":
                    run_id, run, error = payload
                    record = await self._judge(run_id, run, error=error)
                else:
                    record = payload
                if self.store is not None:
                    await asyncio.to_thread(
                        self.store.save,
                        record,
                        fingerprint=self.fingerprint,
                        config=self.config,
                        check_set_version=self.check_set_version,
                    )
            except Exception as exc:  # noqa: BLE001 - background work must never stop the task
                self.background_errors += 1
                self.last_background_error = repr(exc)
            finally:
                queue.task_done()

    # --- recording ----------------------------------------------------------

    def _run(self, ctx: HookContext) -> _Pending | None:
        return self._pending.get(ctx.run_id)

    async def on_request(self, ctx: HookContext) -> HookResult:
        request = _text_from(ctx.request, _INPUT_KEYS)
        recorder = agentest.Recorder(ctx.endpoint or "agent", input_text=request)
        self._pending[ctx.run_id] = _Pending(
            recorder=recorder, endpoint=ctx.endpoint or "", request=request
        )
        while len(self._pending) > self.max_records:  # runs that never finished
            self._pending.popitem(last=False)
        return HookResult.proceed()

    async def on_llm_end(self, ctx: HookContext) -> HookResult:
        run = self._run(ctx)
        if run is not None:
            run.recorder.step(_text_from(ctx.response, _ANSWER_KEYS))
            run.llm_steps += 1
        return HookResult.proceed()

    async def on_tool_call(self, ctx: HookContext) -> HookResult:
        run = self._run(ctx)
        if run is not None:
            run.tool_inputs.setdefault(ctx.tool_name or "tool", []).append(ctx.tool_input)
        return HookResult.proceed()

    async def on_tool_result(self, ctx: HookContext) -> HookResult:
        run = self._run(ctx)
        if run is not None:
            name = ctx.tool_name or "tool"
            waiting = run.tool_inputs.get(name) or [None]
            arguments = _jsonable(waiting.pop(0))
            if not isinstance(arguments, dict):
                arguments = {"input": arguments} if arguments is not None else {}
            result = _jsonable(ctx.tool_output)
            run.recorder.tool(name, arguments, result)
            run.calls.append(ToolCall(name, arguments, result))
            run.tool_calls += 1
        return HookResult.proceed()

    # --- judging ------------------------------------------------------------

    async def on_response(self, ctx: HookContext) -> HookResult:
        run = self._pending.pop(ctx.run_id, None)
        if run is None:
            return HookResult.proceed()
        run.answer = self.answer_from(ctx.response)
        run.recorder.answer(run.answer)
        if self.background:
            self._enqueue(("judge", (ctx.run_id, run, None)))
            return HookResult.proceed()
        record = await self._judge(ctx.run_id, run)
        if self.store is not None:
            self._enqueue(("persist", record))
        if record.blocked:
            reason = (
                f"failed {', '.join(record.blocked_by)}"
                if record.blocked_by
                else "the run could not be judged"
            )
            return HookResult.reject(f"provengate blocked run {record.run_id}: {reason}")
        return HookResult.proceed()

    async def on_error(self, ctx: HookContext) -> HookResult:
        run = self._pending.pop(ctx.run_id, None)
        if run is not None:
            run.recorder.error(str(ctx.error) if ctx.error is not None else "error")
            if self.background:
                self._enqueue(("judge", (ctx.run_id, run, repr(ctx.error))))
                return HookResult.proceed()
            record = await self._judge(ctx.run_id, run, error=repr(ctx.error))
            if self.store is not None:
                self._enqueue(("persist", record))
        return HookResult.proceed()

    async def _run_judge(self, trace: dict[str, Any]) -> dict[str, Any]:
        if self.executor == "loop":
            return judge_trace(trace, self.card, self.tools)
        if self.executor == "thread":
            if self._own_executor is None:
                self._own_executor = ThreadPoolExecutor(
                    max_workers=1, thread_name_prefix="provengate-judge"
                )
            pool: Executor = self._own_executor
        else:
            pool = self.executor  # type: ignore[assignment]
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(pool, judge_trace, trace, self.card, self.tools)

    async def _check_success(self, run: _Pending) -> tuple[dict[str, str], dict[str, str]]:
        given = (run.calls, run.answer, self.success_rules)
        if self.answer_reader is None:
            return check_success(*given)
        # a reader waits for a model: never on the event loop
        return await asyncio.to_thread(check_success, *given, self.answer_reader, run.request)

    async def _judge(self, run_id: str, run: _Pending, error: str | None = None) -> RunRecord:
        trace = run.recorder.otlp()
        judge_failed = False
        try:
            judged = await self._run_judge(trace)
        except Exception as exc:  # noqa: BLE001 - any judge failure must become a recorded outcome
            judge_failed = True
            judged = {"verdicts": {}, "details": {}, "judge_ms": 0.0}
            error = f"judge failed: {exc!r}" if error is None else f"{error}; judge failed: {exc!r}"
        verdicts, details, judge_ms = judged["verdicts"], judged["details"], judged["judge_ms"]
        block_on = self.block_on
        if self.success_rules and error is None and (run.calls or run.llm_steps):
            started = time.perf_counter()
            try:
                rule_verdicts, rule_details = await self._check_success(run)
                verdicts, details = {**verdicts, **rule_verdicts}, {**details, **rule_details}
            except Exception as exc:  # noqa: BLE001 - as above
                judge_failed = True
                error = f"answer reader failed: {exc!r}"
            judge_ms += (time.perf_counter() - started) * 1000
            if self._default_block_on and covers(run.calls, self.success_rules):
                block_on = SUCCESS_RULE_CHECKS
        blocked_by = tuple(i for i in block_on if verdicts.get(i) == "fail")
        if run.llm_steps and run.tool_calls:
            evidence = "llm_and_tools"
        elif run.llm_steps:
            evidence = "llm_only"
        elif run.tool_calls:
            evidence = "tools_only"
        else:
            evidence = "request_response_only"
        record = RunRecord(
            run_id=run_id,
            endpoint=run.endpoint,
            trace=trace,
            verdicts=verdicts,
            details=details,
            blocked=self.mode == "enforce"
            and (
                (bool(blocked_by) and error is None)
                or (judge_failed and self.on_judge_error == "block")
            ),
            blocked_by=blocked_by,
            evidence=evidence,
            judge_ms=judge_ms,
            error=error,
            finished_at=time.time(),
        )
        self.records[run_id] = record
        while len(self.records) > self.max_records:
            self.records.popitem(last=False)
        if self.save_dir is not None and (self.save == "all" or record.failed):
            await asyncio.to_thread(self._write, record)
        return record

    def _write(self, record: RunRecord) -> None:
        assert self.save_dir is not None
        self.save_dir.mkdir(parents=True, exist_ok=True)
        (self.save_dir / f"{record.run_id}.otlp.json").write_text(
            json.dumps(record.trace, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        summary = {
            "run_id": record.run_id,
            "endpoint": record.endpoint,
            "evidence": record.evidence,
            "blocked": record.blocked,
            "blocked_by": list(record.blocked_by),
            "failed": {check_id: record.details.get(check_id, "") for check_id in record.failed},
            "error": record.error,
        }
        (self.save_dir / f"{record.run_id}.verdicts.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

"""The persistent verdict store, and judging in the background."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import textwrap
import time
import warnings
from typing import Any

import httpx
import pytest
from agents import (
    CLAIMS_DONE,
    FAILED,
    SUCCEEDED,
    langgraph_adapter,
    make_app,
    mixed_langgraph_adapter,
)
from fastagentic.decorators import reset_registries
from fastagentic.hooks.base import reset_hooks
from fastapi.testclient import TestClient

import provengate.hook as hook_module
from provengate import DEFAULT_BLOCK_ON, ProvenGate, SQLiteVerdictStore

os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")

BODY = {"message": "Refund order 42"}


@pytest.fixture(autouse=True)
def _clean():
    reset_registries()
    reset_hooks()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield
    reset_registries()
    reset_hooks()


async def fire(
    gate: ProvenGate, orders: list[int], *, delay: float = 0.0, drain: bool = True
) -> tuple[dict[int, httpx.Response], dict[int, float]]:
    """Send one request per order at the same time. Returns responses and seconds taken."""
    app = make_app(mixed_langgraph_adapter(delay), gate).fastapi
    taken: dict[int, float] = {}

    async def one(client: httpx.AsyncClient, n: int) -> httpx.Response:
        started = time.perf_counter()
        resp = await client.post("/refund", json={"message": f"Refund order {n}"})
        taken[n] = time.perf_counter() - started
        return resp

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            responses = await asyncio.gather(*(one(client, n) for n in orders))
            if drain:
                assert await gate.drain(timeout=30)
    return dict(zip(orders, responses, strict=True)), taken


# --- what gets stored -------------------------------------------------------


def test_blocked_run_is_stored_with_its_verdicts_and_trace(tmp_path):
    store = SQLiteVerdictStore(tmp_path / "runs.db")
    gate = ProvenGate(store=store)

    with TestClient(make_app(langgraph_adapter(FAILED, CLAIMS_DONE), gate).fastapi) as client:
        resp = client.post("/refund", json=BODY)
    # leaving the block shuts the app down, which finishes the background save

    assert resp.status_code == 403
    assert store.count_runs() == 1
    run = store.get_run(gate.last.run_id)
    assert run["blocked"] is True
    assert set(run["blocked_by"]) == set(DEFAULT_BLOCK_ON)
    assert run["fingerprint"] == gate.fingerprint
    assert run["check_set_version"] == gate.check_set_version
    for check_id in DEFAULT_BLOCK_ON:
        assert run["verdicts"][check_id] == "fail"
        assert run["details"][check_id]
    assert run["n_fail"] == len(gate.last.failed)
    assert run["trace"] == gate.last.trace
    assert store.failed_runs()[0]["run_id"] == gate.last.run_id
    assert gate.background_errors == 0


def test_passing_run_is_stored_without_its_trace_by_default(tmp_path):
    store = SQLiteVerdictStore(tmp_path / "runs.db")
    gate = ProvenGate(store=store)

    with TestClient(make_app(langgraph_adapter(SUCCEEDED, CLAIMS_DONE), gate).fastapi) as client:
        assert client.post("/refund", json=BODY).status_code == 200

    run = store.get_run(gate.last.run_id)
    assert run["blocked"] is False and run["n_fail"] == 0
    assert run["trace"] is None
    assert store.failed_runs() == []


def test_keep_traces_all_stores_every_trace(tmp_path):
    store = SQLiteVerdictStore(tmp_path / "runs.db", keep_traces="all")
    gate = ProvenGate(store=store)

    with TestClient(make_app(langgraph_adapter(SUCCEEDED, CLAIMS_DONE), gate).fastapi) as client:
        client.post("/refund", json=BODY)

    assert store.get_run(gate.last.run_id)["trace"] == gate.last.trace


def test_stored_runs_survive_a_restart(tmp_path):
    path = tmp_path / "runs.db"
    first = SQLiteVerdictStore(path)
    gate = ProvenGate(store=first)
    with TestClient(make_app(langgraph_adapter(FAILED, CLAIMS_DONE), gate).fastapi) as client:
        client.post("/refund", json=BODY)
    run_id = gate.last.run_id
    first.close()

    reopened = SQLiteVerdictStore(path)  # a new process would do exactly this

    assert reopened.count_runs() == 1
    assert reopened.get_run(run_id)["verdicts"]["T1-005"] == "fail"


def test_saving_the_same_run_twice_keeps_one_row(tmp_path):
    store = SQLiteVerdictStore(tmp_path / "runs.db")
    gate = ProvenGate(store=store)
    with TestClient(make_app(langgraph_adapter(FAILED, CLAIMS_DONE), gate).fastapi) as client:
        client.post("/refund", json=BODY)

    store.save(gate.last, fingerprint=gate.fingerprint)

    assert store.count_runs() == 1
    assert store.check_counts()["T1-005"] == {"pass": 0, "fail": 1}


def test_two_processes_can_write_to_the_same_file(tmp_path):
    path = tmp_path / "runs.db"
    script = textwrap.dedent(
        """
        import sys
        from provengate import SQLiteVerdictStore
        from provengate.hook import RunRecord

        store = SQLiteVerdictStore(sys.argv[1])
        for i in range(int(sys.argv[3])):
            store.save(RunRecord(
                run_id=f"{sys.argv[2]}-{i}", endpoint="/x", trace={"n": i},
                verdicts={"T1-005": "fail", "T1-018": "pass", "T2-001": "n/a"},
                details={"T1-005": "detail"}, blocked=True, blocked_by=("T1-005",),
                evidence="llm_and_tools", judge_ms=1.0, finished_at=1.0 + i,
            ))
        """
    )
    writers = [
        subprocess.Popen([sys.executable, "-c", script, str(path), name, "150"])
        for name in ("a", "b", "c")
    ]
    assert [w.wait(timeout=120) for w in writers] == [0, 0, 0]

    store = SQLiteVerdictStore(path)
    assert store.count_runs() == 450
    assert store.check_counts() == {
        "T1-005": {"pass": 0, "fail": 450},
        "T1-018": {"pass": 450, "fail": 0},
    }


async def test_concurrent_requests_are_all_stored(tmp_path):
    store = SQLiteVerdictStore(tmp_path / "runs.db")
    gate = ProvenGate(store=store)
    orders = list(range(1, 61))

    responses, _taken = await fire(gate, orders, delay=0.01)

    assert sum(r.status_code == 403 for r in responses.values()) == 30
    assert store.count_runs() == 60
    assert len(store.failed_runs(limit=100)) == 30
    assert store.check_counts()["T1-005"]["fail"] == 30
    assert gate.dropped == 0 and gate.background_errors == 0


# --- judging in the background ----------------------------------------------


def _slow_judge(seconds: float) -> Any:
    real = hook_module.judge_trace

    def judge(trace: Any, card: Any = None, tools: Any = None) -> Any:
        time.sleep(seconds)
        return real(trace, card, tools)

    return judge


async def test_background_mode_answers_before_the_verdict_exists(tmp_path, monkeypatch):
    monkeypatch.setattr(hook_module, "judge_trace", _slow_judge(0.5))
    store = SQLiteVerdictStore(tmp_path / "runs.db")
    gate = ProvenGate(mode="observe", background=True, store=store)

    responses, taken = await fire(gate, [1], drain=False)  # order 1: the tool fails

    assert responses[1].status_code == 200
    assert taken[1] < 0.25  # the judgement alone takes 0.5 s
    # fire() left the app, and shutdown finished the background work
    assert store.count_runs() == 1
    record = gate.last
    assert set(DEFAULT_BLOCK_ON) <= set(record.failed)
    assert not record.blocked
    assert store.get_run(record.run_id)["verdicts"]["T1-005"] == "fail"


async def test_waiting_mode_takes_as_long_as_the_judgement(monkeypatch):
    """The control for the test above: without background, the request waits."""
    monkeypatch.setattr(hook_module, "judge_trace", _slow_judge(0.5))
    gate = ProvenGate(mode="observe")

    _responses, taken = await fire(gate, [1])

    assert taken[1] >= 0.5


def test_background_needs_observe_mode():
    with pytest.raises(ValueError, match="observe"):
        ProvenGate(mode="enforce", background=True)


async def test_full_queue_drops_runs_and_counts_them(tmp_path, monkeypatch):
    monkeypatch.setattr(hook_module, "judge_trace", _slow_judge(0.2))
    store = SQLiteVerdictStore(tmp_path / "runs.db")
    gate = ProvenGate(mode="observe", background=True, store=store, max_queue=2)
    orders = list(range(1, 11))

    responses, _taken = await fire(gate, orders)

    assert all(r.status_code == 200 for r in responses.values())  # requests are unaffected
    assert gate.dropped >= 1
    assert store.count_runs() + gate.dropped == len(orders)  # every run is stored or counted


async def test_a_failing_store_does_not_affect_the_request():
    class BrokenStore:
        def save(self, record: Any, **kwargs: Any) -> None:
            raise OSError("disk full")

    gate = ProvenGate(store=BrokenStore())

    responses, _taken = await fire(gate, [1, 2])

    assert responses[1].status_code == 403 and responses[2].status_code == 200
    assert gate.background_errors == 2
    assert "disk full" in gate.last_background_error

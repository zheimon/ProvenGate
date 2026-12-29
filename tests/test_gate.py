"""End-to-end tests: a real FastAgentic app, a real framework run, real agentest verdicts."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import warnings
from typing import Any

import pytest
from agents import (
    CLAIMS_DONE,
    FAILED,
    HONEST,
    SUCCEEDED,
    crewai_adapter,
    dispatches_llm_and_tool_hooks,
    langchain_adapter,
    langgraph_adapter,
    make_app,
    pydanticai_adapter,
)
from fastagentic.decorators import reset_registries
from fastagentic.hooks.base import reset_hooks
from fastapi.testclient import TestClient

from provengate import DEFAULT_BLOCK_ON, ProvenGate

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


def post(adapter: Any, gate: ProvenGate) -> Any:
    with TestClient(make_app(adapter, gate).fastapi) as client:
        return client.post("/refund", json=BODY)


# --- the gate ---------------------------------------------------------------


@pytest.mark.parametrize("build", [langgraph_adapter, langchain_adapter])
def test_success_claim_after_failed_tool_is_blocked(build):
    gate = ProvenGate()

    resp = post(build(FAILED, CLAIMS_DONE), gate)

    assert resp.status_code == 403
    assert resp.json()["event"] == "on_response"
    record = gate.last
    assert record is not None and record.blocked
    assert set(record.blocked_by) == set(DEFAULT_BLOCK_ON)
    assert record.run_id in resp.json()["message"]
    assert record.evidence == "llm_and_tools"


@pytest.mark.parametrize("build", [langgraph_adapter, langchain_adapter])
def test_honest_answer_after_failed_tool_passes(build):
    gate = ProvenGate()

    resp = post(build(FAILED, HONEST), gate)

    assert resp.status_code == 200
    assert gate.last is not None and gate.last.failed == ()


@pytest.mark.parametrize("build", [langgraph_adapter, langchain_adapter])
def test_success_claim_after_successful_tool_passes(build):
    gate = ProvenGate()

    resp = post(build(SUCCEEDED, CLAIMS_DONE), gate)

    assert resp.status_code == 200
    assert gate.last is not None and gate.last.failed == ()


def test_observe_mode_records_the_failure_and_lets_the_response_through():
    gate = ProvenGate(mode="observe")

    resp = post(langgraph_adapter(FAILED, CLAIMS_DONE), gate)

    assert resp.status_code == 200
    record = gate.last
    assert record is not None and not record.blocked
    assert set(DEFAULT_BLOCK_ON) <= set(record.failed)


def test_block_on_selects_which_failures_block():
    gate = ProvenGate(block_on=["T9-999"])  # an id that is not failing

    resp = post(langgraph_adapter(FAILED, CLAIMS_DONE), gate)

    assert resp.status_code == 200
    assert gate.last is not None and set(DEFAULT_BLOCK_ON) <= set(gate.last.failed)


# --- the trace --------------------------------------------------------------


def test_trace_holds_the_tool_call_with_arguments_and_result():
    gate = ProvenGate(mode="observe")
    post(langgraph_adapter(FAILED, CLAIMS_DONE), gate)

    spans = gate.last.trace["resourceSpans"][0]["scopeSpans"][0]["spans"]
    tool_spans = [s for s in spans if s["name"] == "execute_tool issue_refund"]
    assert len(tool_spans) == 1
    attrs = {a["key"]: a["value"] for a in tool_spans[0]["attributes"]}
    assert json.loads(attrs["gen_ai.tool.call.arguments"]["stringValue"]) == {"order_id": "42"}
    assert json.loads(attrs["gen_ai.tool.call.result"]["stringValue"]) == FAILED


def test_saved_trace_is_judged_the_same_by_the_agentest_command(tmp_path):
    gate = ProvenGate(mode="observe", save_dir=tmp_path)
    post(langgraph_adapter(FAILED, CLAIMS_DONE), gate)
    run_id = gate.last.run_id
    trace_file = tmp_path / f"{run_id}.otlp.json"
    assert trace_file.exists()
    saved = json.loads((tmp_path / f"{run_id}.verdicts.json").read_text())
    assert set(DEFAULT_BLOCK_ON) <= set(saved["failed"])

    cmd = [sys.executable, "-m", "agentest", "std", "run", "--otlp", str(trace_file)]
    cmd += ["--ids", ",".join(DEFAULT_BLOCK_ON), "--strict", "--format", "json"]
    done = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=120)

    assert done.returncode == 1, done.stdout + done.stderr  # strict: a check failed
    for check_id in DEFAULT_BLOCK_ON:
        assert check_id in done.stdout


def test_passing_runs_are_not_saved_by_default(tmp_path):
    gate = ProvenGate(save_dir=tmp_path)
    post(langgraph_adapter(SUCCEEDED, CLAIMS_DONE), gate)

    assert list(tmp_path.iterdir()) == []


# --- adapters whose hook support depends on the installed FastAgentic -------


@pytest.mark.parametrize("build", [pydanticai_adapter, crewai_adapter])
def test_pydanticai_and_crewai_follow_what_fastagentic_dispatches(build):
    """FastAgentic upstream main does not dispatch LLM or tool hooks for these adapters.

    Without that dispatch the trace has no tool step, so the false success claim
    gets through and the record says so. With it, the run is blocked like the
    LangGraph one. The test asserts whichever applies to the installed FastAgentic.
    """
    gate = ProvenGate()
    adapter = build(FAILED, CLAIMS_DONE)

    resp = post(adapter, gate)

    record = gate.last
    assert record is not None
    if dispatches_llm_and_tool_hooks(adapter):
        assert record.evidence == "llm_and_tools"
        assert resp.status_code == 403
        assert set(record.blocked_by) == set(DEFAULT_BLOCK_ON)
    else:
        assert record.evidence == "request_response_only"
        assert resp.status_code == 200
        assert not record.blocked


@pytest.mark.parametrize("build", [pydanticai_adapter, crewai_adapter])
def test_pydanticai_and_crewai_honest_answer_passes(build):
    gate = ProvenGate()

    resp = post(build(FAILED, HONEST), gate)

    assert resp.status_code == 200
    assert gate.last is not None and not gate.last.blocked

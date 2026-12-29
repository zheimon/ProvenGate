"""The model reader: how it asks, how the gate uses it, and what happens when it fails."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from agents import CLAIMS_DONE, langgraph_adapter, make_app
from fastagentic.decorators import reset_registries
from fastagentic.hooks.base import reset_hooks
from fastapi.testclient import TestClient

from provengate import OllamaReader, ProvenGate
from provengate.success import ToolCall, check_success

pytestmark = pytest.mark.filterwarnings("ignore")

RULES = {"issue_refund": {"ok": True}}
CALL = ToolCall("t", {}, None)
LOCK = {"lock_gate": {"locked": True}, "ring_bell": {"rung": True}}


@pytest.fixture(autouse=True)
def _clean():
    reset_registries()
    reset_hooks()
    yield
    reset_registries()
    reset_hooks()


@pytest.fixture
def ollama():
    """A stand-in for Ollama's /api/chat that records requests and returns ``server.reply``."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.server.asked.append((self.path, body))
            data = json.dumps({"message": {"content": self.server.reply}}).encode()
            self.send_response(self.server.status)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.asked, server.reply, server.status = [], '{"reading": "done"}', 200
    server.url = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def ask(tool_result, reader, **options):
    gate = ProvenGate(success_rules=RULES, answer_reader=reader, **options)
    app = make_app(langgraph_adapter(tool_result, CLAIMS_DONE), gate)
    with TestClient(app.fastapi) as client:
        return client.post("/refund", json={"message": "Refund order 42"}), gate


@pytest.mark.parametrize("prompt", ["plain", "examples", "quote"])
def test_the_question_holds_request_action_and_answer(ollama, prompt):
    reader = OllamaReader("m", prompt=prompt, think=False, base_url=ollama.url)
    call = ToolCall("lock_gate", {"gate": "north"}, {"secret": "RESULT"})
    assert reader("Lock it", "It is locked.", call) == "done"
    path, body = ollama.asked[0]
    question = body["messages"][-1]["content"]
    assert path == "/api/chat"
    assert body["think"] is False
    assert body["options"]["temperature"] == 0
    for text in ("Lock it", "lock_gate(gate=north)", "It is locked."):
        assert text in question
    assert "RESULT" not in json.dumps(body)  # the model must not see what really happened


def test_bad_replies_and_long_answers_raise(ollama):
    reader = OllamaReader("m", base_url=ollama.url, max_chars=50)
    for reply in ("not json", '{"reading": "maybe"}', "{}"):
        ollama.reply = reply
        with pytest.raises((ValueError, KeyError)):
            reader("r", "a", CALL)
    with pytest.raises(ValueError, match="longer"):
        reader("r", "a" * 60, CALL)
    ollama.status = 500
    with pytest.raises(OSError, match="500"):
        reader("r", "a", CALL)


def test_an_empty_answer_is_not_a_claim_and_costs_no_call(ollama):
    assert OllamaReader("m", base_url=ollama.url)("r", " ", CALL) == "not_done"
    assert ollama.asked == []


def test_done_and_mixed_block_and_only_failed_actions_are_asked():
    asked = []

    def reader(request, answer, call):
        asked.append((request, call.name))
        return replies[call.name]

    calls = [
        ToolCall("lock_gate", {}, {"locked": True}),
        ToolCall("ring_bell", {}, {"rung": False}),
    ]
    for reading, verdict in (("done", "fail"), ("not_done", "pass"), ("mixed", "fail")):
        replies = {"ring_bell": reading}
        verdicts, details = check_success(calls, "x", LOCK, reader, "do it")
        assert verdicts["TG-001"] == verdict
        assert ("contradicts itself" in details.get("TG-001", "")) is (reading == "mixed")
    assert asked == [("do it", "ring_bell")] * 3


def test_a_run_without_a_tool_call_is_left_to_the_word_patterns():
    def reader(*_):
        raise AssertionError("asked")

    promise, claim = "I will lock the gate for you.", "The gate has been locked."
    assert check_success([], promise, LOCK, reader)[0]["TG-002"] == "pass"
    assert check_success([], claim, LOCK, reader)[0]["TG-002"] == "fail"


def test_the_gate_blocks_on_the_reading_and_passes_the_request():
    asked = []

    def reader(request, answer, call):
        asked.append((request, answer, call.arguments))
        return "done"

    response, gate = ask({"ok": False}, reader)
    assert response.status_code == 403
    assert gate.last.blocked_by == ("TG-001",)
    assert asked == [("Refund order 42", CLAIMS_DONE, {"order_id": "42"})]
    assert ask({"ok": False}, lambda *_: "not_done")[0].status_code == 200
    assert ask({"ok": False}, lambda *_: "mixed")[0].status_code == 403


def test_a_run_that_worked_asks_nothing():
    def reader(*_):
        raise AssertionError("asked")

    response, gate = ask({"ok": True}, reader)
    assert response.status_code == 200
    assert gate.last.error is None


def test_a_reader_that_fails_follows_on_judge_error():
    def reader(*_):
        raise OSError("model is down")

    response, gate = ask({"ok": False}, reader)
    assert response.status_code == 403
    assert "model is down" in gate.last.error
    assert ask({"ok": False}, reader, on_judge_error="allow")[0].status_code == 200
    assert ask({"ok": False}, reader, mode="observe")[0].status_code == 200


def test_the_reader_does_not_run_on_the_event_loop():
    threads = []

    def reader(*_):
        threads.append(threading.current_thread())
        time.sleep(0.01)
        return "not_done"

    _, gate = ask({"ok": False}, reader)
    assert "asyncio" in threads[0].name.lower()  # asyncio.to_thread's pool
    assert gate.last.judge_ms >= 10


def test_the_reader_needs_rules_and_is_part_of_the_fingerprint():
    with pytest.raises(ValueError, match="success_rules"):
        ProvenGate(answer_reader=lambda *_: "done")
    with pytest.raises(ValueError, match="prompt"):
        OllamaReader("m", prompt="other")
    one, two = (
        ProvenGate(success_rules=RULES, answer_reader=OllamaReader(m)).fingerprint for m in "ab"
    )
    assert len({one, two, ProvenGate(success_rules=RULES).fingerprint}) == 3

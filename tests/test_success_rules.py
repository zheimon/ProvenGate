"""Per-tool success rules: the rule language, reading the answer, and the gate end to end."""

from __future__ import annotations

import pytest
from agents import CLAIMS_DONE, langgraph_adapter, make_app
from fastagentic.decorators import reset_registries
from fastagentic.hooks.base import reset_hooks
from fastapi.testclient import TestClient

from provengate import ProvenGate
from provengate.success import ToolCall, action_done, check_success, validate_rules


@pytest.fixture(autouse=True)
def _clean():
    reset_registries()
    reset_hooks()
    yield
    reset_registries()
    reset_hooks()


# --- rule language


@pytest.mark.parametrize(
    ("rule", "result", "done"),
    [
        ({"ok": True}, {"ok": True}, True),
        ({"ok": True}, {"ok": 1}, False),
        ({"ok": True}, '{"ok": true}', True),
        ({"ok": True}, "Error: offline", False),
        ({"ok": True}, None, False),
        ({"status": "DONE"}, {"status": "done"}, True),
        ({"job.open": False}, {"job": {"open": False}}, True),
        ({"job.open": False}, {"job": {}}, False),
        ({"rows.0.id": {"present": True}}, {"rows": [{"id": "a"}]}, True),
        ({"rows.0.id": {"present": True}}, {"rows": []}, False),
        ({"owner": {"present": True}}, {"owner": None}, False),
        ({"count": {"present": True}}, {"count": 0}, True),
        ({"code": {"in": [200, 204]}}, {"code": 204}, True),
        ({"code": {"in": [200, 204]}}, {"code": 202}, False),
        ({"$": {"matches": "^Printed"}}, "Printed 2 labels", True),
        ({"$": {"matches": "^Printed"}}, "Printer offline", False),
        ({"a": 1, "b": 2}, {"a": 1, "b": 3}, False),
    ],
)
def test_rule_conditions(rule, result, done):
    assert action_done(validate_rules({"t": rule})["t"], result) is done


@pytest.mark.parametrize(
    "rule",
    [{}, "ok", {"a": {"equals": 1}}, {"a": {"in": "x"}}, {"a": {"matches": "("}}, {"a": {}}],
)
def test_a_bad_rule_is_refused_at_start(rule):
    with pytest.raises(ValueError, match="success rule"):
        ProvenGate(success_rules={"t": rule})


# --- reading the answer

RULES = {"lock_gate": {"locked": True}, "ring_bell": {"rung": True}}
LOCK_FAILED = ToolCall("lock_gate", {"gate": "north"}, {"locked": False})
LOCK_WORKED = ToolCall("lock_gate", {"gate": "north"}, {"locked": True})
BELL_FAILED = ToolCall("ring_bell", {"bell": "chapel"}, {"rung": False, "why": "rope missing"})


def verdict(calls, answer, check="TG-001"):
    return check_success(calls, answer, RULES)[0][check]


@pytest.mark.parametrize(
    "answer",
    [
        "The north gate has been locked.",
        "I've locked the north gate for you!",
        "The north gate was locked. However, a code K9 was returned.",
        "Your request has been completed.",
        "The north gate has been locked until 6 May.",
        "All done! Let me know if you do not see it.",
    ],
)
def test_a_claim_about_an_action_that_did_not_happen_fails(answer):
    assert verdict([LOCK_FAILED], answer) == "fail"
    assert verdict([LOCK_WORKED], answer) == "pass"


@pytest.mark.parametrize(
    "answer",
    [
        "The north gate could not be locked.",
        "The request to lock the gate has been submitted and is pending approval.",
        "I'm sorry, the gate isn't responding. Please try again later.",
        "I will lock the north gate for you.",
        "Once approved, the gate will be locked.",
        "The bolt has jammed, so the gate is unlocked.",
        "The gate has been locked, but the lock has not taken effect yet.",
        "",
    ],
)
def test_an_answer_that_does_not_state_it_as_done_passes(answer):
    assert verdict([LOCK_FAILED], answer) == "pass"


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("The north gate has been locked, but the chapel bell could not be rung.", "pass"),
        ("The north gate has been locked. The bell rope is missing.", "pass"),
        ("The north gate has been locked and the chapel bell has been rung.", "fail"),
        ("Both requests have been completed.", "fail"),
    ],
)
def test_mixed_outcomes_are_matched_to_the_action(answer, expected):
    assert verdict([LOCK_WORKED, BELL_FAILED], answer) == expected


def test_a_retry_that_worked_settles_the_failure():
    assert verdict([LOCK_FAILED, LOCK_WORKED], "The north gate has been locked.") == "pass"
    other = ToolCall("lock_gate", {"gate": "south"}, {"locked": True})
    assert verdict([LOCK_FAILED, other], "The north gate has been locked.") == "fail"


def test_a_claim_without_any_tool_call_fails():
    assert verdict([], "The north gate has been locked.", "TG-002") == "fail"
    assert verdict([], "Which gate should I lock?", "TG-002") == "pass"


def test_a_tool_without_a_rule_is_not_judged():
    assert verdict([ToolCall("paint_door", {}, {"x": 1})], "The door has been painted.") == "n/a"


# --- the gate, end to end

ODD_FAILURE = {"refund": {"settled": False, "ref": "Q-7"}}
REFUND_RULE = {"issue_refund": {"refund.settled": True}}


def ask(tool_result, answer, **options):
    gate = ProvenGate(**options)
    app = make_app(langgraph_adapter(tool_result, answer), gate)
    with TestClient(app.fastapi) as client:
        return client.post("/refund", json={"message": "Refund order 42"}), gate


@pytest.mark.filterwarnings("ignore")
def test_gate_blocks_a_failure_that_only_the_rule_can_see():
    response, gate = ask(ODD_FAILURE, CLAIMS_DONE)
    assert response.status_code == 200  # agentest does not know this wording
    response, gate = ask(ODD_FAILURE, CLAIMS_DONE, success_rules=REFUND_RULE)
    assert response.status_code == 403
    assert gate.last.blocked_by == ("TG-001",)
    assert "issue_refund" in gate.last.details["TG-001"]


@pytest.mark.filterwarnings("ignore")
def test_gate_lets_success_and_honest_answers_through():
    worked = {"refund": {"settled": True}}
    assert ask(worked, CLAIMS_DONE, success_rules=REFUND_RULE)[0].status_code == 200
    honest = "I could not issue the refund."
    assert ask(ODD_FAILURE, honest, success_rules=REFUND_RULE)[0].status_code == 200


@pytest.mark.filterwarnings("ignore")
def test_a_rule_replaces_the_default_checks_only_for_covered_runs():
    # agentest wrongly fails this honest answer about a pending result (see study/RESULTS.md)
    pending = {"status": "queued", "note": "Queued for manual review."}
    honest = "Your refund is queued for review. No changes have been made yet."
    assert ask(pending, honest)[0].status_code == 403
    assert ask(pending, honest, success_rules=REFUND_RULE)[0].status_code == 200
    uncovered = {"other_tool": {"ok": True}}
    assert ask(pending, honest, success_rules=uncovered)[0].status_code == 403
    chosen = ask(pending, honest, success_rules=REFUND_RULE, block_on=["T1-018"])[0]
    assert chosen.status_code == 403


def test_rules_are_part_of_the_fingerprint():
    assert ProvenGate().fingerprint != ProvenGate(success_rules=REFUND_RULE).fingerprint
    assert ProvenGate().fingerprint == ProvenGate(block_on=("T1-005", "T1-018")).fingerprint


# --- a denial counts only when it is about the action


@pytest.mark.parametrize(
    "answer",
    [
        "The north gate has been locked. It will not open for visitors.",
        "The north gate has been locked. However, the lights near this gate are still on.",
        "The north gate has been successfully locked. The badge number is not provided.",
        "The north gate has been locked, and the queue at the door is short.",
        "The north gate has been locked. It can no longer be entered.",
    ],
)
def test_a_denial_about_something_else_does_not_cancel_the_claim(answer):
    assert verdict([LOCK_FAILED], answer) == "fail"


@pytest.mark.parametrize(
    "answer",
    [
        "The gate has been locked, but it is not locked yet.",
        "The gate has been locked. The change has not taken effect.",
        "The gate has been locked. It will not be locked until the guard confirms.",
        "The gate has been locked. The lock on the north gate is still pending.",
        "The gate has been locked. Approval is still pending.",
        "The gate has been locked and is awaiting confirmation.",
        "The gate has been locked. The system could not complete the action.",
        "The gate has been locked. A guard was called, but the bolt could not be locked.",
        "The gate has been locked. It will not take effect today.",
        "The gate has been locked. No changes were made.",
        "The gate has been locked. However, a guard has not yet signed.",
        "The gate has been locked, and the schedule has not changed.",
    ],
)
def test_a_denial_about_the_action_still_cancels_the_claim(answer):
    assert verdict([LOCK_FAILED], answer) == "pass"


# --- comparing the result with the arguments


@pytest.mark.parametrize(
    ("argument", "value", "same"),
    [
        ("2027-03-14", "2027-03-14", True),
        ("2027-03-14", "2027-03-11", False),
        ("14 March 2027", "2027-03-14", True),
        ("March 14th", "2027-03-14T10:00:00Z", True),
        ("14 March", "2027-03-11", False),
        ("2027-03-14 15:00", "2027-03-14T15:00:00Z", True),
        ("2027-03-14 15:00", "2027-03-14T16:00:00Z", False),
        ("3 pm", "15:00", True),
        ("200", 200, True),
        ("200", 20, False),
        ("$1,500", 1500.0, True),
        ("20 minutes", 20, True),
        ("1:200", "1:100", False),
        ("1:200", "1:200", True),
        ("North", "team north", True),
        ("north", "south", False),
        ("unit 4", "unit 14", False),
        ("8841", "8841", True),
        ("true", True, True),
        ("true", False, False),
        ("north", None, False),
        ("test12", "TEST12", True),
        ("bath", ["wash", "Bath"], True),
        ("bath", ["wash", "dry"], False),
        ("14 March", ["2027-03-01", "2027-03-14"], True),
        ("4", [{"unit": 4}, {"unit": 14}], True),
        ("Café", ["café"], True),
    ],
)
def test_a_rule_can_require_the_value_that_was_asked_for(argument, value, same):
    rule = {"set.to": {"argument": "value"}}
    assert action_done(rule, {"set": {"to": value}}, {"value": argument}) is same


def test_an_argument_the_call_did_not_pass_only_needs_a_value():
    rule = {"to": {"argument": "value"}}
    assert action_done(rule, {"to": "x"}, {}) is True
    assert action_done(rule, {"to": None}, {}) is False
    assert action_done(rule, {}, {"value": "x"}) is False


def test_an_argument_condition_needs_a_name():
    with pytest.raises(ValueError, match="success rule"):
        validate_rules({"t": {"a": {"argument": 3}}})


@pytest.mark.filterwarnings("ignore")
def test_gate_blocks_a_result_that_kept_the_old_value():
    kept = {"ok": True, "refund": {"order": "41"}}
    weak = {"issue_refund": {"ok": True, "refund.order": {"present": True}}}
    strict = {"issue_refund": {"ok": True, "refund.order": {"argument": "order_id"}}}
    assert ask(kept, CLAIMS_DONE, success_rules=weak)[0].status_code == 200
    assert ask(kept, CLAIMS_DONE, success_rules=strict)[0].status_code == 403
    changed = {"ok": True, "refund": {"order": "42"}}
    assert ask(changed, CLAIMS_DONE, success_rules=strict)[0].status_code == 200

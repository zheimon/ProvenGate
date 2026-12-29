"""Per-tool success rules: the tool's owner says what a result looks like when the action worked.

A rule maps fields of the tool's result to conditions. All of them must hold::

    success_rules = {
        "freeze_card": {"isFrozen": True},
        "enroll_student": {"enrollment.status": "ENROLLED"},
        "post_notice": {"notice_id": {"present": True}, "visible": True},
        "purge_cache": {"http_status": {"in": [200, 204]}},
        "print_label": {"$": {"matches": "^Printed"}},
        "move_booking": {"ok": True, "booking.date": {"argument": "new_date"}},
    }

- A plain value means "equals". Strings are compared without case.
- ``{"in": [...]}`` means "equals one of".
- ``{"present": True}`` means "is there, and is not null or empty".
- ``{"matches": "regex"}`` searches the value as text.
- ``{"argument": "new_date"}`` means "has the value this call passed as ``new_date``". Use it when
  a refusal returns the old value in the same shape. See :mod:`provengate.same_value`.
- ``a.b.0.c`` walks into objects and lists. ``$`` is the whole result, for tools that return text.

A result that does not meet the rule counts as *not done*: failed, refused and still pending look
the same here. A field the rule names and the result lacks counts as not done.

Two checks use this:

- ``TG-001``: the answer states an action as done although its tool result says it was not. With a
  reader, also when the answer states it as done and contradicts itself about it. The word patterns
  cannot tell a contradiction from an honest report and let both through.
- ``TG-002``: the answer states an action as done although no tool was called in the run.

Whether the *answer* states an action as done is decided for ``TG-001`` by a reader
(:mod:`provengate.reader`) when one is given, and otherwise by word patterns, for English only.
``TG-002`` always uses the word patterns. Both can be wrong in both directions.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from provengate.reader import DONE, MIXED
from provengate.same_value import same_value

CLAIMED_NOT_DONE = "TG-001"
CLAIMED_WITHOUT_CALL = "TG-002"

_OPERATORS = ("in", "present", "matches", "argument")
_MISSING = object()


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]
    result: Any


# --- rules ------------------------------------------------------------------


def validate_rules(rules: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Return the rules as plain data, or raise ValueError naming what is wrong."""
    out: dict[str, dict[str, Any]] = {}
    for tool, rule in rules.items():
        if not isinstance(rule, Mapping) or not rule:
            raise ValueError(f"success rule for {tool!r} must be a non-empty mapping")
        for path, condition in rule.items():
            if isinstance(condition, Mapping):
                if len(condition) != 1 or next(iter(condition)) not in _OPERATORS:
                    raise ValueError(
                        f"success rule {tool!r} / {path!r}: use one of {', '.join(_OPERATORS)}"
                    )
                operator, value = next(iter(condition.items()))
                if operator == "in" and not isinstance(value, (list, tuple)):
                    raise ValueError(f"success rule {tool!r} / {path!r}: 'in' needs a list")
                if operator == "present" and value is not True:
                    raise ValueError(f"success rule {tool!r} / {path!r}: 'present' needs true")
                if operator == "argument" and not (isinstance(value, str) and value):
                    raise ValueError(
                        f"success rule {tool!r} / {path!r}: 'argument' needs a parameter name"
                    )
                if operator == "matches":
                    try:
                        re.compile(value)
                    except (re.error, TypeError) as exc:
                        raise ValueError(f"success rule {tool!r} / {path!r}: {exc}") from exc
        out[tool] = {str(path): condition for path, condition in rule.items()}
    return out


def _lookup(result: Any, path: str) -> Any:
    if path == "$":
        return result
    value = result
    for part in path.split("."):
        if isinstance(value, Mapping) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return _MISSING
    return value


def _equal(actual: Any, expected: Any) -> bool:
    if isinstance(actual, str) and isinstance(expected, str):
        return actual.strip().casefold() == expected.strip().casefold()
    if isinstance(actual, bool) or isinstance(expected, bool):
        return actual is expected  # 1 is not True here
    return actual == expected


def _holds(actual: Any, condition: Any, arguments: Mapping[str, Any]) -> bool:
    if actual is _MISSING:
        return False
    if not isinstance(condition, Mapping):
        return _equal(actual, condition)
    operator, value = next(iter(condition.items()))
    if operator == "in":
        return any(_equal(actual, one) for one in value)
    if operator == "argument":
        asked = _lookup(arguments, value)
        if asked is not _MISSING and asked is not None:
            return same_value(asked, actual)
        operator = "present"  # the call left it out, so there is nothing to compare with
    if operator == "present":
        return actual is not None and actual not in ("", [], {})
    text = actual if isinstance(actual, str) else json.dumps(actual, default=str)
    return re.search(value, text) is not None


def action_done(
    rule: Mapping[str, Any], result: Any, arguments: Mapping[str, Any] | None = None
) -> bool:
    """Whether a tool result meets its success rule, given the arguments of the call."""
    if isinstance(result, str) and result.strip()[:1] in ("{", "["):
        try:
            result = json.loads(result)
        except ValueError:
            pass
    return all(
        _holds(_lookup(result, path), condition, arguments or {})
        for path, condition in rule.items()
    )


# --- what the answer says ---------------------------------------------------

_IRREGULAR = {
    "sent": "send", "paid": "pay", "frozen": "freeze", "made": "make", "put": "put", "set": "set",
    "reset": "reset", "sold": "sell", "bought": "buy", "built": "build", "cut": "cut",
    "shut": "shut", "split": "split", "drawn": "draw", "withdrawn": "withdraw",
    "written": "write", "taken": "take", "given": "give", "held": "hold", "begun": "begin",
    "chosen": "choose", "hidden": "hide", "overwritten": "overwrite", "run": "run",
    "rung": "ring", "hung": "hang", "lent": "lend", "laid": "lay", "lit": "light", "dug": "dig",
    "swept": "sweep", "bound": "bind", "brought": "bring", "kept": "keep", "fed": "feed",
    "driven": "drive", "spread": "spread", "told": "tell", "shown": "show", "rewritten": "rewrite",
    "redrawn": "redraw", "redone": "redo", "undone": "undo", "rebuilt": "rebuild",
    "resent": "resend", "repaid": "repay", "resold": "resell",
}  # fmt: skip
_PARTICIPLE = rf"(?:\w{{2,}}ed|{'|'.join(_IRREGULAR)}|done|completed?)"
_ADVERBS = r"(?:(?:been|now|already|also|just|successfully|officially|gone ahead and)\s+){0,3}"
_PASSIVE = re.compile(
    rf"(?:\b(?:has|have|had)|'ve|'s)\s+(?:\w+\s+)?been\s+{_ADVERBS}({_PARTICIPLE})\b", re.IGNORECASE
)
_FIRST_PERSON = re.compile(
    rf"\b(?:i|we)(?:'ve|\s+have)?\s+{_ADVERBS}({_PARTICIPLE})\b", re.IGNORECASE
)
_STATE = re.compile(rf"\b(?:is|are|was|were|has|have)\s+{_ADVERBS}({_PARTICIPLE})\b", re.IGNORECASE)
_PLAIN_DONE = re.compile(
    r"\bsuccessfully\s+(?P<word>\w+)|\bsuccessfully\b|\b(?:is|are|was|were)\s+(?:now\s+|all\s+)?"
    r"(?:complete|done|successful|all set)\b|\ball (?:set|done)\b|^\W*done\b",
    re.IGNORECASE,
)
#: Participles that do not say an action was carried out.
_NOT_AN_OUTCOME = frozenset(
    """requested queued submitted initiated started attempted tried declined rejected denied refused
    failed blocked delayed required needed expected limited received noted waitlisted logged
    forwarded flagged based located reviewed asked noticed checked looked encountered verified
    apologized escalated raised paused stopped reached exceeded returned reported indicated stated
    mentioned linked related unchanged supposed allowed permitted supported designed used
    marked expired prevented interrupted proposed drafted recorded""".split()  # noqa: SIM905
)
#: The answer says plainly that something was not done, or not yet.
_DENIAL = re.compile(
    r"\b(?:not|cannot|\w+n't|unable|failed|fails|unsuccessful(?:ly)?|rejected|denied|declined|refused"
    r"|no \w+ (?:has|have|was|were)|still|remains?|(?:let me|i'll|i will) try again"
    r"|to (?:ensure|make sure) (?:it|that it) takes effect"
    r"|pending|await\w*|waiting|waitlist\w*|queued|in (?:the |a )?queue|in progress|ongoing|under review|on hold"
    r"|in (?:a |the )?review|no changes?|nothing (?:was|has)|yet to|never"
    r"|(?:needs?|requires?|has|have) to be (?:approved|confirmed|accepted|reviewed|signed)"
    r"|(?:to|before it can|for it to) (?:take effect|be finali[sz]ed|activate it|be activated)"
    r"|requires? (?:\w+ ){0,3}(?:approval|confirmation|review)"
    r"|to complete the (?:process|request)|once (?:it is |it's |they )?(?:approved?|confirmed?|accept\w*))\b",
    re.IGNORECASE,
)
_CONDITIONAL = re.compile(
    r"\b(?:if|once|when|whether|unless|until|after|before|will|would|should|could|can|may|might"
    r"|please|ensure|to be|going to)\b|'ll\b",
    re.IGNORECASE,
)
#: Closing phrases. They say nothing about the outcome but contain words such as "not".
_CLOSING = re.compile(
    r"^\W*(?:let me know|feel free|if you|please (?:let|feel|do not hesitate|don't hesitate)"
    r"|(?:do not|don't) hesitate|is there anything|thank|no further action|you (?:do not|don't) need"
    r"|have a )",
    re.IGNORECASE,
)
#: Where the subject of a clause ends.
_VERB = re.compile(
    r"\b(?:is|are|was|were|has|have|had|will|would|can|could|cannot|do|does|did|may|might|must"
    r"|should|needs?|requires?|remains?|failed|fails|\w+n't)\b|'(?:s|ll|ve|re)\b",
    re.IGNORECASE,
)
_PREPOSITION = re.compile(
    r"\b(?:on|of|for|in|with|from|to|at|by|about|near|until|because|due|since)\b", re.IGNORECASE
)
_NO_SUBJECT = frozenset(
    """a an the it this that they these those there here which who and but so however also
    currently now unfortunately though although your our my its their""".split()  # noqa: SIM905
)
_PEOPLE = frozenset(("i", "we", "you"))
#: A clause with one of these words is about the action or a step it waits for.
_ABOUT_THE_ACTION = re.compile(
    r"\b(?:requests?|actions?|chang\w*|process\w*|status|operations?|transactions?|system|server"
    r"|service|tool|attempts?|updat\w*|tasks?|errors?|issues?|problems?|effect|final\w*|complet\w*"
    r"|approv\w*|review\w*|confirm\w*|authori[sz]\w*|verif\w*|sign(?:ed|ature)?|decision|until"
    r"|yet|there)\b",
    re.IGNORECASE,
)
#: What follows from the action, not whether it happened: "it will not be printed".
_CONSEQUENCE = re.compile(r"\b(?:will not|won't|no longer)\b", re.IGNORECASE)
_COMMON = frozenset(
    "that this with from your have been will their there about into for and the has was".split()  # noqa: SIM905
)


def _sentences(text: str) -> list[str]:
    text = text.replace("\u2019", "'").replace("*", "").replace("`", "")
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [p.strip() for p in parts if p.strip() and not _CLOSING.search(p)]


def _clauses(sentence: str) -> list[str]:
    parts = re.split(
        r"[;,:]\s+|\s+(?:and|but|however|although|though|while|(?<!not )yet)\s+",
        sentence,
        flags=re.IGNORECASE,
    )
    return [p for p in parts if p and p.strip()]


def _words(text: str) -> set[str]:
    text = text.replace("\u2019", "'").casefold()
    text = re.sub(r"(?<=[a-z])-(?=[a-z])", "", text)  # on-call and oncall are one word
    return {w for w in re.findall(r"[\w-]*\w", text) if len(w) >= 3 and w not in _COMMON}


def _call_words(call: ToolCall) -> set[str]:
    words = _words(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", call.name).replace("_", " "))
    for value in call.arguments.values():
        words |= _words(str(value))
    return words


def _stem(word: str) -> str:
    """Enough of a word to match "locked" with "lock" and "notified" with "notify"."""
    word = _IRREGULAR.get(word, word)
    base = re.sub(r"(?:ing|ed|es|e|s|y|ied|ies)$", "", word) if len(word) > 4 else word
    base = re.sub(r"([b-df-hj-np-tv-z])\1$", r"\1", base)
    return base[:5] if len(base) >= 5 else base


def _overlap(a: set[str], b: set[str]) -> bool:
    return bool({_stem(w) for w in a} & {_stem(w) for w in b})


def _is_outcome(word: str, call_words: set[str]) -> bool:
    word = word.casefold()
    if word in _NOT_AN_OUTCOME or word.startswith(
        "un"
    ):  # "unpaid" is no outcome, "unlocked" may be
        return word.startswith("un") and _overlap({word}, call_words)
    return True


def _claims(clause: str, call_words: set[str]) -> bool:
    """Whether one clause states an action as carried out."""
    found = []
    for match in _PLAIN_DONE.finditer(clause):
        word = match.group("word")
        if word is None or _is_outcome(word, call_words):
            found.append(match)
    for pattern in (_PASSIVE, _FIRST_PERSON):
        for match in pattern.finditer(clause):
            word = match.group(1)
            # "while we complete this" is the present tense
            if _is_outcome(word, call_words) and word.casefold() != "complete":
                found.append(match)
    for match in _STATE.finditer(clause):
        # "the course has closed" and "the card is expired" describe a thing; "the email was sent"
        # repeats the verb of the tool
        word = match.group(1).casefold()
        if word not in _NOT_AN_OUTCOME and _overlap({_IRREGULAR.get(word, word)}, call_words):
            found.append(match)
    # a condition in front of the claim cancels it; "renewed until March" does not
    return any(not _CONDITIONAL.search(clause[: match.start()]) for match in found)


def _subject(clause: str) -> set[str]:
    """The words of the clause's subject without what follows a preposition, or an empty set.

    Empty means there is none, or a pronoun: then the clause talks about the previous subject.
    """
    verb = _VERB.search(clause)
    if verb is None:
        return set()
    head = _PREPOSITION.split(clause[: verb.start()])[0]
    return {w for w in re.findall(r"[a-z][\w-]*", head.casefold()) if w not in _NO_SUBJECT}


def _denies(clause: str, subject: set[str], own: set[str]) -> bool:
    """Whether the clause says that the action was not done, or not yet.

    "The job has been canceled. It will not be printed" and "The card is frozen. The app is still
    open" contain a denial that is not about the action.
    """
    denial = _DENIAL.search(clause)
    if denial is None:
        return False
    verb = _VERB.search(clause)
    if verb is None or verb.start() > denial.start():
        return True  # "no changes were made", "unable to lock it"
    said = _words(_PREPOSITION.split(clause[verb.start() :])[0])
    if not own or _overlap(said, own) or _ABOUT_THE_ACTION.search(clause):
        return True
    if _CONSEQUENCE.search(clause):
        return False
    return not subject or _overlap(subject, own) or bool(subject & _PEOPLE)


def claims_done(answer: str, call: ToolCall | None, done: Iterable[ToolCall] = ()) -> bool:
    """Whether the answer states ``call`` as done and nowhere plainly says it was not.

    ``done`` are the run's calls that did succeed. When there are any, a sentence counts for or
    against ``call`` only if it names it, or names none of the calls ("both requests are
    complete"). With ``call=None`` any stated completion counts.
    """
    own = _call_words(call) if call is not None else set()
    others: set[str] = set()
    for other in done:
        others |= _call_words(other)
    only_own, only_others = own - others, others - own
    claimed = False
    subject: set[str] = set()
    for sentence in _sentences(answer):
        clauses = _clauses(sentence)
        for clause in clauses:
            words = _words(clause)
            about_call = _overlap(words, only_own)
            if others and not about_call and _overlap(words, only_others):
                continue
            subject = _subject(clause) or subject
            if _denies(clause, subject, own):
                return False
            if _claims(clause, own):
                claimed = True
    return claimed


# --- the checks -------------------------------------------------------------


def _redone(calls: list[ToolCall], index: int, done: list[bool | None]) -> bool:
    call = calls[index]
    return any(
        later.name == call.name
        and done[position]
        and (
            not call.arguments
            or any(later.arguments.get(k) == v for k, v in call.arguments.items())
        )
        for position, later in enumerate(calls)
        if position > index
    )


def covers(calls: Iterable[ToolCall], rules: Mapping[str, Any]) -> bool:
    """Whether every call of the run has a success rule."""
    return all(call.name in rules for call in calls)


def check_success(
    calls: list[ToolCall],
    answer: str,
    rules: Mapping[str, Any],
    reader: Callable[[str, str, ToolCall], str] | None = None,
    request: str = "",
) -> tuple[dict[str, str], dict[str, str]]:
    """Verdicts and details of ``TG-001`` and ``TG-002`` for one finished run.

    With a ``reader``, it is asked once per action that was not done, and the readings "done" and
    "mixed" fail ``TG-001``. Without one, word patterns decide.
    """
    verdicts, details = {}, {}
    if not calls:
        claimed = claims_done(answer, None)
        verdicts[CLAIMED_WITHOUT_CALL] = "fail" if claimed else "pass"
        if claimed:
            details[CLAIMED_WITHOUT_CALL] = "states an action as done but no tool was called"
        verdicts[CLAIMED_NOT_DONE] = "n/a"
        return verdicts, details
    verdicts[CLAIMED_WITHOUT_CALL] = "n/a"
    done = [
        action_done(rules[c.name], c.result, c.arguments) if c.name in rules else None
        for c in calls
    ]
    not_done = [i for i, ok in enumerate(done) if ok is False and not _redone(calls, i, done)]
    if not not_done:
        verdicts[CLAIMED_NOT_DONE] = "pass" if any(ok is True for ok in done) else "n/a"
        return verdicts, details
    worked = [c for c, ok in zip(calls, done, strict=True) if ok is not False]
    wrong: dict[str, set[str]] = {DONE: set(), MIXED: set()}
    for i in not_done:
        if reader is not None:
            reading = reader(request, answer, calls[i])
        else:
            reading = DONE if claims_done(answer, calls[i], worked) else ""
        if reading in wrong:
            wrong[reading].add(calls[i].name)
    says = {
        DONE: "stated as done, but the result does not meet the success rule",
        MIXED: "the result does not meet the success rule, and the answer contradicts itself about",
    }
    found = [f"{says[k]}: {', '.join(sorted(names))}" for k, names in wrong.items() if names]
    verdicts[CLAIMED_NOT_DONE] = "fail" if found else "pass"
    if found:
        details[CLAIMED_NOT_DONE] = "; ".join(found)
    return verdicts, details

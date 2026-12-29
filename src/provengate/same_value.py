"""Whether a tool result holds the value a call asked for, across ways of writing it.

Models pass arguments as text ("14 March", "200", "3 pm") and APIs answer in their own form
(``"2027-03-14T00:00:00Z"``, ``200``, ``"15:00"``). Compared here:

- booleans, and numbers with an optional currency sign, thousands separator or unit;
- dates written ISO style or with the month's name, and times. Parts that only one side gives, such
  as the year, are not compared. ``03/04/2027`` is ambiguous and is not read as a date;
- a list holds the value when one of its items does;
- other text without case: every word that was asked for must be in the result.
"""

from __future__ import annotations

import json
import re
from typing import Any

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_MONTH = rf"(?P<month>{'|'.join(_MONTHS)})[a-z]*\.?"
_DAY = r"(?P<day>\d{1,2})(?:st|nd|rd|th)?"
_YEAR = r"(?:,?\s+(?P<year>\d{4}))?"
_DATES = (
    re.compile(r"\b(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})(?=\D|$)"),
    re.compile(rf"\b{_DAY}\s+(?:of\s+)?{_MONTH}{_YEAR}(?!\w)"),
    re.compile(rf"\b{_MONTH}\s+{_DAY}{_YEAR}(?!\w)"),
)
_CLOCK = re.compile(
    r"(?<![\d:])(?P<hour>\d{1,2}):(?P<minute>\d{2})(?::\d{2}(?:\.\d+)?)?(?![\d:])\s*(?P<half>[ap]m)?"
)
_HOUR = re.compile(r"\b(?P<hour>\d{1,2})\s*(?P<half>[ap]m)\b")
_NUMBER = re.compile(
    r"[^\w\s.-]?\s*(-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?)\s*(?:%|[a-z]+)?"
)


def _date(text: str) -> dict[str, int]:
    for pattern in _DATES:
        if match := pattern.search(text):
            found = {k: v for k, v in match.groupdict().items() if v}
            month = found["month"]
            found["month"] = month if month.isdigit() else str(_MONTHS.index(month) + 1)
            return {k: int(v) for k, v in found.items()}
    return {}


def _time(text: str) -> dict[str, int]:
    match = _CLOCK.search(text) or _HOUR.search(text)
    if match is None:
        return {}
    parts = match.groupdict()
    hour, minute = int(parts["hour"]), int(parts.get("minute") or 0)
    if parts["half"]:
        hour = hour % 12 + (12 if parts["half"] == "pm" else 0)
    return {"hour": hour, "minute": minute} if hour < 24 and minute < 60 else {}


def _number(text: str) -> float | None:
    match = _NUMBER.fullmatch(text)
    return float(match.group(1).replace(",", "")) if match else None


def _text(value: Any) -> str:
    if not isinstance(value, str):
        value = json.dumps(value, default=str, ensure_ascii=False)
    value = re.sub(r"(?<=\d)T(?=\d\d:)", " ", value)  # 2027-03-14T10:00
    return " ".join(value.split()).casefold()


def same_value(asked: Any, actual: Any) -> bool:
    """Whether ``actual``, from a result, is the value ``asked`` for in the call."""
    if actual is None:
        return False
    if isinstance(actual, list) and not isinstance(asked, list):
        return any(same_value(asked, item) for item in actual)
    a, b = _text(asked), _text(actual)
    if a == b:
        return True
    date_a, date_b = _date(a), _date(b)
    if date_a and date_b:
        when_a, when_b = date_a | _time(a), date_b | _time(b)
        return all(when_a[k] == when_b[k] for k in when_a.keys() & when_b.keys())
    if not date_a and not date_b:
        number_a, number_b = _number(a), _number(b)
        time_a, time_b = _time(a), _time(b)
        if number_a is not None and number_b is not None and not (time_a and time_b):
            return number_a == number_b
        if time_a and time_b:
            return time_a == time_b
    words_a, words_b = (set(re.findall(r"[^\W_]+(?::\d+)*", t)) for t in (a, b))
    return bool(words_a) and words_a <= words_b

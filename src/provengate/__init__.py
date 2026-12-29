"""provengate: judge each FastAgentic run with agentest, and optionally block it."""

from provengate.hook import (
    DEFAULT_BLOCK_ON,
    SUCCESS_RULE_CHECKS,
    ProvenGate,
    RunRecord,
    judge_trace,
)
from provengate.reader import OllamaReader
from provengate.store import SQLiteVerdictStore

__all__ = [
    "DEFAULT_BLOCK_ON",
    "SUCCESS_RULE_CHECKS",
    "OllamaReader",
    "ProvenGate",
    "RunRecord",
    "SQLiteVerdictStore",
    "judge_trace",
]

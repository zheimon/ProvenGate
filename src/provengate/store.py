"""A persistent store for run records, on SQLite.

One file holds four tables:

- ``runs``          one row per judged run
- ``verdicts``      one row per check that passed or failed in a run (n/a is counted, not stored)
- ``traces``        the OTLP trace of a run, keyed by its hash
- ``fingerprints``  each gate configuration seen

SQLite is used because it needs no server and is in the standard library. The
file is opened in WAL mode with a busy timeout, so several processes can write
to it. It is a single file on one machine: it is not a replacement for a
database server when the agent runs on more than one host.

All methods are synchronous and safe to call from any thread.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from provengate.hook import RunRecord

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    run_id            TEXT PRIMARY KEY,
    endpoint          TEXT NOT NULL,
    fingerprint       TEXT NOT NULL,
    finished_at       REAL NOT NULL,
    evidence          TEXT NOT NULL,
    blocked           INTEGER NOT NULL,
    blocked_by        TEXT NOT NULL,
    error             TEXT,
    judge_ms          REAL NOT NULL,
    check_set_version TEXT NOT NULL,
    n_pass            INTEGER NOT NULL,
    n_fail            INTEGER NOT NULL,
    n_na              INTEGER NOT NULL,
    trace_sha256      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS runs_finished_at ON runs (finished_at);
CREATE INDEX IF NOT EXISTS runs_fingerprint ON runs (fingerprint);
CREATE TABLE IF NOT EXISTS verdicts (
    run_id   TEXT NOT NULL REFERENCES runs (run_id) ON DELETE CASCADE,
    check_id TEXT NOT NULL,
    status   TEXT NOT NULL,
    detail   TEXT NOT NULL,
    PRIMARY KEY (run_id, check_id)
);
CREATE INDEX IF NOT EXISTS verdicts_check ON verdicts (check_id, status);
CREATE TABLE IF NOT EXISTS traces (
    trace_sha256 TEXT PRIMARY KEY,
    trace        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fingerprints (
    fingerprint TEXT PRIMARY KEY,
    config      TEXT NOT NULL,
    first_seen  REAL NOT NULL
);
"""


def trace_hash(trace: dict[str, Any]) -> str:
    """The sha256 of a trace's canonical JSON."""
    text = json.dumps(trace, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class SQLiteVerdictStore:
    """Keeps run records in one SQLite file.

    Args:
        path: the database file. It is created if missing.
        keep_traces: ``"failed"`` (default) stores the trace of runs that failed a check,
            were blocked or errored; ``"all"`` stores every trace; ``"none"`` stores none.
    """

    def __init__(self, path: str | Path, *, keep_traces: str = "failed") -> None:
        if keep_traces not in ("failed", "all", "none"):
            raise ValueError("keep_traces must be 'failed', 'all' or 'none'")
        self.path = Path(path)
        self.keep_traces = keep_traces
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        # isolation_level=None: transactions are opened explicitly with BEGIN IMMEDIATE, so a
        # writer takes the write lock at once and waits its turn instead of failing later.
        self._db = sqlite3.connect(
            self.path, timeout=30, check_same_thread=False, isolation_level=None
        )
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._retry(self._setup)

    def _setup(self) -> None:
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript(_SCHEMA)

    @staticmethod
    def _retry(action: Any, attempts: int = 200, wait: float = 0.05) -> Any:
        """Run ``action``, retrying while another process holds the database lock.

        SQLite's own busy timeout does not cover every case, such as several processes
        switching a new file to WAL mode at the same moment.
        """
        for attempt in range(attempts):
            try:
                return action()
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc) and "busy" not in str(exc):
                    raise
                if attempt == attempts - 1:
                    raise
                time.sleep(wait)
        return None

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # --- writing ------------------------------------------------------------

    def save(
        self,
        record: RunRecord,
        *,
        fingerprint: str = "",
        config: dict[str, Any] | None = None,
        check_set_version: str = "",
    ) -> None:
        """Write one run. Saving the same ``run_id`` again replaces it."""
        statuses = list(record.verdicts.values())
        digest = trace_hash(record.trace)
        interesting = bool(record.failed) or record.blocked or record.error is not None
        keep = self.keep_traces == "all" or (self.keep_traces == "failed" and interesting)
        rows = [
            (record.run_id, check_id, status, record.details.get(check_id, ""))
            for check_id, status in record.verdicts.items()
            if status in ("pass", "fail")
        ]

        def write() -> None:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.execute("DELETE FROM runs WHERE run_id = ?", (record.run_id,))
                self._db.execute(
                    "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        record.run_id,
                        record.endpoint,
                        fingerprint,
                        record.finished_at or time.time(),
                        record.evidence,
                        int(record.blocked),
                        json.dumps(list(record.blocked_by)),
                        record.error,
                        record.judge_ms,
                        check_set_version,
                        statuses.count("pass"),
                        statuses.count("fail"),
                        len(statuses) - statuses.count("pass") - statuses.count("fail"),
                        digest,
                    ),
                )
                self._db.executemany("INSERT INTO verdicts VALUES (?,?,?,?)", rows)
                if keep:
                    self._db.execute(
                        "INSERT OR IGNORE INTO traces VALUES (?,?)",
                        (digest, json.dumps(record.trace, ensure_ascii=False)),
                    )
                if fingerprint:
                    self._db.execute(
                        "INSERT OR IGNORE INTO fingerprints VALUES (?,?,?)",
                        (fingerprint, json.dumps(config or {}, sort_keys=True), time.time()),
                    )
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

        with self._lock:
            self._retry(write)

    # --- reading ------------------------------------------------------------

    def count_runs(self) -> int:
        with self._lock:
            return int(self._db.execute("SELECT COUNT(*) FROM runs").fetchone()[0])

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        """One run with its stored verdicts, and its trace if that was kept."""
        with self._lock:
            row = self._db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if row is None:
                return None
            verdicts = self._db.execute(
                "SELECT check_id, status, detail FROM verdicts WHERE run_id = ? ORDER BY check_id",
                (run_id,),
            ).fetchall()
            trace = self._db.execute(
                "SELECT trace FROM traces WHERE trace_sha256 = ?", (row["trace_sha256"],)
            ).fetchone()
        run = dict(row)
        run["blocked"] = bool(run["blocked"])
        run["blocked_by"] = json.loads(run["blocked_by"])
        run["verdicts"] = {v["check_id"]: v["status"] for v in verdicts}
        run["details"] = {v["check_id"]: v["detail"] for v in verdicts if v["status"] == "fail"}
        run["trace"] = json.loads(trace["trace"]) if trace is not None else None
        return run

    def failed_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        """The most recent runs that failed a check, were blocked or errored."""
        with self._lock:
            rows = self._db.execute(
                "SELECT run_id, endpoint, finished_at, blocked, blocked_by, n_fail, error "
                "FROM runs WHERE n_fail > 0 OR blocked = 1 OR error IS NOT NULL "
                "ORDER BY finished_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["blocked"] = bool(item["blocked"])
            item["blocked_by"] = json.loads(item["blocked_by"])
            out.append(item)
        return out

    def check_counts(self) -> dict[str, dict[str, int]]:
        """For each check that ever passed or failed: how many runs passed and failed it."""
        with self._lock:
            rows = self._db.execute(
                "SELECT check_id, status, COUNT(*) AS n FROM verdicts GROUP BY check_id, status"
            ).fetchall()
        counts: dict[str, dict[str, int]] = {}
        for row in rows:
            counts.setdefault(row["check_id"], {"pass": 0, "fail": 0})[row["status"]] = row["n"]
        return counts

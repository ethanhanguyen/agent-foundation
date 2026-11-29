"""Local event store (SQLite): runs, tool failures, raw events, approvals.

One subscriber on CrewAI's event bus captures tool failures and lifecycle
events so nothing fails silently. The admin console reads the same database.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import structlog

from foundation.settings import get_settings

log = structlog.get_logger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  name TEXT NOT NULL,
  status TEXT NOT NULL,
  inputs_json TEXT,
  output TEXT,
  token_usage TEXT,
  error TEXT,
  created_at REAL NOT NULL,
  finished_at REAL
);
CREATE TABLE IF NOT EXISTS tool_failures (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT,
  tool_name TEXT NOT NULL,
  code TEXT,
  reason TEXT,
  message TEXT,
  policy TEXT,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY,
  run_id TEXT,
  question TEXT NOT NULL,
  status TEXT NOT NULL,             -- pending | approved | rejected
  decision_note TEXT,
  created_at REAL NOT NULL,
  decided_at REAL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT,
  event_type TEXT NOT NULL,
  payload_json TEXT,
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_run ON events(run_id);
CREATE INDEX IF NOT EXISTS idx_failures_run ON tool_failures(run_id);
"""

_STATUS_RUNNING = "running"
_STATUS_SUCCEEDED = "succeeded"
_STATUS_FAILED = "failed"
_STATUS_CANCELLED = "cancelled"


def _notify_gate_slack(run_id: str | None, question: str, approval_id: str) -> None:
    """Optional Slack ping when an approval gate opens (AF_SLACK_WEBHOOK_URL).

    Notification failures are logged warnings — they never block the gate.
    """
    import json as _json
    import urllib.request

    webhook = get_settings().slack_webhook_url
    if not webhook:
        return
    payload = _json.dumps(
        {"text": f"⏸ Approval needed ({approval_id}) run {run_id}: {question}"}
    )
    request = urllib.request.Request(
        webhook, data=payload.encode(), headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            log.info("gate_slack_notified", approval_id=approval_id, status=response.status)
    except Exception as error:  # noqa: BLE001 — notification failure never blocks the gate
        log.warning("gate_slack_notify_failed", approval_id=approval_id, error=str(error))


class EventRecorder:
    """SQLite-backed recorder + approval queue. Thread-safe, stdlib only."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        settings = get_settings()
        self.db_path = Path(db_path or settings.database_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self.current_run_id: str | None = None  # set by run entrypoints; read by event handlers
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    # -- lifecycle ---------------------------------------------------------
    def start_run(self, kind: str, name: str, inputs: dict[str, Any] | None) -> str:
        run_id = uuid.uuid4().hex[:12]
        self.current_run_id = run_id
        with self._lock:
            self._conn.execute(
                "INSERT INTO runs (run_id, kind, name, status, inputs_json, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (run_id, kind, name, _STATUS_RUNNING, json.dumps(inputs or {}), time.time()),
            )
            self._conn.commit()
        log.info("run_started", run_id=run_id, kind=kind, name=name)
        return run_id

    def finish_run(
        self,
        run_id: str,
        *,
        status: str,
        output: str | None = None,
        token_usage: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE runs SET status=?, output=?, token_usage=?, error=?, finished_at=?"
                " WHERE run_id=?",
                (
                    status,
                    output,
                    json.dumps(token_usage) if token_usage else None,
                    error,
                    time.time(),
                    run_id,
                ),
            )
            self._conn.commit()
        log.info("run_finished", run_id=run_id, status=status, error=error)

    # -- generic events ----------------------------------------------------
    def record_event(self, run_id: str | None, event_type: str, payload: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO events (run_id, event_type, payload_json, created_at)"
                " VALUES (?, ?, ?, ?)",
                (run_id, event_type, json.dumps(payload, default=str), time.time()),
            )
            self._conn.commit()

    def record_tool_failure(
        self,
        run_id: str | None,
        tool_name: str,
        *,
        code: str | None = None,
        reason: str | None = None,
        message: str | None = None,
        policy: str | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO tool_failures (run_id, tool_name, code, reason, message, policy,"
                " created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (run_id, tool_name, code, reason, message, policy, time.time()),
            )
            self._conn.commit()
        log.error(
            "tool_failure_recorded",
            run_id=run_id,
            tool_name=tool_name,
            code=code,
            reason=reason,
            policy=policy,
            message=message,
        )

    # -- approvals (admin-gated HITL) --------------------------------------
    def request_approval(self, run_id: str | None, question: str) -> str:
        approval_id = uuid.uuid4().hex[:12]
        with self._lock:
            self._conn.execute(
                "INSERT INTO approvals (id, run_id, question, status, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (approval_id, run_id, question, "pending", time.time()),
            )
            self._conn.commit()
        log.warning("approval_requested", approval_id=approval_id, run_id=run_id, question=question)
        _notify_gate_slack(run_id, question, approval_id)
        return approval_id

    def decide_approval(self, approval_id: str, decision: str, note: str | None = None) -> bool:
        if decision not in ("approved", "rejected"):
            raise ValueError(f"Invalid decision '{decision}': use approved|rejected")
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE approvals SET status=?, decision_note=?, decided_at=?"
                " WHERE id=? AND status='pending'",
                (decision, note, time.time(), approval_id),
            )
            self._conn.commit()
        decided = cursor.rowcount > 0
        if decided:
            log.info("approval_decided", approval_id=approval_id, decision=decision, note=note)
        return decided

    def wait_for_approval(self, approval_id: str) -> str:
        """Block until the admin decides or the configured timeout expires.

        Returns "approved" | "rejected" | "timeout". Poll interval from settings.
        """
        settings = get_settings()
        deadline = time.monotonic() + settings.approval_timeout_seconds
        while time.monotonic() < deadline:
            row = self._conn.execute(
                "SELECT status FROM approvals WHERE id=?", (approval_id,)
            ).fetchone()
            if row and row["status"] in ("approved", "rejected"):
                return str(row["status"])
            time.sleep(settings.approval_poll_interval_seconds)
        log.error("approval_timeout", approval_id=approval_id)
        return "timeout"

    # -- read models (admin) ------------------------------------------------
    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM runs ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        row = self._conn.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
        return dict(row) if row else None

    def list_tool_failures(self, run_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        if run_id:
            rows = self._conn.execute(
                "SELECT * FROM tool_failures WHERE run_id=? ORDER BY created_at DESC LIMIT ?",
                (run_id, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM tool_failures ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def list_events(self, run_id: str | None = None, limit: int = 60) -> list[dict[str, Any]]:
        if run_id:
            rows = self._conn.execute(
                "SELECT * FROM events WHERE run_id=? ORDER BY created_at DESC LIMIT ?",
                (run_id, limit),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM events ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def list_approvals(self, status: str | None = None) -> list[dict[str, Any]]:
        if status:
            rows = self._conn.execute(
                "SELECT * FROM approvals WHERE status=? ORDER BY created_at DESC", (status,)
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM approvals ORDER BY created_at DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def close(self) -> None:
        self._conn.close()


_recorder: EventRecorder | None = None


def get_recorder() -> EventRecorder:
    """Process-wide recorder singleton."""
    global _recorder
    if _recorder is None:
        _recorder = EventRecorder()
    return _recorder
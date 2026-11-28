"""Event store + approval round-trip tests."""

from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture
def recorder(tmp_path: Path):
    from foundation.events import EventRecorder

    rec = EventRecorder(db_path=tmp_path / "events.db")
    yield rec
    rec.close()


def test_run_lifecycle(recorder) -> None:
    run_id = recorder.start_run("crew", "demo", {"topic": "x"})
    assert recorder.get_run(run_id)["status"] == "running"
    recorder.finish_run(run_id, status="succeeded", output="done", token_usage={"total_tokens": 5})
    run = recorder.get_run(run_id)
    assert run["status"] == "succeeded"
    assert run["output"] == "done"
    assert '"total_tokens": 5' in run["token_usage"] or run["token_usage"] == '{"total_tokens": 5}'


def test_tool_failure_recorded_and_listed(recorder) -> None:
    recorder.record_tool_failure("r1", "http_request", code="http_exhausted_retries", policy="warn")
    failures = recorder.list_tool_failures()
    assert len(failures) == 1
    assert failures[0]["tool_name"] == "http_request"
    assert recorder.list_tool_failures(run_id="other") == []


def test_approval_roundtrip(recorder) -> None:
    approval_id = recorder.request_approval("r1", "Publish this?")
    assert recorder.list_approvals(status="pending")[0]["id"] == approval_id
    assert recorder.decide_approval(approval_id, "approved", note="lgm") is True
    assert recorder.wait_for_approval(approval_id) == "approved"
    # double decision is rejected
    assert recorder.decide_approval(approval_id, "rejected") is False


def test_approval_invalid_decision(recorder) -> None:
    approval_id = recorder.request_approval(None, "q")
    with pytest.raises(ValueError):
        recorder.decide_approval(approval_id, "maybe")


def test_approval_timeout(monkeypatch, tmp_path: Path) -> None:
    os.environ["AF_APPROVAL_TIMEOUT_SECONDS"] = "0.05"
    os.environ["AF_APPROVAL_POLL_INTERVAL_SECONDS"] = "0.01"
    from foundation.settings import get_settings

    get_settings.cache_clear()
    from foundation.events import EventRecorder

    rec = EventRecorder(db_path=tmp_path / "t.db")
    approval_id = rec.request_approval(None, "q")
    assert rec.wait_for_approval(approval_id) == "timeout"
    rec.close()
    get_settings.cache_clear()
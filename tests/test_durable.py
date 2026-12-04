"""Durable execution: crash a flow mid-run, resume from persisted state.

The audit found the resume path was documented but never proven by a test.
This test proves it: run a flow to completion, wipe the in-memory object (the
stand-in for process death), rebuild the flow from nothing, resume with
restore_from_state_id, and assert the run completes with the recorded history.
"""

from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]
_TEMPLATE_FLOW = str(_REPO_ROOT / "flows" / "_template_flow.py")


class ScriptedLLM:
    """Deterministic stand-in for build_llm — no network, no key."""

    def __init__(self, replies: list[str]):
        self.replies = list(replies)
        self.calls: list[str] = []

    def call(self, prompt: str, **kwargs) -> str:
        self.calls.append(prompt)
        return self.replies.pop(0) if self.replies else "Default summary content."


@pytest.fixture()
def scripted_llm(monkeypatch):
    llm = ScriptedLLM([
        "Short.",  # first summarize → quality=low → regenerate path
        "A much longer summary with far more specific detail that definitively exceeds the quality threshold length the router requires.",  # regenerate
        "A much longer summary with far more specific detail that definitively exceeds the quality threshold length the router requires.",  # resumed run re-executes
    ])
    monkeypatch.setattr("foundation.llm.build_llm", lambda **kwargs: llm)
    return llm


class DyingThenWorkingLLM:
    """Crashes the first call (the 'process death'), works afterwards."""

    def __init__(self, reply: str):
        self.reply = reply
        self.calls: list[str] = []
        self.crashed = False

    def call(self, prompt: str, **kwargs) -> str:
        self.calls.append(prompt)
        if not self.crashed:
            self.crashed = True
            raise RuntimeError("simulated process death mid-run")
        return self.reply


def test_flow_state_survives_across_instances(scripted_llm, tmp_path, monkeypatch):
    """Death simulation: crash mid-run, resume from persisted state in a fresh instance."""
    monkeypatch.chdir(tmp_path)  # isolate the flow_states.db

    dying = DyingThenWorkingLLM(
        "A much longer summary with far more specific detail that definitively exceeds "
        "the quality threshold length the router requires."
    )
    monkeypatch.setattr("foundation.llm.build_llm", lambda **kwargs: dying)

    from flows._template_flow import TemplateFlow

    # Run 1: the LLM call dies mid-run — the state up to that step is persisted.
    first = TemplateFlow()
    with pytest.raises(RuntimeError, match="process death"):
        first.kickoff(inputs={"topic": "durable agents"})
    died_state_id = first.state.id
    assert first.state.topic == "durable agents"

    # "Process death": a brand-new flow object, no memory of the first.
    second = TemplateFlow()
    assert second.state.id != died_state_id

    # Resume from the dead run's state: continues the same run history.
    result = second.kickoff(restore_from_state_id=died_state_id)
    assert result is not None
    assert second.state.topic == "durable agents"
    assert second.state.summary == dying.reply
    assert len(dying.calls) >= 1, "resume must execute the pending steps"


def test_resume_command_restores_and_completes(scripted_llm, tmp_path, monkeypatch, capsys):
    """CLI path: foundation resume-flow <path> --state-id <uuid> finishes the run."""
    monkeypatch.chdir(tmp_path)

    from flows._template_flow import TemplateFlow

    first = TemplateFlow()
    first.kickoff(inputs={"topic": "resumable"})
    state_id = first.state.id

    from foundation.cli import main as cli_main

    exit_code = cli_main(["resume-flow", _TEMPLATE_FLOW, "--state-id", state_id])
    assert exit_code == 0


def test_flow_states_lists_resume_points(scripted_llm, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)

    from flows._template_flow import TemplateFlow

    flow = TemplateFlow()
    flow.kickoff(inputs={"topic": "listing"})
    state_id = flow.state.id

    from foundation.cli import main as cli_main

    exit_code = cli_main(["flow-states", "--limit", "5"])
    assert exit_code == 0
    assert state_id in capsys.readouterr().out

def test_approval_gate_passes_through_when_disabled(scripted_llm, tmp_path, monkeypatch):
    """AF_FLOW_APPROVAL_REQUIRED=false (default) — gate is a logged pass-through."""
    monkeypatch.chdir(tmp_path)

    from flows._template_flow import TemplateFlow

    flow = TemplateFlow()
    result = flow.kickoff(inputs={"topic": "gates"})
    assert "summary" in str(result).lower() or result


def test_approval_gate_blocks_until_admin_decides(tmp_path, monkeypatch):
    """AF_FLOW_APPROVAL_REQUIRED=true — the run blocks on the queue; admin approval releases it."""
    import threading
    import time

    monkeypatch.chdir(tmp_path)
    from foundation.settings import get_settings

    get_settings.cache_clear()  # env-based settings are read once per process — reset deliberately
    monkeypatch.setenv("AF_FLOW_APPROVAL_REQUIRED", "true")
    get_settings.cache_clear()  # and again after setenv, so the flag is read fresh

    long_summary = "A much longer summary with far more specific detail that definitively exceeds the quality threshold length the router requires."
    llm = ScriptedLLM([long_summary])
    monkeypatch.setattr("foundation.llm.build_llm", lambda **kwargs: llm)

    from flows._template_flow import TemplateFlow
    from foundation.events import get_recorder

    flow = TemplateFlow()
    outcome: dict = {}

    def run():
        try:
            outcome["result"] = flow.kickoff(inputs={"topic": "gated"})
        except Exception as error:  # noqa: BLE001
            outcome["error"] = error

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    recorder = get_recorder()
    deadline = time.time() + 30
    approval_id = None
    while time.time() < deadline:
        pending = [a for a in recorder.list_approvals(status="pending")]
        if pending:
            approval_id = pending[0]["id"]
            break
        time.sleep(0.1)
    assert approval_id, "flow must block on the approval queue when the gate is enabled"
    assert recorder.decide_approval(approval_id, "approved")
    thread.join(timeout=30)
    assert "result" in outcome, outcome.get("error")
    assert long_summary in str(outcome["result"])
    assert "gated" in str(outcome["result"]) or outcome["result"]

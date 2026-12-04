"""Copy-me template flow. Demonstrates every required pattern:

- Structured Pydantic state (Foundation Flow[TemplateFlowState])
- @start / @listen chain with a bare LLM call (no agent overhead for cheap steps)
- @router conditional branching (Literal labels are required for flow.plot())
- @persist class-level state persistence (SQLite) enabling replay/debugging
- Cancel check between steps (admin kill-switch)
- Structured logging + approval gate hook
"""

from __future__ import annotations

from typing import Literal

import structlog
from crewai.flow.flow import Flow, listen, router, start
from crewai.flow.persistence import persist

from foundation import llm as foundation_llm  # late binding: tests patch foundation.llm.build_llm
from foundation.control import ensure_not_cancelled
from foundation.state import TemplateFlowState

log = structlog.get_logger(__name__)

MAX_REGENERATIONS = 2  # bounded regeneration: retry at most this many times, then escalate


class RunRejected(Exception):
    """A human approval gate rejected the run — recorded, not retried."""


@persist()
class TemplateFlow(Flow[TemplateFlowState]):
    @start()
    def collect_topic(self) -> str:
        log.info("flow_step", step="collect_topic", topic=self.state.topic)
        if not self.state.topic:
            self.state.topic = "CrewAI"
        return self.state.topic

    @listen(collect_topic)
    def summarize(self, topic: str) -> str:
        ensure_not_cancelled(self.state.id)  # admin kill-switch check
        llm = foundation_llm.build_llm()
        summary = llm.call(f"Summarize what {topic} is in two sentences.")
        self.state.summary = summary
        # Cheap local routing rule instead of another LLM call: efficiency first.
        self.state.quality = "high" if len(summary) > 120 else "low"
        log.info("flow_step", step="summarize", quality=self.state.quality, length=len(summary))
        return summary

    @listen("accept")
    def approval_gate(self) -> str:
        """Human approval before the consequential step — when enabled.

        With AF_FLOW_APPROVAL_REQUIRED=false (default, offline-friendly) this
        passes through and logs the skip. With it true, the run blocks on the
        admin approval queue (request → admin decides → wait_for_approval);
        a rejection raises RunRejected and the run records it. The gate is a
        pass-through that demonstrates the pattern every client flow copies.
        """
        from foundation.events import get_recorder
        from foundation.settings import get_settings

        if not get_settings().flow_approval_required:
            log.info("approval_gate_skipped", reason="AF_FLOW_APPROVAL_REQUIRED=false")
            return self.state.summary
        recorder = get_recorder()
        approval_id = recorder.request_approval(
            None, f"Approve summary for topic '{self.state.topic}'?"
        )
        log.info("approval_requested", approval_id=approval_id)
        decision = recorder.wait_for_approval(approval_id)
        log.info("approval_decided", approval_id=approval_id, decision=decision)
        if decision != "approved":
            raise RunRejected(f"Summary for '{self.state.topic}' was not approved ({decision})")
        return self.state.summary

    @listen(approval_gate)
    def finish(self) -> str:
        log.info("flow_finished", topic=self.state.topic)
        return self.state.summary

    @router(summarize)
    def route_quality(self) -> Literal["accept", "regenerate"]:
        """Accept, or regenerate — bounded: at the retry cap, ship flagged for review."""
        if self.state.quality == "high":
            return "accept"
        if self.state.regenerate_attempts >= MAX_REGENERATIONS:
            log.warning("regenerate_cap_reached", attempts=self.state.regenerate_attempts)
            return "accept"  # bounded: never loop, never silently ship garbage
        return "regenerate"

    @listen("regenerate")
    def redo_summary(self) -> str:
        ensure_not_cancelled(self.state.id)
        self.state.regenerate_attempts += 1
        llm = foundation_llm.build_llm(temperature=0.3)  # colder retry
        self.state.summary = llm.call(
            f"Summarize what {self.state.topic} is in two sentences. Be specific."
        )
        self.state.quality = "high" if len(self.state.summary) > 120 else "low"
        log.info(
            "flow_step",
            step="regenerate",
            attempt=self.state.regenerate_attempts,
            quality=self.state.quality,
        )
        return self.state.summary

    @router(redo_summary)
    def route_after_redo(self) -> Literal["accept", "regenerate"]:
        """A regenerated summary re-enters quality control — the loop stays closed."""
        return self.route_quality()


def kickoff() -> str:
    flow = TemplateFlow()
    return str(flow.kickoff())


def plot(filename: str = "template_flow") -> None:
    TemplateFlow().plot(filename)


if __name__ == "__main__":
    print(kickoff())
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
from pydantic import BaseModel

from foundation.control import ensure_not_cancelled
from foundation.llm import build_llm
from foundation.state import TemplateFlowState

log = structlog.get_logger(__name__)


@persist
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
        llm = build_llm()
        summary = llm.call(f"Summarize what {topic} is in two sentences.")
        self.state.summary = summary
        # Cheap local routing rule instead of another LLM call: efficiency first.
        self.state.quality = "high" if len(summary) > 120 else "low"
        log.info("flow_step", step="summarize", quality=self.state.quality, length=len(summary))
        return summary

    @router(summarize)
    def route_quality(self) -> Literal["accept", "regenerate"]:
        return "accept" if self.state.quality == "high" else "regenerate"

    @listen("accept")
    def finish(self) -> str:
        log.info("flow_finished", topic=self.state.topic)
        return self.state.summary

    @listen("regenerate")
    def regenerate(self) -> str:
        ensure_not_cancelled(self.state.id)
        llm = build_llm(temperature=0.3)  # colder retry
        self.state.summary = llm.call(
            f"Summarize what {self.state.topic} is in two sentences. Be specific."
        )
        log.info("flow_step", step="regenerate")
        return self.state.summary


def kickoff() -> str:
    flow = TemplateFlow()
    return str(flow.kickoff())


def plot(filename: str = "template_flow") -> None:
    TemplateFlow().plot(filename)


if __name__ == "__main__":
    print(kickoff())
"""Real-world pipeline: Flow orchestrating a crew + a bare LLM step + persistence.

Data flow (all validated):
  inputs -> research crew (crew.jsonc) -> polished summary (LLM.call)
         -> PipelineState persisted to SQLite, output printed.
"""

from __future__ import annotations

from pathlib import Path

import structlog
from crewai.flow.flow import Flow, listen, start
from crewai.flow.persistence import persist

from foundation.control import ensure_not_cancelled
from foundation.llm import build_llm
from foundation.state import PipelineState

log = structlog.get_logger(__name__)

_RESEARCH_CREW = Path(__file__).parent.parent / "crews" / "research_crew" / "crew.jsonc"


@persist()
class ResearchPipeline(Flow[PipelineState]):
    @start()
    def prepare(self) -> dict[str, str]:
        ensure_not_cancelled(self.state.id)
        log.info("pipeline_prepare", topic=self.state.topic)
        return {"topic": self.state.topic or "AI Agents"}

    @listen(prepare)
    def run_research_crew(self, inputs: dict[str, str]) -> str:
        from crewai.project import load_crew

        from foundation.governance import govern_crew

        crew, default_inputs = load_crew(_RESEARCH_CREW)
        gov = govern_crew(crew, crew_path=_RESEARCH_CREW, run_id=self.state.id)
        log.info(
            "pipeline_crew_governed",
            agents=gov["agents"],
            tools_governed=gov["tools_governed"],
            tools_denied=gov["tools_denied"],
        )
        result = crew.kickoff(inputs={**default_inputs, **inputs})
        self.state.crew_report = str(getattr(result, "raw", result))
        log.info("pipeline_crew_done", chars=len(self.state.crew_report))
        return self.state.crew_report

    @listen(run_research_crew)
    def polish(self, report: str) -> str:
        ensure_not_cancelled(self.state.id)
        llm = build_llm()
        self.state.polished = str(
            llm.call(f"Polish this report into crisp markdown. Keep all sources:\n\n{report}")
        )
        log.info("pipeline_polished", chars=len(self.state.polished))
        return self.state.polished


def kickoff(topic: str = "AI Agents") -> str:
    flow = ResearchPipeline()
    return str(flow.kickoff(inputs={"topic": topic}))


if __name__ == "__main__":
    print(kickoff())
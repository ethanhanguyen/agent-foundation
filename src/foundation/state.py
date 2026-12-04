"""Shared Pydantic models: the data contracts flowing between crews, flows, and admin.

Every structured payload crossing a boundary is declared here so data flow is
explicit and validated — nothing arrives as an untyped string by accident.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class ResearchInput(BaseModel):
    """Input contract for research crews."""

    topic: str = Field(min_length=1)
    max_items: int = Field(default=5, ge=1, le=50)


class Finding(BaseModel):
    source_url: str
    claim: str
    confidence: str = Field(default="medium", pattern="^(high|medium|low)$")


class ResearchReport(BaseModel):
    """Output contract of the research crew (reference model for builders)."""

    title: str
    summary: str
    findings: list[Finding] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Objective-driven loops (reference models — see docs/SCENARIOS.md "cycle steering")
# ---------------------------------------------------------------------------


class Goal(BaseModel):
    """One business objective the loop is evaluated against. Owner-owned input."""

    name: str
    kpi: str                    # the measurable, e.g. "weekly signups"
    target: str                 # human-phrased target, e.g. ">=20/week"
    measurement: str            # where the number comes from


class GoalStatus(BaseModel):
    """One goal's actual-vs-target reading for a cycle."""

    goal: str
    kpi: str
    actual: str                 # "" when unmeasurable this cycle
    target: str
    status: str = Field(pattern="^(on_track|off_track|no_data)$")


class TemplateFlowState(BaseModel):
    """State contract for flows/_template_flow.py. Flow adds a unique `id` itself."""

    topic: str = ""
    summary: str = ""
    quality: str = "unknown"  # high | low — router reads this
    approved: bool | None = None
    regenerate_attempts: int = 0  # bounded regeneration: quality retry cap


class PipelineState(BaseModel):
    """State contract for flows/pipeline.py (crew → LLM polish → persist)."""

    topic: str = ""
    crew_report: str = ""
    polished: str = ""
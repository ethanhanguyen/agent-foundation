"""Admin console API: runs, tool failures, approvals, kill-switch, kickoff.

Auth note: binds to AF_ADMIN_HOST (default loopback). For cloud deployment put
an authenticating reverse proxy in front — the API itself is unauthenticated.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from foundation import control
from foundation.events import EventRecorder, get_recorder
from foundation.logging import get_logger

log = get_logger(__name__)

_UI_PATH = "admin/ui/index.html"


class Decision(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    note: str | None = None


class KickoffBody(BaseModel):
    kind: str = Field(pattern="^(crew|flow)$")
    path: str
    inputs: dict[str, Any] = Field(default_factory=dict)


def create_app(recorder: EventRecorder | None = None) -> FastAPI:
    store = recorder or get_recorder()
    app = FastAPI(title="agent-foundation admin", docs_url="/api/docs")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(_UI_PATH)

    @app.get("/api/runs")
    def runs(limit: int = 50) -> list[dict[str, Any]]:
        return store.list_runs(limit=limit)

    @app.get("/api/runs/{run_id}")
    def run_detail(run_id: str) -> dict[str, Any]:
        run = store.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="run not found")
        run["tool_failures"] = store.list_tool_failures(run_id=run_id)
        return run

    @app.get("/api/failures")
    def failures(run_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        return store.list_tool_failures(run_id=run_id, limit=limit)

    @app.get("/api/approvals")
    def approvals(status: str | None = None) -> list[dict[str, Any]]:
        return store.list_approvals(status=status)

    @app.post("/api/approvals/{approval_id}/decide")
    def decide(approval_id: str, body: Decision) -> dict[str, Any]:
        decided = store.decide_approval(approval_id, body.decision, body.note)
        if not decided:
            raise HTTPException(status_code=409, detail="approval not pending")
        return {"id": approval_id, "status": body.decision}

    @app.post("/api/runs/{run_id}/kill")
    def kill(run_id: str) -> dict[str, Any]:
        run = store.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="run not found")
        if run["status"] != "running":
            raise HTTPException(status_code=409, detail=f"run already {run['status']}")
        if control.is_cancelled(run_id):
            raise HTTPException(status_code=409, detail="cancel already requested")
        control.request_cancel(run_id)
        return {"run_id": run_id, "cancel_requested": True}

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
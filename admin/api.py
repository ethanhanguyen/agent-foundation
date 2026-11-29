"""Admin console API: runs, tool failures, approvals, kill-switch, kickoff, retry, store.

Auth note: binds to AF_ADMIN_HOST (default loopback). For cloud deployment put
an authenticating reverse proxy in front — the API itself is unauthenticated.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from foundation import control
from foundation.events import EventRecorder, get_recorder
from foundation.logging import get_logger

log = get_logger(__name__)

_UI_PATH = "admin/ui/index.html"
_REPO_ROOT = Path(__file__).resolve().parents[1]

# Retry mapping: recorded run name → launchable path (flows keep class names,
# crews are keyed by directory). Unknown names are rejected, never guessed.
_FLOW_PATHS = {
    "BuildFlow": "flows/build_flow.py",
    "EngineFlow": "flows/engine_flow.py",
    "IntakeFlow": "flows/intake_flow.py",
    "TemplateFlow": "flows/_template_flow.py",
}


class Decision(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    note: str | None = None


class KickoffBody(BaseModel):
    kind: str = Field(pattern="^(crew|flow)$")
    path: str
    inputs: dict[str, Any] = Field(default_factory=dict)


def _validate_launch_path(kind: str, path: str) -> Path:
    """Only repo-owned flow scripts and crew configs may be launched."""
    candidate = (_REPO_ROOT / path).resolve()
    within = candidate.is_relative_to(_REPO_ROOT)
    ok = (
        within
        and candidate.exists()
        and (
            (kind == "flow" and candidate.suffix == ".py" and "flows" in candidate.parts)
            or (kind == "crew" and candidate.suffix == ".jsonc" and "crews" in candidate.parts)
        )
    )
    if not ok:
        raise HTTPException(status_code=400, detail=f"invalid {kind} path: {path}")
    return candidate


def _spawn(kind: str, path: str, inputs: dict[str, Any]) -> dict[str, Any]:
    """Launch run-flow/run-crew as a detached subprocess; its own run lands in runs."""
    resolved = _validate_launch_path(kind, path)
    command = [sys.executable, "-m", "foundation.cli", f"run-{kind}", str(resolved)]
    if inputs:
        command += ["--inputs", json.dumps(inputs)]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    log_path = _REPO_ROOT / "data" / f"kickoff-{kind}-{stamp}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("ab") as handle:
        subprocess.Popen(  # noqa: S603 - argv list, validated path, loopback-only API
            command, cwd=_REPO_ROOT, stdout=handle, stderr=handle,
            start_new_session=True,
        )
    log.info("kickoff_spawned", kind=kind, path=str(resolved), log=str(log_path))
    return {"queued": True, "kind": kind, "path": str(resolved), "log": str(log_path)}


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

    @app.get("/api/events")
    def events(run_id: str | None = None, limit: int = 60) -> list[dict[str, Any]]:
        return store.list_events(run_id=run_id, limit=limit)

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

    @app.post("/api/kickoff")
    def kickoff(body: KickoffBody) -> dict[str, Any]:
        return _spawn(body.kind, body.path, body.inputs)

    @app.post("/api/runs/{run_id}/retry")
    def retry(run_id: str) -> dict[str, Any]:
        run = store.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="run not found")
        kind = run["kind"]
        name = run["name"]
        if kind == "flow":
            path = _FLOW_PATHS.get(name)
            if path is None:
                raise HTTPException(status_code=404, detail=f"no known flow path for '{name}'")
        else:
            path = f"crews/{name}/crew.jsonc"
        try:
            inputs = json.loads(run["inputs_json"] or "{}")
        except json.JSONDecodeError:
            inputs = {}
        return _spawn(kind, path, inputs)

    @app.get("/api/store")
    def kv(key: str | None = None, namespace: str | None = None) -> dict[str, Any]:
        from tools.store import store_get, store_list

        if key:
            value = store_get(key)
            if value is None:
                raise HTTPException(status_code=404, detail="key not found")
            return {"key": key, "value": value}
        return {"keys": store_list(namespace or "")}

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
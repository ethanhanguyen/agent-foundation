"""Admin API tests (offline)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from foundation.events import EventRecorder


@pytest.fixture
def client(tmp_path: Path):
    from admin.api import create_app

    store = EventRecorder(db_path=tmp_path / "admin.db")
    app = create_app(store)
    with TestClient(app) as test_client:
        yield test_client, store
    store.close()


def test_health(client) -> None:
    test_client, _ = client
    assert test_client.get("/api/health").json() == {"status": "ok"}


def test_run_feed_and_kill(client) -> None:
    test_client, store = client
    run_id = store.start_run("crew", "demo", {})
    runs = test_client.get("/api/runs").json()
    assert runs[0]["run_id"] == run_id
    response = test_client.post(f"/api/runs/{run_id}/kill")
    assert response.status_code == 200
    # second kill conflicts (already flagged)
    assert test_client.post(f"/api/runs/{run_id}/kill").status_code == 409
    # unknown run 404s
    assert test_client.post("/api/runs/nope/kill").status_code == 404


def test_approval_decide_endpoint(client) -> None:
    test_client, store = client
    approval_id = store.request_approval("r1", "ok?")
    response = test_client.post(
        f"/api/approvals/{approval_id}/decide", json={"decision": "approved", "note": "go"}
    )
    assert response.status_code == 200
    # already decided -> conflict
    assert (
        test_client.post(
            f"/api/approvals/{approval_id}/decide", json={"decision": "rejected"}
        ).status_code
        == 409
    )
    # invalid decision -> validation error
    assert (
        test_client.post(f"/api/approvals/{approval_id}/decide", json={"decision": "maybe"}).status_code
        == 422
    )
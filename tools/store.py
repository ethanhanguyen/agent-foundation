"""Generic namespaced key-value store tool backed by the foundation SQLite DB.

Flows use it programmatically (durable scratch state, snapshots, run logs);
crew agents may reference it when a task must persist something durably.
One tool, no per-app store implementations — apps just use key namespaces.
"""

from __future__ import annotations

import sqlite3
import time
from typing import Any

import structlog
from crewai.tools import BaseTool
from pydantic import BaseModel, Field

from foundation.settings import get_settings
from tools.registry import register

log = structlog.get_logger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS kv_store (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL,
  updated_at REAL NOT NULL
)
"""


class StoreInput(BaseModel):
    """Input schema for the store tool."""

    action: str = Field(pattern="^(get|set|list|delete)$", description="Operation.")
    key: str = Field(default="", description="Key to operate on (required for get/set/delete).")
    namespace: str = Field(
        default="", description="Optional namespace filter for 'list' (prefix match)."
    )
    value: str = Field(default="", description="Value to store (required for 'set').")


class StoreResult(BaseModel):
    """Typed output: the agent receives this as JSON."""

    ok: bool
    action: str
    key: str = ""
    value: str = ""
    keys: list[str] = Field(default_factory=list)


def _connect() -> sqlite3.Connection:
    settings = get_settings()
    settings.ensure_dirs()
    conn = sqlite3.connect(str(settings.database_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


class StoreTool(BaseTool):
    name: str = "store"
    description: str = (
        "Durable key-value store (get/set/list/delete). Use to persist and recall "
        "structured state such as plan snapshots or run logs."
    )
    args_schema: type[BaseModel] = StoreInput

    def _run(self, action: str, key: str = "", namespace: str = "", value: str = "") -> Any:
        try:
            with _connect() as conn:
                if action == "set":
                    if not key:
                        raise ValueError("'set' requires a key")
                    conn.execute(
                        "INSERT INTO kv_store (key, value, updated_at) VALUES (?, ?, ?)"
                        " ON CONFLICT(key) DO UPDATE SET value=excluded.value,"
                        " updated_at=excluded.updated_at",
                        (key, value, time.time()),
                    )
                    log.info("store_set", key=key, chars=len(value))
                    return StoreResult(ok=True, action=action, key=key, value=value)
                if action == "get":
                    row = conn.execute(
                        "SELECT value FROM kv_store WHERE key=?", (key,)
                    ).fetchone()
                    result = StoreResult(
                        ok=row is not None, action=action, key=key,
                        value=row["value"] if row else "",
                    )
                    log.info("store_get", key=key, found=row is not None)
                    return result
                if action == "list":
                    prefix = f"{namespace}%" if namespace else "%"
                    rows = conn.execute(
                        "SELECT key FROM kv_store WHERE key LIKE ? ORDER BY key", (prefix,)
                    ).fetchall()
                    keys = [str(r["key"]) for r in rows]
                    log.info("store_list", namespace=namespace, count=len(keys))
                    return StoreResult(ok=True, action=action, keys=keys)
                if action == "delete":
                    if not key:
                        raise ValueError("'delete' requires a key")
                    conn.execute("DELETE FROM kv_store WHERE key=?", (key,))
                    log.info("store_delete", key=key)
                    return StoreResult(ok=True, action=action, key=key)
                raise ValueError(f"Unknown action '{action}'")  # unreachable: schema-gated
        except (sqlite3.Error, ValueError) as error:
            from crewai.tools.tool_failure import ToolFailure

            log.error("store_failure", action=action, key=key, error=str(error))
            return ToolFailure(
                message=f"store {action} failed for key '{key}': {error}",
                code="store_error",
            )


def store_set(key: str, value: str) -> None:
    """Programmatic helper for flows (same table, no agent overhead)."""
    with _connect() as conn:
        conn.execute(
            "INSERT INTO kv_store (key, value, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
            (key, value, time.time()),
        )


def store_get(key: str) -> str | None:
    """Programmatic helper for flows. Returns None when the key is absent."""
    with _connect() as conn:
        row = conn.execute("SELECT value FROM kv_store WHERE key=?", (key,)).fetchone()
    return str(row["value"]) if row else None


def store_list(namespace: str) -> list[str]:
    """Programmatic helper for flows."""
    with _connect() as conn:
        rows = conn.execute(
            "SELECT key FROM kv_store WHERE key LIKE ? ORDER BY key", (f"{namespace}%",)
        ).fetchall()
    return [str(r["key"]) for r in rows]


# Flow-facing tool: registered as internal (used programmatically, not by crew configs).
register("store", StoreTool, internal=True)
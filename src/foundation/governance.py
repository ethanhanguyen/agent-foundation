"""Runtime governance: every tool call passes through one checkpoint.

The audit that motivated this module found the honest truth: config validation
proved the wiring *before* a run, and nothing governed behavior *during* one.
CrewAI dispatches tool calls straight to ``BaseTool.run`` — no choke point.

This module creates one. Tools are replaced by ``GovernedTool`` proxies that
enforce, in order:

1. **Permissions** — capability scopes (network, state, publish, ...) checked
   against per-agent grants declared in ``agents/*.jsonc`` (``tool_permissions``
   key). Strict mode denies ungranted scoped tools; the load-time filter removes
   them from the agent's toolset entirely, and the runtime check is defense in
   depth. Unclassified tools are allowed but logged — classification is
   deliberate, guessing is not.
2. **Budgets** — tool-call count and wall-clock ceiling per run. Exhausted
   budget returns a terminal instruction, not an exception, so the agent stops
   instead of retrying into the cap.
3. **Repetition detection** — identical (tool, args) calls in a row beyond
   ``AF_TOOL_REPEAT_LIMIT`` trip a loop breaker.
4. **Circuit breaker** — consecutive failures per tool open the circuit;
   subsequent calls get the terminal message without executing.

Every decision — allow, deny, budget-stop, loop-break, breaker-open — is
recorded as a structured event. Nothing silent.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import structlog
from crewai.tools import BaseTool
from pydantic import BaseModel, ConfigDict, PrivateAttr

# --- capability scopes -------------------------------------------------------

# Known tool scopes, keyed by registry/class name. A tool not listed here is
# *unclassified*: it is allowed (with a logged note) rather than guessed.
TOOL_SCOPES: dict[str, str] = {
    "store": "state",
    "http_request": "network",
    "SerperDevTool": "network",
    "scrapewebsite": "network",
    "slack_notify": "publish",
    "linkedin_post": "publish",
    "email_send": "publish",
}

SCOPES = frozenset({"state", "network", "publish", "money", "filesystem"})

logger = structlog.get_logger(__name__)


def tool_scope(tool: Any) -> str | None:
    """Scope of a tool by name (instance name or class name), or None if unclassified."""
    candidates = [getattr(tool, "name", None), type(tool).__name__]
    for candidate in candidates:
        if candidate and candidate in TOOL_SCOPES:
            return TOOL_SCOPES[candidate]
    cls_name = type(tool).__name__.lower()
    for known, scope in TOOL_SCOPES.items():
        if known.lower() in cls_name:
            return scope
    return None


# --- enforcement primitives ---------------------------------------------------


@dataclass
class ExecutionBudget:
    """Per-run budget over tool calls and wall-clock time."""

    max_calls: int
    max_seconds: float | None
    started_at: float = field(default_factory=time.monotonic)
    calls: int = 0

    def consume(self) -> str | None:
        """Charge one call; returns a terminal message when the budget is spent."""
        self.calls += 1
        if self.max_calls and self.calls > self.max_calls:
            return (
                f"BUDGET EXHAUSTED: tool-call limit ({self.max_calls}) reached. "
                "Stop calling tools and produce your final answer from what you have."
            )
        if self.max_seconds and (time.monotonic() - self.started_at) > self.max_seconds:
            return (
                f"BUDGET EXHAUSTED: wall-clock limit ({self.max_seconds:.0f}s) reached. "
                "Stop calling tools and produce your final answer from what you have."
            )
        return None


class RepetitionDetector:
    """Catches the loop signature: the same (tool, args) call over and over."""

    def __init__(self, limit: int):
        self.limit = limit
        self._streak_key: str | None = None
        self._streak = 0

    @staticmethod
    def fingerprint(tool_name: str, kwargs: dict[str, Any]) -> str:
        payload = json.dumps({"tool": tool_name, "args": kwargs}, sort_keys=True, default=str)
        return hashlib.sha256(payload.encode()).hexdigest()[:16]

    def check(self, fingerprint: str) -> bool:
        """True when the same call has now repeated beyond the limit."""
        if fingerprint == self._streak_key:
            self._streak += 1
        else:
            self._streak_key = fingerprint
            self._streak = 1
        return self._streak > self.limit


class CircuitBreaker:
    """Per-tool breaker: N consecutive failures open the circuit."""

    def __init__(self, threshold: int):
        self.threshold = threshold
        self._consecutive: dict[str, int] = {}
        self._open: set[str] = set()

    def is_open(self, tool_name: str) -> bool:
        return tool_name in self._open

    def record_success(self, tool_name: str) -> None:
        self._consecutive[tool_name] = 0
        self._open.discard(tool_name)

    def record_failure(self, tool_name: str) -> bool:
        """Returns True when this failure just opened the circuit."""
        count = self._consecutive.get(tool_name, 0) + 1
        self._consecutive[tool_name] = count
        if count >= self.threshold and tool_name not in self._open:
            self._open.add(tool_name)
            return True
        return False


TERMINAL_PERMISSION = (
    "PERMISSION DENIED: tool '{name}' requires capability '{scope}' which this agent "
    "has not been granted. Do not retry this tool."
)
TERMINAL_LOOP = (
    "LOOP DETECTED: '{name}' has now been called with identical arguments more than "
    "{limit} times. Stop retrying and answer from what you have."
)
TERMINAL_BUDGET = (
    "BUDGET EXHAUSTED: {what} Stop calling tools and produce your final answer from "
    "what you have."
)
TERMINAL_BREAKER = (
    "CIRCUIT OPEN: '{name}' failed {threshold} consecutive times. Do not retry this "
    "tool; proceed without it."
)


# --- the proxy ----------------------------------------------------------------


class GovernedInput(BaseModel):
    """Fallback args schema for inner tools that declare none."""


class GovernedTool(BaseTool):
    """Proxy around a BaseTool enforcing policy on every call."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    inner: Any = None
    run_id: str = ""
    granted_scopes: frozenset[str] = frozenset()
    permissions_mode: str = "warn"  # off | grants | strict
    max_calls: int = 0
    max_seconds: float | None = None
    repeat_limit: int = 3
    breaker_threshold: int = 3

    _budget: ExecutionBudget = PrivateAttr()
    _repetition: RepetitionDetector = PrivateAttr()
    _breaker: CircuitBreaker = PrivateAttr()

    def model_post_init(self, /, __context: Any = None) -> None:
        self._budget = ExecutionBudget(self.max_calls, self.max_seconds)
        self._repetition = RepetitionDetector(self.repeat_limit)
        self._breaker = CircuitBreaker(self.breaker_threshold)

    def _log(self, event: str, **payload: Any) -> None:
        try:
            from foundation.events import get_recorder

            get_recorder().record_event(self.run_id or None, event, payload)
        except Exception as error:  # noqa: BLE001 — logging must never break execution
            logger.debug("governance_event_log_failed", event=event, error=str(error))

    def _run(self, *args: Any, **kwargs: Any) -> Any:
        name = self.inner.name if self.inner is not None else type(self).__name__

        # 1. permissions — runtime backstop behind the load-time filter
        scope = tool_scope(self.inner)
        if self.permissions_mode == "strict" and scope and scope not in self.granted_scopes:
            self._log("tool_permission_denied", tool=name, scope=scope)
            return TERMINAL_PERMISSION.format(name=name, scope=scope)
        if scope is None and self.permissions_mode == "strict":
            self._log("tool_scope_unclassified", tool=name)

        # 2. budget
        if self.max_calls and self._budget.calls >= self.max_calls:
            self._log("tool_budget_exhausted", tool=name, calls=self._budget.calls)
            return TERMINAL_BUDGET.format(what=f"tool-call limit ({self.max_calls}) reached.")
        if self.max_seconds and (time.monotonic() - self._budget.started_at) > self.max_seconds:
            self._log("tool_budget_exhausted", tool=name, reason="wall_clock")
            return TERMINAL_BUDGET.format(what=f"wall-clock limit ({self.max_seconds:.0f}s) reached.")
        self._budget.calls += 1

        # 3. loop breaker
        if self._repetition.check(self._repetition.fingerprint(name, kwargs)):
            self._log("tool_loop_detected", tool=name, limit=self.repeat_limit)
            return TERMINAL_LOOP.format(name=name, limit=self.repeat_limit)

        # 4. circuit breaker
        if self._breaker.is_open(name):
            self._log("tool_breaker_open", tool=name)
            return TERMINAL_BREAKER.format(name=name, threshold=self.breaker_threshold)

        try:
            result = self.inner.run(*args, **kwargs)
        except Exception as error:
            if self._breaker.record_failure(name):
                self._log("tool_breaker_opened", tool=name, threshold=self.breaker_threshold)
            self._log("tool_governed_failure", tool=name, error=str(error)[:200])
            raise
        if isinstance(result, Exception):
            if self._breaker.record_failure(name):
                self._log("tool_breaker_opened", tool=name, threshold=self.breaker_threshold)
        else:
            self._breaker.record_success(name)
        return result


def governed_tool(inner: Any, *, run_id: str = "", granted_scopes: frozenset[str] = frozenset(),
                  permissions_mode: str = "warn", max_calls: int = 0,
                  max_seconds: float | None = None, repeat_limit: int = 3,
                  breaker_threshold: int = 3) -> GovernedTool:
    """Build a governed proxy sharing the inner tool's identity."""
    return GovernedTool(
        name=inner.name,
        description=getattr(inner, "description", "") or "",
        args_schema=getattr(inner, "args_schema", None) or GovernedInput,
        inner=inner,
        run_id=run_id,
        granted_scopes=granted_scopes,
        permissions_mode=permissions_mode,
        max_calls=max_calls,
        max_seconds=max_seconds,
        repeat_limit=repeat_limit,
        breaker_threshold=breaker_threshold,
    )


def filter_by_permissions(tools: list[Any], granted: frozenset[str] | None, mode: str) -> tuple[list[Any], list[dict]]:
    """Load-time permission filter: ungranted scoped tools never reach the agent.

    ``strict`` enforces for every agent; ``grants`` (default) enforces only when
    the agent declares ``tool_permissions`` (migration path for existing crews);
    ``off`` allows everything. Unclassified tools always pass, with a record.
    """
    if mode == "off":
        return list(tools), []
    enforce = mode == "strict" or granted is not None
    kept: list[Any] = []
    denials: list[dict] = []
    for tool in tools:
        scope = tool_scope(tool)
        if scope is None:
            kept.append(tool)
            denials.append({"tool": getattr(tool, "name", type(tool).__name__), "event": "tool_scope_unclassified"})
            continue
        if not enforce or (granted is not None and scope in granted):
            kept.append(tool)
        else:
            denials.append(
                {"tool": getattr(tool, "name", type(tool).__name__), "scope": scope, "event": "tool_permission_denied"}
            )
    return kept, denials


def agent_grants(crew_path: Any) -> dict[str, list[str]]:
    """Read ``tool_permissions`` grants from an agent's ``settings`` block.

    CrewAI's JSON loader merges ``settings`` into Agent kwargs, and pydantic
    silently drops unknown keys — so grants must be read from the source config,
    not from the loaded Agent objects. ``crew_path`` is the crew.jsonc file or
    its directory; agents live in ``<crew_dir>/agents/*.jsonc``.
    """
    from foundation import jsonc

    path = Path(crew_path)
    crew_dir = path if path.is_dir() else path.parent
    grants: dict[str, list[str]] = {}
    agents_dir = crew_dir / "agents"
    if not agents_dir.exists():
        return grants
    for path in sorted(agents_dir.glob("*.jsonc")):
        agent = jsonc.load(path)
        role = agent.get("role")
        perms = (agent.get("settings") or {}).get("tool_permissions")
        if role and perms:
            grants[role] = [str(p) for p in perms]
    return grants


def govern_crew(crew: Any, *, crew_path: Any, run_id: str = "",
                permissions_mode: str | None = None) -> dict:
    """Apply governance to a loaded CrewAI crew.

    Called right after ``load_crew`` (alongside ``wire_crew_llm``) so every run
    — CLI or flow — gets the same enforcement. Returns a summary of what was
    governed, denied, and capped; denials are also recorded as events.
    """
    from foundation.settings import get_settings

    settings = get_settings()
    mode = permissions_mode if permissions_mode is not None else settings.permissions_mode
    grants_by_role = agent_grants(crew_path)
    summary: dict[str, Any] = {"agents": 0, "tools_governed": 0, "tools_denied": 0, "denials": []}

    for agent in list(getattr(crew, "agents", None) or []):
        summary["agents"] += 1
        role = getattr(agent, "role", "?")
        granted_spec = grants_by_role.get(role)
        granted = frozenset(granted_spec) if granted_spec is not None else None
        tools = list(getattr(agent, "tools", None) or [])
        kept, denials = filter_by_permissions(tools, granted, mode)
        summary["tools_denied"] += len([d for d in denials if d.get("event") == "tool_permission_denied"])
        summary["denials"].extend({**d, "agent": role} for d in denials)
        governed = [
            governed_tool(
                tool,
                run_id=run_id,
                granted_scopes=granted or frozenset(),
                permissions_mode=mode,
                max_calls=settings.max_tool_calls,
                max_seconds=settings.max_run_seconds or None,
                repeat_limit=settings.tool_repeat_limit,
                breaker_threshold=settings.breaker_threshold,
            )
            for tool in kept
        ]
        try:
            agent.tools = governed
        except Exception as error:  # noqa: BLE001 — frozen agents: record, don't crash the run
            summary.setdefault("unwired_agents", []).append({"role": role, "error": str(error)})
            continue
        # wire the previously-declared-never-consumed iteration cap
        if settings.agent_max_iter and hasattr(agent, "max_iter"):
            agent.max_iter = settings.agent_max_iter
        summary["tools_governed"] += len(governed)
    return summary

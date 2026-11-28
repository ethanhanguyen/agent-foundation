"""Fail-fast startup validation: every run proves its own wiring first.

Checks (each logged, none silent):
1. Required env keys exist (settings.required_env_keys).
2. LLM provider API key present (best-effort by model prefix).
3. Every crew config parses (JSONC) and every tool reference resolves.
4. Registry coverage: no registered tool is unused; no referenced tool missing.
5. MCP HTTP servers respond.
6. Data directory + database are writable.

`validate()` returns (ok, problems). CLI exits non-zero on failure.
"""

from __future__ import annotations

import os
from pathlib import Path

import structlog

from foundation import jsonc
from foundation.io.http import request as http_request
from foundation.settings import get_settings

log = structlog.get_logger(__name__)

_CREWS_DIR = Path("crews")
_MCP_CONFIG = Path("mcp/servers.jsonc")


def _iter_crew_configs(base: Path) -> list[Path]:
    return sorted(base.glob("**/crew.jsonc")) if base.exists() else []


def _agent_tool_refs(crew_dir: Path) -> set[str]:
    refs: set[str] = set()
    agents_dir = crew_dir / "agents"
    if not agents_dir.exists():
        return refs
    for path in sorted(agents_dir.glob("*.jsonc")):
        try:
            agent = jsonc.load(path)
        except Exception as error:
            log.error("agent_config_unreadable", path=str(path), error=str(error))
            raise ValueError(f"Unreadable agent config {path}: {error}") from error
        for ref in agent.get("tools", []) or []:
            if isinstance(ref, str):
                refs.add(ref)
    return refs


def validate_mcp(check_http: bool = True) -> list[str]:
    """Validate MCP catalog config; optionally ping HTTP(S) endpoints."""
    problems: list[str] = []
    if not _MCP_CONFIG.exists():
        log.warning("mcp_config_missing", path=str(_MCP_CONFIG))
        return problems
    try:
        servers = jsonc.load(_MCP_CONFIG)
    except Exception as error:  # noqa: BLE001
        problems.append(f"MCP config unreadable: {_MCP_CONFIG}: {error}")
        return problems
    for server in servers.get("servers", []):
        if not server.get("enabled", False):
            log.debug("mcp_disabled_skipped", server=server.get("name"))
            continue
        name = server.get("name", "<unnamed>")
        if not server.get("transport"):
            problems.append(f"MCP server '{name}' missing 'transport'")
            continue
        if server["transport"] in ("sse", "streamable-http"):
            url = server.get("url")
            if not url:
                problems.append(f"MCP server '{name}' ({server['transport']}) missing 'url'")
            elif check_http:
                try:
                    response = http_request(url)
                    if response.status_code >= 500:
                        problems.append(f"MCP server '{name}' unhealthy: HTTP {response.status_code}")
                    else:
                        log.info("mcp_reachable", server=name, status=response.status_code)
                except Exception as error:  # noqa: BLE001
                    problems.append(f"MCP server '{name}' unreachable: {error}")
        else:  # stdio: validated by existence of command
            if not server.get("command"):
                problems.append(f"MCP server '{name}' (stdio) missing 'command'")
    return problems


def validate() -> tuple[bool, list[str]]:
    """Run all checks. Returns (ok, problems). Logs every problem."""
    settings = get_settings()
    problems: list[str] = []

    # 1. Required env keys
    for key in settings.required_env_keys:
        if not os.environ.get(key):
            problems.append(f"Required env key '{key}' is not set (AF_REQUIRED_ENV_KEYS)")

    # 2. LLM provider key (explicit AF_LLM_API_KEY wins; else provider env var)
    if not settings.llm_api_key:
        provider_key = settings.model_provider_env_key()
        if provider_key and not os.environ.get(provider_key):
            problems.append(
                f"LLM model '{settings.llm_model}' expects '{provider_key}' in environment"
                " (or set AF_LLM_API_KEY)"
            )

    # 3+4. Crew configs and tool wiring
    from tools.registry import coverage_report, resolve

    referenced: set[str] = set()
    for crew_path in _iter_crew_configs(_CREWS_DIR):
        try:
            jsonc.load(crew_path)
        except Exception as error:  # noqa: BLE001
            problems.append(f"Crew config unreadable: {crew_path}: {error}")
            continue
        try:
            refs = _agent_tool_refs(crew_path.parent)
        except ValueError as error:
            problems.append(str(error))
            continue
        referenced |= refs
        for ref in refs:
            try:
                resolve(ref)
                log.debug("tool_resolved", ref=ref, crew=str(crew_path))
            except KeyError as error:
                problems.append(f"{crew_path}: {error}")

    report = coverage_report(referenced)
    for name in report["missing"]:
        problems.append(f"Config references unregistered tool 'custom:{name}'")
    for name in report["unused"]:
        problems.append(f"Registered tool '{name}' is referenced by no config (dead code)")
    # 5. MCP servers
    problems.extend(validate_mcp())

    # 6. Writable data dir + db
    try:
        settings.ensure_dirs()
        probe = settings.data_dir / ".write_probe"
        probe.write_text("ok")
        probe.unlink()
    except OSError as error:
        problems.append(f"Data directory not writable ({settings.data_dir}): {error}")

    for problem in problems:
        log.error("validation_problem", problem=problem)
    if not problems:
        log.info("validation_passed", crews=len(_iter_crew_configs(_CREWS_DIR)))
    return (not problems, problems)
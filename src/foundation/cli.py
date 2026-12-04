"""CLI entrypoint: uv run foundation <command>

Commands:
  validate            fail-fast wiring check (env, configs, tools, MCP, storage)
  run-crew <path>     kick off a JSON-first crew, recorded + traced
  run-flow <path>     kick off a Flow class from a python file
  healthcheck-mcp     ping configured MCP servers
  serve-admin         start the admin console
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

from foundation.logging import configure_logging, get_logger, new_run_id
from foundation.settings import get_settings

# The installed console script does not include the repo root on sys.path;
# top-level packages (tools/, flows/, crews/, admin/, mcp/) live there.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

log = get_logger(__name__)


def _bootstrap() -> None:
    configure_logging()
    settings = get_settings()
    settings.export_crewai_env()
    from foundation.event_bus import attach_event_recorder
    from foundation.tracing import setup_tracing

    attach_event_recorder()
    setup_tracing()


def cmd_validate(_args: argparse.Namespace) -> int:
    from foundation.validate import validate

    ok, problems = validate()
    log.info("validate_done", ok=ok, problems=problems)
    return 0 if ok else 1


def cmd_run_crew(args: argparse.Namespace) -> int:
    from foundation import jsonc
    from foundation.control import RunCancelled
    from foundation.events import get_recorder
    from foundation.tracing import kickoff_span

    crew_path = Path(args.config)
    config = jsonc.load(crew_path)
    name = config.get("name", crew_path.stem)
    inputs: dict[str, Any] = json.loads(args.inputs) if args.inputs else {}

    recorder = get_recorder()
    run_id = new_run_id()
    recorder.start_run("crew", name, inputs)
    try:
        from crewai.project import load_crew

        from foundation.llm import wire_crew_llm

        with kickoff_span("crew", name):
            crew, default_inputs = load_crew(crew_path)
            wire_crew_llm(crew)
            from foundation.governance import govern_crew

            gov = govern_crew(crew, crew_path=crew_path, run_id=run_id)
            recorder.record_event(run_id, "crew_governed", gov)
            log.info(
                "crew_governed",
                run_id=run_id,
                agents=gov["agents"],
                tools_governed=gov["tools_governed"],
                tools_denied=gov["tools_denied"],
            )
            result = crew.kickoff(inputs={**default_inputs, **inputs})
        usage = getattr(result, "token_usage", None)
        usage_dict = dict(usage) if usage else None
        output = getattr(result, "raw", None) or str(result)
        recorder.finish_run(run_id, status="succeeded", output=output, token_usage=usage_dict)
        log.info("crew_output", run_id=run_id, output=output)
        return 0
    except RunCancelled:
        recorder.finish_run(run_id, status="cancelled")
        log.warning("crew_cancelled", run_id=run_id)
        return 130
    except Exception as error:  # noqa: BLE001 - recorded, then surfaced
        recorder.finish_run(run_id, status="failed", error=str(error))
        log.error("crew_failed", run_id=run_id, error=str(error))
        return 1


def cmd_run_flow(args: argparse.Namespace) -> int:
    from foundation.control import RunCancelled
    from foundation.events import get_recorder
    from foundation.tracing import kickoff_span

    flow_path = Path(args.flow)
    flow_class = _load_flow_class(flow_path)
    if flow_class is None:
        log.error("flow_class_not_found", path=str(flow_path), hint="Name the class *Flow")
        return 1

    inputs: dict[str, Any] = json.loads(args.inputs) if args.inputs else {}
    recorder = get_recorder()
    run_id = new_run_id()
    recorder.start_run("flow", flow_class.__name__, inputs)
    try:
        with kickoff_span("flow", flow_class.__name__):
            flow = flow_class()
            result = flow.kickoff(inputs=inputs or None)
        usage = getattr(flow, "usage_metrics", None)
        usage_dict = dict(usage) if usage else None
        output = getattr(result, "raw", None) or str(result)
        recorder.finish_run(run_id, status="succeeded", output=output, token_usage=usage_dict)
        log.info("flow_output", run_id=run_id, output=output)
        return 0
    except RunCancelled:
        recorder.finish_run(run_id, status="cancelled")
        log.warning("flow_cancelled", run_id=run_id)
        return 130
    except Exception as error:  # noqa: BLE001
        recorder.finish_run(run_id, status="failed", error=str(error))
        log.error("flow_failed", run_id=run_id, error=str(error))
        return 1


def _load_flow_class(flow_path: Path):
    spec = importlib.util.spec_from_file_location(flow_path.stem, flow_path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # CrewAI re-imports the module by name; keep the same object
    spec.loader.exec_module(module)
    for attr in vars(module).values():
        if isinstance(attr, type) and attr.__module__ == module.__name__ and attr.__name__.endswith("Flow"):
            return attr
    return None


def cmd_resume_flow(args: argparse.Namespace) -> int:
    """Resume a persisted flow run after a crash or kill — from checkpointed state.

    The flow's @persist snapshots survive process death; this command restores
    one and continues. The run is recorded as kind 'flow-resume' with the state
    id it resumed from, so the audit trail shows the death and the recovery.
    """
    from foundation.control import RunCancelled
    from foundation.events import get_recorder
    from foundation.tracing import kickoff_span

    flow_path = Path(args.flow)
    flow_class = _load_flow_class(flow_path)
    if flow_class is None:
        log.error("flow_class_not_found", path=str(flow_path), hint="Name the class *Flow")
        return 1

    recorder = get_recorder()
    run_id = new_run_id()
    recorder.start_run("flow-resume", flow_class.__name__, {"state_id": args.state_id})
    try:
        flow = flow_class()
        kwargs: dict[str, Any] = {"restore_from_state_id": args.state_id}
        # --checkpoint-id is accepted for CLI compatibility; CrewAI 1.15's
        # CheckpointConfig keys on restore_from rather than a bare id.
        if args.checkpoint_id:
            from crewai.state.checkpoint_config import CheckpointConfig

            kwargs["from_checkpoint"] = CheckpointConfig(restore_from=args.checkpoint_id)
        with kickoff_span("flow-resume", flow_class.__name__):
            result = flow.kickoff(**kwargs)
        usage = getattr(flow, "usage_metrics", None)
        usage_dict = dict(usage) if usage else None
        output = getattr(result, "raw", None) or str(result)
        recorder.finish_run(
            run_id, status="succeeded", output=output, token_usage=usage_dict,
        )
        log.info("flow_resumed", run_id=run_id, state_id=args.state_id, output=output)
        return 0
    except RunCancelled:
        recorder.finish_run(run_id, status="cancelled")
        return 130
    except Exception as error:  # noqa: BLE001
        recorder.finish_run(run_id, status="failed", error=str(error))
        log.error("flow_resume_failed", run_id=run_id, error=str(error))
        return 1


def cmd_flow_states(args: argparse.Namespace) -> int:
    """List persisted flow states so an operator can pick a resume point."""
    import sqlite3

    from crewai.flow.persistence import SQLiteFlowPersistence

    persistence = SQLiteFlowPersistence()
    conn = sqlite3.connect(persistence.db_path, timeout=5.0)
    try:
        rows = conn.execute(
            "SELECT flow_uuid, timestamp FROM flow_states ORDER BY timestamp DESC LIMIT ?",
            (args.limit,),
        ).fetchall()
    finally:
        conn.close()
    for flow_uuid, updated_at in rows:
        print(f"{flow_uuid}  {updated_at}")
    return 0


def cmd_healthcheck_mcp(_args: argparse.Namespace) -> int:
    from foundation.validate import validate_mcp

    problems = validate_mcp()
    for problem in problems:
        log.error("mcp_healthcheck_problem", problem=problem)
    log.info("mcp_healthcheck_done", ok=not problems)
    return 0 if not problems else 1


def cmd_serve_admin(args: argparse.Namespace) -> int:
    import uvicorn

    settings = get_settings()
    from admin.api import create_app

    app = create_app()
    host = args.host or settings.admin_host
    port = args.port or settings.admin_port
    log.info("admin_starting", host=host, port=port)
    uvicorn.run(app, host=host, port=port, log_config=None)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="foundation", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("validate").set_defaults(func=cmd_validate)

    crew = sub.add_parser("run-crew", help="Kick off a JSON-first crew")
    crew.add_argument("config", help="Path to crew.jsonc")
    crew.add_argument("--inputs", help="JSON inputs, e.g. '{\"topic\": \"AI Agents\"}'")
    crew.set_defaults(func=cmd_run_crew)

    flow = sub.add_parser("run-flow", help="Kick off a Flow class from a .py file")
    flow.add_argument("flow", help="Path to flow .py file containing a *Flow class")
    flow.add_argument("--inputs", help="JSON inputs for the flow state")
    flow.set_defaults(func=cmd_run_flow)

    resume = sub.add_parser("resume-flow", help="Resume a persisted flow run after a crash/kill")
    resume.add_argument("flow", help="Path to the flow .py file")
    resume.add_argument("--state-id", required=True, help="flow state uuid (see flow-states)")
    resume.add_argument("--checkpoint-id", default=None, help="optional checkpoint id within the state")
    resume.set_defaults(func=cmd_resume_flow)

    states = sub.add_parser("flow-states", help="List persisted flow state ids (resume points)")
    states.add_argument("--limit", type=int, default=20)
    states.set_defaults(func=cmd_flow_states)

    sub.add_parser("healthcheck-mcp").set_defaults(func=cmd_healthcheck_mcp)

    admin = sub.add_parser("serve-admin")
    admin.add_argument("--host")
    admin.add_argument("--port", type=int)
    admin.set_defaults(func=cmd_serve_admin)

    return parser


def main(argv: list[str] | None = None) -> int:
    configure_logging()
    args = build_parser().parse_args(list(sys.argv[1:] if argv is None else argv))
    _bootstrap()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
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
    spec = importlib.util.spec_from_file_location(flow_path.stem, flow_path)
    if spec is None or spec.loader is None:
        log.error("flow_load_failed", path=str(flow_path))
        return 1
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # CrewAI re-imports the module by name; keep the same object
    spec.loader.exec_module(module)

    flow_class = None
    for attr in vars(module).values():
        if isinstance(attr, type) and attr.__module__ == module.__name__ and attr.__name__.endswith("Flow"):
            flow_class = attr
            break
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

    sub.add_parser("healthcheck-mcp").set_defaults(func=cmd_healthcheck_mcp)

    admin = sub.add_parser("serve-admin")
    admin.add_argument("--host")
    admin.add_argument("--port", type=int)
    admin.set_defaults(func=cmd_serve_admin)

    return parser


def main() -> int:
    configure_logging()
    args = build_parser().parse_args()
    _bootstrap()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
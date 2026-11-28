"""Structured logging.

- structlog with JSON (cloud log-drain) or console rendering, chosen by settings.
- Every log line carries run_id and, when tracing is on, trace_id.
- CrewAI's internal stdlib logger is routed through the same formatter instead
  of fighting it (see crewAI issue #3197).
- Nothing logs silently: root logger owns all handlers; library loggers propagate.
"""

from __future__ import annotations

import logging
import sys
from contextvars import ContextVar

import structlog

from foundation.settings import get_settings

run_id_var: ContextVar[str | None] = ContextVar("run_id", default=None)

_CREWAI_LIBRARY = "crewai"

_NOISY_LIBRARIES = (_CREWAI_LIBRARY, "httpx", "httpcore", "urllib3", "asyncio")


def new_run_id() -> str:
    """Generate and bind a fresh run_id for this context. Returns it."""
    import uuid

    run_id = uuid.uuid4().hex[:12]
    run_id_var.set(run_id)
    return run_id


def _add_run_id(
    logger: logging.Logger, method: str, event_dict: structlog.types.EventDict
) -> structlog.types.EventDict:
    run_id = run_id_var.get()
    if run_id:
        event_dict["run_id"] = run_id
    return event_dict


def _add_trace_id(
    logger: logging.Logger, method: str, event_dict: structlog.types.EventDict
) -> structlog.types.EventDict:
    try:
        from opentelemetry import trace

        span = trace.get_current_span()
        ctx = span.get_span_context()
        if ctx and ctx.is_valid:
            event_dict["trace_id"] = trace.format_trace_id(ctx.trace_id)
            event_dict["span_id"] = trace.format_span_id(ctx.span_id)
    except Exception as error:  # tracing is optional, never break logging
        logging.getLogger(__name__).debug("trace_id_unavailable", exc_info=error)
    return event_dict


def configure_logging() -> None:
    """Idempotent global logging setup. Call once at process start."""
    settings = get_settings()
    level = getattr(logging, settings.log_level.upper(), logging.INFO)

    shared_processors: list[structlog.types.Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        _add_run_id,
        _add_trace_id,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    renderer: structlog.types.Processor
    if settings.log_json:
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(colors=sys.stderr.isatty())

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared_processors,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    # Libraries must propagate to root so nothing bypasses the formatter.
    for name in (*_NOISY_LIBRARIES, "uvicorn", "uvicorn.access", "uvicorn.error"):
        lib_logger = logging.getLogger(name)
        lib_logger.handlers.clear()
        lib_logger.propagate = True
    # CrewAI's internal Logger respects its own verbose flag; cap it at our level
    # so verbose=True agents don't spam above the configured threshold.
    logging.getLogger(_CREWAI_LIBRARY).setLevel(level)

    structlog.configure(
        processors=[*shared_processors, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str | None = None) -> structlog.types.FilteringBoundLogger:
    if name:
        return structlog.get_logger(name)
    return structlog.get_logger()
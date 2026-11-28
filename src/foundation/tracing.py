"""OpenTelemetry tracing setup. OTLP/HTTP export to any backend.

CrewAI already emits lifecycle spans; we add a parent span per kickoff and
make the endpoint purely configuration (swap Jaeger/Langfuse/Datadog via env).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import structlog

from foundation.settings import get_settings

log = structlog.get_logger(__name__)

_provider = None


def setup_tracing() -> bool:
    """Configure the global TracerProvider if an OTLP endpoint is set.

    Returns True when tracing is active. Never raises: tracing must not break runs.
    """
    global _provider
    settings = get_settings()
    if not settings.otel_exporter_otlp_endpoint:
        log.info("tracing_disabled", reason="AF_OTEL_EXPORTER_OTLP_ENDPOINT not set")
        return False
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        if _provider is not None:
            return True
        resource = Resource.create({"service.name": settings.otel_service_name})
        provider = TracerProvider(resource=resource)
        exporter = OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint)
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
        _provider = provider
        log.info("tracing_enabled", endpoint=settings.otel_exporter_otlp_endpoint)
        return True
    except Exception as error:  # noqa: BLE001 - observability must never break execution
        log.error("tracing_setup_failed", error=str(error))
        return False


@contextmanager
def kickoff_span(kind: str, name: str) -> Iterator[None]:
    """Parent span for a crew/flow kickoff. No-op when tracing is off."""
    if _provider is None:
        yield
        return
    from opentelemetry import trace

    tracer = trace.get_tracer("foundation")
    with tracer.start_as_current_span(f"{kind}.{name}") as span:
        try:
            yield
        except Exception as error:
            span.record_exception(error)
            from opentelemetry.trace import StatusCode

            span.set_status(StatusCode.ERROR, str(error))
            raise
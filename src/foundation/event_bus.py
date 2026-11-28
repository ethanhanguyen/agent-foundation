"""Subscribes CrewAI's event bus to the local store so nothing is silent.

Defensive by design: event class names vary across CrewAI versions. A missing
class is logged as a warning, never crashes a run.
"""

from __future__ import annotations

from typing import Any

import structlog

from foundation.events import EventRecorder, get_recorder

log = structlog.get_logger(__name__)


def attach_event_recorder(recorder: EventRecorder | None = None) -> list[str]:
    """Attach recorder handlers for known event types. Returns attached names."""
    store = recorder or get_recorder()
    try:
        from crewai.events.event_bus import crewai_event_bus
    except Exception as error:  # noqa: BLE001
        log.warning("event_bus_unavailable", error=str(error))
        return []

    attached: list[str] = []

    def _on_tool_failure(source: Any, event: Any) -> None:
        failure = getattr(event, "failure", None)
        store.record_tool_failure(
            store.current_run_id,
            getattr(event, "tool_name", "<unknown>"),
            code=str(getattr(failure, "code", "") or ""),
            reason=str(getattr(failure, "reason", "") or ""),
            message=str(getattr(failure, "message", "") or ""),
            policy=str(getattr(event, "policy", "") or ""),
        )

    try:
        from crewai.events import ToolFailureDetectedEvent

        crewai_event_bus.on(ToolFailureDetectedEvent)(_on_tool_failure)
        attached.append("ToolFailureDetectedEvent")
    except ImportError:
        log.warning("event_type_unavailable", event="ToolFailureDetectedEvent")

    # Full lifecycle capture, generically: any BaseEvent gets a raw record.
    # Wrapped so a malformed event can never break a run.
    try:
        from crewai.events.base_events import BaseEvent

        def _on_any(source: Any, event: BaseEvent) -> None:
            try:
                store.record_event(
                    store.current_run_id,
                    type(event).__name__,
                    {"fingerprint": str(getattr(event, "fingerprint", ""))},
                )
            except Exception as error:  # noqa: BLE001
                log.warning("event_record_failed", error=str(error))

        crewai_event_bus.on(BaseEvent)(_on_any)
        attached.append("BaseEvent(all)")
    except ImportError:
        log.warning("event_type_unavailable", event="BaseEvent")

    log.info("event_recorder_attached", events=attached)
    return attached
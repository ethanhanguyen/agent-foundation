"""Run cancellation via flag files. Admin writes a flag; flow steps check it.

Cooperative cancellation: a long-running flow polls between steps. The admin
kill-switch writes the flag; nothing else can interrupt a running step.
"""

from __future__ import annotations

from pathlib import Path

import structlog

from foundation.settings import get_settings

log = structlog.get_logger(__name__)


class RunCancelled(RuntimeError):
    """Raised when an admin killed the run."""


def _flag_path(run_id: str) -> Path:
    return get_settings().data_dir / "cancel" / f"{run_id}.flag"


def request_cancel(run_id: str) -> bool:
    """Mark a run as cancelled (admin kill-switch). Returns True if newly set."""
    path = _flag_path(run_id)
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    log.warning("cancel_requested", run_id=run_id)
    return True


def is_cancelled(run_id: str) -> bool:
    return _flag_path(run_id).exists()


def ensure_not_cancelled(run_id: str) -> None:
    if is_cancelled(run_id):
        raise RunCancelled(f"Run {run_id} was cancelled by an admin")


def clear_cancel(run_id: str) -> None:
    _flag_path(run_id).unlink(missing_ok=True)
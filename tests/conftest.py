"""Test bootstrap: isolate settings/data before any foundation import."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="agent-foundation-tests-"))
os.environ.setdefault("AF_DATA_DIR", str(_TMP / "data"))
os.environ.setdefault("AF_DATABASE_PATH", str(_TMP / "data" / "test.db"))
os.environ.setdefault("AF_LOG_LEVEL", "WARNING")
os.environ.setdefault("AF_OTEL_EXPORTER_OTLP_ENDPOINT", "")
os.environ.setdefault("AF_REQUIRED_ENV_KEYS", "[]")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")  # never export spans from tests
"""Copy-me template for custom tools. Demonstrates every required pattern:

- Pydantic `args_schema` (validated input)
- Typed Pydantic output (agent receives clean JSON)
- `ToolFailure` for real failures (never return error *strings* — agents
  mistake them for success)
- `cache_function` gating the cache on success (never cache failures)
- Structured logging on every call (no silent progress)
"""

from __future__ import annotations

import time
from typing import Any

import structlog
from crewai.tools import BaseTool
from crewai.tools.tool_failure import ToolFailure
from pydantic import BaseModel, Field

from foundation.io.http import HttpError
from foundation.io.http import request as http_request
from tools.registry import register

log = structlog.get_logger(__name__)


class HttpRequestInput(BaseModel):
    """Input schema for HttpRequestTool."""

    url: str = Field(..., description="Absolute http(s) URL to fetch.")
    method: str = Field(default="GET", description="HTTP method.")
    max_body_chars: int = Field(
        default=4000, ge=100, le=100_000, description="Truncate body to this many characters."
    )


class HttpRequestResult(BaseModel):
    """Typed output: the agent receives this as JSON."""

    url: str
    status: int
    body: str
    elapsed_ms: int


class HttpRequestTool(BaseTool):
    name: str = "http_request"
    description: str = (
        "Fetch a URL over HTTP(S) with retries and return status plus body. "
        "Use for reading a known web page or API endpoint."
    )
    args_schema: type[BaseModel] = HttpRequestInput

    def _run(self, url: str, method: str = "GET", max_body_chars: int = 4000) -> Any:
        started = time.monotonic()
        try:
            response = http_request(url, method)
        except HttpError as error:
            log.warning("tool_failure", tool=self.name, url=url, error=str(error))
            return ToolFailure(
                message=f"Request to {url} failed after retries: {error}",
                code="http_exhausted_retries",
                retryable=True,
            )
        elapsed_ms = int((time.monotonic() - started) * 1000)
        result = HttpRequestResult(
            url=url,
            status=response.status_code,
            body=response.text[:max_body_chars],
            elapsed_ms=elapsed_ms,
        )
        log.info(
            "tool_call", tool=self.name, url=url, status=result.status, elapsed_ms=elapsed_ms
        )
        return result

def _http_cache_function(args: Any, result: Any) -> bool:
    """Cache only successful responses (CrewAI's cache manager handles TTL expiry)."""
    return isinstance(result, HttpRequestResult) and 200 <= result.status < 400


def create_http_request_tool() -> HttpRequestTool:
    """Factory used by the registry; attaches the cache policy to the instance
    (CrewAI consumes cache_function as an instance attribute)."""
    tool = HttpRequestTool()
    tool.cache_function = _http_cache_function
    return tool


# Registered under the name agents reference in configs: "custom:http_request"
register("http_request", create_http_request_tool)
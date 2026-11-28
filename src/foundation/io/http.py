"""HTTP client with retry/backoff driven by settings. No bare httpx calls elsewhere."""

from __future__ import annotations

import time
from typing import Any

import httpx
import structlog

from foundation.settings import get_settings

log = structlog.get_logger(__name__)


class HttpError(RuntimeError):
    """Raised after all retries are exhausted. Never swallowed silently."""


def request(
    url: str,
    method: str = "GET",
    *,
    headers: dict[str, str] | None = None,
    json_body: Any | None = None,
    timeout_seconds: float | None = None,
    retry_attempts: int | None = None,
) -> httpx.Response:
    """Perform an HTTP request with settings-driven timeout and retries.

    Retries on transport errors and 429/5xx. Raises HttpError on exhaustion.
    """
    settings = get_settings()
    timeout = httpx.Timeout(timeout_seconds or settings.http_timeout_seconds)
    attempts = settings.retry_attempts if retry_attempts is None else retry_attempts
    backoff = settings.retry_backoff_seconds

    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            response = httpx.request(
                method.upper(),
                url,
                headers=headers,
                json=json_body,
                timeout=timeout,
                follow_redirects=True,
            )
            if response.status_code in (429, 500, 502, 503, 504) and attempt < attempts:
                log.warning(
                    "http_retryable_status", url=url, status=response.status_code, attempt=attempt
                )
            else:
                return response
        except httpx.HTTPError as error:
            last_error = error
            if attempt < attempts:
                log.warning("http_retryable_error", url=url, error=str(error), attempt=attempt)
        if attempt < attempts:
            time.sleep(backoff * attempt)

    raise HttpError(f"HTTP request failed after {attempts} attempts: {url}") from last_error


def get_json(url: str, **kwargs: Any) -> Any:
    return request(url, "GET", **kwargs).json()
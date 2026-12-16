"""Small HTTP helper: GET JSON with retries and exponential backoff."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Mapping
from typing import Any

import httpx

log = logging.getLogger(__name__)

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


class HttpError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _retry_after_seconds(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after")
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None  # HTTP-date form: fall back to our own backoff


def get_json(
    client: httpx.Client,
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    max_attempts: int = 5,
    backoff_seconds: float = 1.0,
    extra_retry_status: frozenset[int] = frozenset(),
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[int, Any]:
    """GET `url` and return `(status, json)`.

    Retries transport errors and retryable statuses with exponential backoff
    (1s, 2s, 4s, ... or the server's Retry-After). Any other non-2xx status,
    or running out of attempts, raises `HttpError`. Nothing is swallowed.
    """
    retry_status = RETRYABLE_STATUS | extra_retry_status
    for attempt in range(1, max_attempts + 1):
        delay = backoff_seconds * 2 ** (attempt - 1)
        try:
            response = client.get(url, params=params, headers=headers)
        except httpx.TransportError as exc:
            if attempt == max_attempts:
                raise HttpError(f"GET {url} failed after {attempt} attempts: {exc!r}") from exc
            log.warning("GET %s transport error (%r); retry %d in %.1fs", url, exc, attempt, delay)
            sleep(delay)
            continue

        if response.is_success:
            try:
                return response.status_code, response.json()
            except ValueError as exc:
                raise HttpError(f"GET {url} returned non-JSON body", response.status_code) from exc

        if response.status_code in retry_status and attempt < max_attempts:
            delay = _retry_after_seconds(response) or delay
            log.warning(
                "GET %s -> HTTP %d; retry %d in %.1fs", url, response.status_code, attempt, delay
            )
            sleep(delay)
            continue

        raise HttpError(
            f"GET {url} -> HTTP {response.status_code} (attempt {attempt}/{max_attempts}): "
            f"{response.text[:300]}",
            response.status_code,
        )
    raise AssertionError("unreachable")  # pragma: no cover

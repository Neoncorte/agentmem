import asyncio
import logging
from collections.abc import (
    Awaitable,
    Callable,
)
from typing import (
    Any,
    TypeVar,
)

from openai import APIStatusError

from agentmem.config import (
    IN_FLIGHT_BUDGET_DEFAULT_RETRY_AFTER_SECONDS,
    IN_FLIGHT_BUDGET_MAX_RETRIES,
    IN_FLIGHT_BUDGET_MAX_RETRY_AFTER_SECONDS,
)

logger = logging.getLogger(__name__)

T = TypeVar("T")

_PAYMENT_REQUIRED = 402
_IN_FLIGHT_LIMIT_SOURCE = "openrouter_in_flight_budget"


def _error_metadata(error: APIStatusError) -> dict[str, Any]:
    body = error.body
    if not isinstance(body, dict):
        return {}
    # The SDK unwraps the top-level "error" key, but only when it is present.
    payload = body.get("error", body)
    metadata = payload.get("metadata") if isinstance(payload, dict) else None
    return metadata if isinstance(metadata, dict) else {}


def _is_in_flight_budget_error(error: APIStatusError) -> bool:
    return (
        error.status_code == _PAYMENT_REQUIRED
        and _error_metadata(error).get("limit_source") == _IN_FLIGHT_LIMIT_SOURCE
    )


def _retry_after_seconds(error: APIStatusError) -> float:
    raw = error.response.headers.get("retry-after")
    if raw is None:
        headers = _error_metadata(error).get("headers")
        raw = headers.get("Retry-After") if isinstance(headers, dict) else None
    try:
        delay = float(raw)
    except (TypeError, ValueError):
        return IN_FLIGHT_BUDGET_DEFAULT_RETRY_AFTER_SECONDS
    if not 0 <= delay <= IN_FLIGHT_BUDGET_MAX_RETRY_AFTER_SECONDS:
        return IN_FLIGHT_BUDGET_DEFAULT_RETRY_AFTER_SECONDS
    return delay


async def call_with_in_flight_retry(call: Callable[[], Awaitable[T]]) -> T:
    """Retry OpenRouter's temporary in-flight budget 402, which the OpenAI SDK does not retry.

    Other 402 errors mean the balance is exhausted and are raised immediately.
    """
    for attempt in range(1, IN_FLIGHT_BUDGET_MAX_RETRIES + 1):
        try:
            return await call()
        except APIStatusError as exc:
            if not _is_in_flight_budget_error(exc):
                raise
            delay = _retry_after_seconds(exc)
            logger.warning(
                "OpenRouter in-flight budget exhausted, retrying in %.0f s (retry %d/%d)",
                delay,
                attempt,
                IN_FLIGHT_BUDGET_MAX_RETRIES,
            )
        await asyncio.sleep(delay)
    return await call()

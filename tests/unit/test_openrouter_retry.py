from unittest.mock import (
    AsyncMock,
    MagicMock,
    patch,
)

import httpx
import pytest
from openai import APIStatusError

from agentmem.clients import openrouter_retry
from agentmem.clients.openai_embedder import OpenAIEmbedderClient
from agentmem.clients.openai_llm import OpenAIJsonObjectClient
from agentmem.clients.openrouter_retry import call_with_in_flight_retry
from agentmem.clients.protocols import ChatMessage
from agentmem.config import (
    IN_FLIGHT_BUDGET_DEFAULT_RETRY_AFTER_SECONDS,
    IN_FLIGHT_BUDGET_MAX_RETRIES,
)


def _status_error(
    *,
    status_code: int = 402,
    limit_source: str = "openrouter_in_flight_budget",
    metadata_retry_after: str | None = None,
    header_retry_after: str | None = None,
) -> APIStatusError:
    metadata: dict[str, object] = {"limit_source": limit_source}
    if metadata_retry_after is not None:
        metadata["headers"] = {"Retry-After": metadata_retry_after}
    headers = {} if header_retry_after is None else {"Retry-After": header_retry_after}
    response = httpx.Response(
        status_code,
        headers=headers,
        request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
    )
    return APIStatusError("error", response=response, body={"code": 402, "metadata": metadata})


@pytest.fixture
def sleep():
    with patch.object(openrouter_retry.asyncio, "sleep", AsyncMock()) as mock:
        yield mock


@pytest.mark.parametrize(
    ("error", "expected_delay"),
    [
        (_status_error(metadata_retry_after="120"), 120.0),
        (_status_error(metadata_retry_after="120", header_retry_after="7"), 7.0),
        (_status_error(), IN_FLIGHT_BUDGET_DEFAULT_RETRY_AFTER_SECONDS),
        (_status_error(header_retry_after="soon"), IN_FLIGHT_BUDGET_DEFAULT_RETRY_AFTER_SECONDS),
        (_status_error(header_retry_after="86400"), IN_FLIGHT_BUDGET_DEFAULT_RETRY_AFTER_SECONDS),
    ],
)
async def test_waits_and_retries_in_flight_budget_error(sleep, error, expected_delay):
    call = AsyncMock(side_effect=[error, "ok"])

    assert await call_with_in_flight_retry(call) == "ok"
    sleep.assert_awaited_once_with(expected_delay)


async def test_gives_up_after_max_retries(sleep):
    call = AsyncMock(side_effect=_status_error(metadata_retry_after="1"))

    with pytest.raises(APIStatusError):
        await call_with_in_flight_retry(call)

    assert call.await_count == IN_FLIGHT_BUDGET_MAX_RETRIES + 1
    assert sleep.await_count == IN_FLIGHT_BUDGET_MAX_RETRIES


@pytest.mark.parametrize(
    "error",
    [
        _status_error(limit_source="openrouter_credits"),
        _status_error(status_code=404),
        APIStatusError(
            "error",
            response=httpx.Response(402, request=httpx.Request("POST", "https://example.com")),
            body=None,
        ),
    ],
)
async def test_other_errors_are_not_retried(sleep, error):
    call = AsyncMock(side_effect=error)

    with pytest.raises(APIStatusError):
        await call_with_in_flight_retry(call)

    assert call.await_count == 1
    sleep.assert_not_awaited()


async def test_llm_and_embedder_clients_use_the_retry(sleep):
    error = _status_error(metadata_retry_after="1")
    llm = OpenAIJsonObjectClient(api_key="test-key", model="m", small_llm_model="s")
    completion = MagicMock(choices=[MagicMock(message=MagicMock(content="hi"))])
    with patch.object(
        llm._client.chat.completions, "create", AsyncMock(side_effect=[error, completion])
    ):
        assert await llm.complete_text([ChatMessage(role="user", content="hello")]) == "hi"

    embedder = OpenAIEmbedderClient(api_key="test-key", embedding_model="e")
    response = MagicMock(data=[MagicMock(index=0, embedding=[0.5])])
    with patch.object(
        embedder._client.embeddings, "create", AsyncMock(side_effect=[error, response])
    ):
        assert await embedder.embed(["hello"]) == [[0.5]]

    assert sleep.await_count == 2

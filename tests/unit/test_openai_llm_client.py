import pytest
from agentmem.clients.openai_llm import OpenAIJsonObjectClient
from agentmem.clients.protocols import ChatMessage
from pydantic import BaseModel
from unittest.mock import (
    AsyncMock,
    MagicMock,
    patch,
)


class HelloResponse(BaseModel):
    message: str


def test_openai_client_rejects_empty_small_llm_model():
    with pytest.raises(ValueError, match="small_llm_model must be a non-empty"):
        OpenAIJsonObjectClient(
            api_key="test-key",
            model="gpt-4o",
            small_llm_model="   ",
        )


@pytest.mark.asyncio
async def test_openai_client_passes_model_provider_via_extra_body():
    model_provider = {"order": ["xiaomi/fp8"], "allow_fallbacks": True}
    client = OpenAIJsonObjectClient(
        api_key="test-key",
        model="gpt-4o",
        small_llm_model="openai/gpt-oss-120b:nitro",
        model_provider=model_provider,
    )
    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content='{"message":"hi"}'))]
    create = AsyncMock(return_value=mock_response)

    with patch.object(client._client.chat.completions, "create", create):
        result = await client.complete_json(
            [ChatMessage(role="user", content="hello")],
            HelloResponse,
        )

    assert result.message == "hi"
    assert create.await_count == 1
    assert create.await_args.kwargs["extra_body"] == {"provider": model_provider}


@pytest.mark.asyncio
async def test_openai_client_passes_small_llm_model_provider_via_extra_body():
    small_llm_model_provider = {"order": ["groq"], "allow_fallbacks": False}
    client = OpenAIJsonObjectClient(
        api_key="test-key",
        model="gpt-4o",
        small_llm_model="openai/gpt-oss-120b:nitro",
        small_llm_model_provider=small_llm_model_provider,
    )
    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content="chunk one"))]
    create = AsyncMock(return_value=mock_response)

    with patch.object(client._client.chat.completions, "create", create):
        result = await client.complete_text([ChatMessage(role="user", content="split this")])

    assert result == "chunk one"
    assert create.await_count == 1
    assert create.await_args.kwargs["extra_body"] == {"provider": small_llm_model_provider}

from unittest.mock import (
    AsyncMock,
    MagicMock,
    patch,
)

import pytest
from pydantic import BaseModel

from agentmem.clients.openai_llm import OpenAIJsonObjectClient
from agentmem.clients.protocols import ChatMessage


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
async def test_openai_client_omits_unset_sampling_parameters():
    client = OpenAIJsonObjectClient(
        api_key="test-key",
        model="gpt-4o",
        small_llm_model="openai/gpt-oss-120b:nitro",
    )
    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content='{"message":"hi"}'))]
    create = AsyncMock(return_value=mock_response)

    with patch.object(client._client.chat.completions, "create", create):
        await client.complete_json(
            [ChatMessage(role="user", content="hello")],
            HelloResponse,
        )
        await client.complete_text([ChatMessage(role="user", content="hello")])

    assert create.await_count == 2
    for call in create.await_args_list:
        assert not {
            "temperature",
            "top_p",
            "frequency_penalty",
            "presence_penalty",
            "seed",
        } & set(call.kwargs)


@pytest.mark.asyncio
async def test_openai_client_passes_sampling_parameters():
    client = OpenAIJsonObjectClient(
        api_key="test-key",
        model="gpt-4o",
        small_llm_model="openai/gpt-oss-120b:nitro",
        temperature=0.0,
        top_p=1.0,
        frequency_penalty=0.0,
        presence_penalty=0.0,
        seed=42,
    )
    mock_response = MagicMock()
    mock_response.choices = [MagicMock(message=MagicMock(content='{"message":"hi"}'))]
    create = AsyncMock(return_value=mock_response)

    with patch.object(client._client.chat.completions, "create", create):
        await client.complete_json(
            [ChatMessage(role="user", content="hello")],
            HelloResponse,
        )

    kwargs = create.await_args.kwargs
    assert kwargs["temperature"] == 0.0
    assert kwargs["top_p"] == 1.0
    assert kwargs["frequency_penalty"] == 0.0
    assert kwargs["presence_penalty"] == 0.0
    assert kwargs["seed"] == 42
    assert "top_k" not in kwargs


@pytest.mark.asyncio
async def test_complete_json_retries_with_validation_error_feedback():
    client = OpenAIJsonObjectClient(
        api_key="test-key",
        model="gpt-4o",
        small_llm_model="openai/gpt-oss-120b:nitro",
        max_retries=3,
    )
    bad_response = MagicMock()
    bad_response.choices = [MagicMock(message=MagicMock(content='{"message": 123}'))]
    good_response = MagicMock()
    good_response.choices = [MagicMock(message=MagicMock(content='{"message":"fixed"}'))]
    create = AsyncMock(side_effect=[bad_response, good_response])

    with patch.object(client._client.chat.completions, "create", create):
        result = await client.complete_json(
            [ChatMessage(role="user", content="hello")],
            HelloResponse,
        )

    assert result.message == "fixed"
    assert create.await_count == 2

    second_call_messages = create.await_args_list[1].kwargs["messages"]
    assert second_call_messages[-2] == {
        "role": "assistant",
        "content": '{"message": 123}',
    }
    assert second_call_messages[-1]["role"] == "user"
    assert "Validation errors:" in second_call_messages[-1]["content"]
    assert "Regenerate a corrected JSON object" in second_call_messages[-1]["content"]


@pytest.mark.asyncio
async def test_complete_json_retries_with_json_decode_error_feedback():
    client = OpenAIJsonObjectClient(
        api_key="test-key",
        model="gpt-4o",
        small_llm_model="openai/gpt-oss-120b:nitro",
        max_retries=2,
    )
    bad_response = MagicMock()
    bad_response.choices = [MagicMock(message=MagicMock(content='{"message": '))]
    good_response = MagicMock()
    good_response.choices = [MagicMock(message=MagicMock(content='{"message":"ok"}'))]
    create = AsyncMock(side_effect=[bad_response, good_response])

    with patch.object(client._client.chat.completions, "create", create):
        result = await client.complete_json(
            [ChatMessage(role="user", content="hello")],
            HelloResponse,
        )

    assert result.message == "ok"
    retry_user_message = create.await_args_list[1].kwargs["messages"][-1]["content"]
    assert "Your previous response was not valid JSON." in retry_user_message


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

from unittest.mock import (
    AsyncMock,
    MagicMock,
    patch,
)

import pytest

from agentmem.clients.openai_embedder import OpenAIEmbedderClient
from agentmem.models.errors import AgentMemValidationError


@pytest.mark.asyncio
async def test_openai_embedder_passes_embedding_model_provider_via_extra_body():
    embedding_model_provider = {"order": ["siliconflow/fp8"], "allow_fallbacks": False}
    client = OpenAIEmbedderClient(
        api_key="test-key",
        embedding_model="qwen/qwen3-embedding-8b",
        embedding_model_provider=embedding_model_provider,
    )
    mock_item = MagicMock(index=0, embedding=[0.1] * 1536)
    mock_response = MagicMock(data=[mock_item])
    create = AsyncMock(return_value=mock_response)

    with patch.object(client._client.embeddings, "create", create):
        await client.embed(["hello"])

    assert create.await_args.kwargs["extra_body"] == {"provider": embedding_model_provider}


@pytest.mark.asyncio
async def test_openai_embedder_passes_dimensions_to_api():
    client = OpenAIEmbedderClient(
        api_key="test-key",
        embedding_model="qwen/qwen3-embedding-8b",
        embedding_dimensions=1536,
    )
    mock_item = MagicMock(index=0, embedding=[0.1] * 1536)
    mock_response = MagicMock(data=[mock_item])
    create = AsyncMock(return_value=mock_response)

    with patch.object(client._client.embeddings, "create", create):
        vectors = await client.embed(["hello"])

    assert len(vectors) == 1
    assert len(vectors[0]) == 1536
    assert create.await_count == 1
    assert create.await_args.kwargs["dimensions"] == 1536


@pytest.mark.asyncio
async def test_openai_embedder_omits_dimensions_when_unconfigured():
    client = OpenAIEmbedderClient(
        api_key="test-key",
        embedding_model="text-embedding-3-small",
    )
    mock_item = MagicMock(index=0, embedding=[0.1] * 1536)
    mock_response = MagicMock(data=[mock_item])
    create = AsyncMock(return_value=mock_response)

    with patch.object(client._client.embeddings, "create", create):
        await client.embed(["hello"])

    assert "dimensions" not in create.await_args.kwargs


@pytest.mark.asyncio
async def test_openai_embedder_raises_on_dimension_mismatch():
    client = OpenAIEmbedderClient(
        api_key="test-key",
        embedding_model="qwen/qwen3-embedding-8b",
        embedding_dimensions=1536,
    )
    mock_item = MagicMock(index=0, embedding=[0.1] * 4096)
    mock_response = MagicMock(data=[mock_item])
    create = AsyncMock(return_value=mock_response)

    with patch.object(client._client.embeddings, "create", create):
        with pytest.raises(AgentMemValidationError, match="expected 1536"):
            await client.embed(["hello"])


def test_apply_embedding_dimensions_updates_client():
    client = OpenAIEmbedderClient(
        api_key="test-key",
        embedding_model="qwen/qwen3-embedding-8b",
    )
    client.apply_embedding_dimensions(1536)
    assert client._embedding_dimensions == 1536

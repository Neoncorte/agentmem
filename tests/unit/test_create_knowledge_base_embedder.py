import pytest
from agentmem.api.factory import _configure_embedder_dimensions
from agentmem.clients.openai_embedder import OpenAIEmbedderClient
from agentmem.clients.replay_embedder import ReplayEmbedderClient


def test_configure_embedder_dimensions_applies_to_openai_client():
    client = OpenAIEmbedderClient(
        api_key="test-key",
        embedding_model="qwen/qwen3-embedding-8b",
    )
    _configure_embedder_dimensions(client, 1536)
    assert client._embedding_dimensions == 1536


def test_configure_embedder_dimensions_applies_to_replay_wrapper():
    live = OpenAIEmbedderClient(
        api_key="test-key",
        embedding_model="qwen/qwen3-embedding-8b",
    )
    replay = ReplayEmbedderClient(live, embedding_model="qwen/qwen3-embedding-8b")
    _configure_embedder_dimensions(replay, 1536)
    assert live._embedding_dimensions == 1536

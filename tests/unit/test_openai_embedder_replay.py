import os

import pytest

from tests.helpers import REPLAY_EMBEDDING_DIMENSIONS


@pytest.mark.replay
async def test_replay_embedder_returns_vectors(replay_embedder):
    texts = ["hello world", "goodbye world"]
    embeddings = await replay_embedder.embed(texts)
    expected_dims = int(
        os.environ.get("AGENTMEM_EMBEDDING_DIMENSIONS", str(REPLAY_EMBEDDING_DIMENSIONS)),
    )
    assert len(embeddings) == 2
    assert len(embeddings[0]) == expected_dims
    assert isinstance(embeddings[0][0], float)

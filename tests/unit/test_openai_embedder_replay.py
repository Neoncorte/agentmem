import pytest


@pytest.mark.replay
async def test_replay_embedder_returns_vectors(replay_embedder):
    texts = ["hello world", "goodbye world"]
    embeddings = await replay_embedder.embed(texts)
    assert len(embeddings) == 2
    assert len(embeddings[0]) == 3
    assert embeddings[0][0] == pytest.approx(0.01)

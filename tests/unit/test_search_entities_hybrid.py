import pytest

from agentmem.search.entities import search_entities_hybrid


@pytest.mark.asyncio
async def test_search_entities_hybrid_respects_limit_after_hybrid_rank(monkeypatch):
    from agentmem.search.entities import _EntityChannelHit

    fts_hits = [
        _EntityChannelHit(
            uuid=f"fts-{index:02d}",
            canonical_name=f"FTS {index}",
            aliases=(),
            qualifier="",
            summary="",
            entity_type=None,
            score=10.0 - index,
        )
        for index in range(10)
    ]
    # Cosine-like scores above MIN_VECTOR_SCORE so the vector channel survives.
    vector_hits = [
        _EntityChannelHit(
            uuid=f"vec-{index:02d}",
            canonical_name=f"Vector {index}",
            aliases=(),
            qualifier="",
            summary="",
            entity_type=None,
            score=0.95 - index * 0.01,
        )
        for index in range(10)
    ]

    async def _fts(*args, **kwargs):
        del args, kwargs
        return fts_hits

    async def _vector(*args, **kwargs):
        del args, kwargs
        return vector_hits

    monkeypatch.setattr("agentmem.search.entities._entity_fts_hits", _fts)
    monkeypatch.setattr("agentmem.search.entities._entity_vector_hits", _vector)

    hits = await search_entities_hybrid(
        session=None,
        tenant_id="tenant-test",
        query="query",
        query_embedding=[0.0],
        limit=10,
    )

    assert len(hits) == 10
    assert len({hit.entity.uuid for hit in hits}) == 10

import pytest
from agentmem.models.extraction import FactExtractChange
from agentmem.models.search import (
    EntitySummary,
    FactHit,
    SearchResults,
    SourceCitation,
)
from agentmem.pipeline.classify_facts import (
    _vector_fact_candidates,
    retrieve_candidates_for_changes,
)
from unittest.mock import AsyncMock


def _fact_hit(
        *,
        fact_uuid: str,
        fact: str,
        predicate: str,
        source_uuid: str,
        source_name: str,
        target_uuid: str,
        target_name: str,
) -> FactHit:
    citation = SourceCitation(
        document_uuid="doc-1",
        document_title="Title",
        source_type="file",
        source_actor=None,
        chunk_uuid="chunk-1",
        chunk_index=0,
        chunk_total=1,
        label="chunk-1",
    )
    return FactHit(
        fact_uuid=fact_uuid,
        fact=fact,
        predicate=predicate,
        source_entity=EntitySummary(uuid=source_uuid, canonical_name=source_name),
        target_entity=EntitySummary(uuid=target_uuid, canonical_name=target_name),
        score=0.9,
        matched_via=["vector"],
        vector_score=0.9,
        source=citation,
    )


@pytest.mark.asyncio
async def test_vector_fact_candidates_accepts_inverted_endpoints():
    source_uuid = "aaaaaaaa-0000-4000-8000-000000000001"
    target_uuid = "bbbbbbbb-0000-4000-8000-000000000002"
    hit = _fact_hit(
        fact_uuid="00000001-0000-4000-8000-000000000001",
        fact="Vasya and Petya are friends.",
        predicate="FRIENDS_WITH",
        source_uuid=target_uuid,
        source_name="Petya",
        target_uuid=source_uuid,
        target_name="Vasya",
    )
    session = AsyncMock()
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(
            "agentmem.pipeline.classify_facts.run_search",
            AsyncMock(
                return_value=SearchResults(
                    chunks=[],
                    facts=[hit],
                    entities=[],
                    total_candidates=1,
                    latency_ms=0.0,
                ),
            ),
        )
        candidates = await _vector_fact_candidates(
            AsyncMock(),
            AsyncMock(),
            "tenant-test",
            hit.fact,
            source_uuid=source_uuid,
            target_uuid=target_uuid,
        )

    assert len(candidates) == 1
    assert candidates[0].uuid == hit.fact_uuid
    assert candidates[0].source_uuid == target_uuid
    assert candidates[0].target_uuid == source_uuid


@pytest.mark.asyncio
async def test_retrieve_candidates_exact_match_inverted_endpoints():
    source_uuid = "aaaaaaaa-0000-4000-8000-000000000001"
    target_uuid = "bbbbbbbb-0000-4000-8000-000000000002"
    fact_text = "Vasya and Petya are friends."
    existing = AsyncMock()
    existing.uuid = "00000001-0000-4000-8000-000000000001"
    existing.fact = fact_text
    existing.predicate = "FRIENDS_WITH"
    existing.source_entity_uuid = target_uuid
    existing.target_entity_uuid = source_uuid

    session = AsyncMock()
    embedder = AsyncMock()
    find_by_hash = AsyncMock(side_effect=[None, existing])

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(
            "agentmem.pipeline.classify_facts.graph_facts.find_fact_by_hash_in_group",
            find_by_hash,
        )
        candidates = await retrieve_candidates_for_changes(
            session,
            AsyncMock(),
            embedder,
            "tenant-test",
            [
                FactExtractChange(
                    fact=fact_text,
                    source_uuid=source_uuid,
                    target_uuid=target_uuid,
                ),
            ],
        )

    assert find_by_hash.await_count == 2
    assert len(candidates[0]) == 1
    assert candidates[0][0].uuid == existing.uuid
    embedder.embed.assert_not_called()


@pytest.mark.asyncio
async def test_retrieve_candidates_vector_path_uses_fact_text_from_embed_queue():
    source_uuid = "aaaaaaaa-0000-4000-8000-000000000001"
    target_uuid = "bbbbbbbb-0000-4000-8000-000000000002"
    fact_text = "Alice is employed at Acme Corporation."
    hit = _fact_hit(
        fact_uuid="00000001-0000-4000-8000-000000000001",
        fact="Alice works at Acme Corporation.",
        predicate="WORKS_AT",
        source_uuid=source_uuid,
        source_name="Alice",
        target_uuid=target_uuid,
        target_name="Acme Corp",
    )
    session = AsyncMock()
    embedder = AsyncMock()
    run_search = AsyncMock(
        return_value=SearchResults(
            chunks=[],
            facts=[hit],
            entities=[],
            total_candidates=1,
            latency_ms=0.0,
        ),
    )

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(
            "agentmem.pipeline.classify_facts.graph_facts.find_fact_by_hash_in_group",
            AsyncMock(return_value=None),
        )
        monkeypatch.setattr(
            "agentmem.pipeline.classify_facts.run_search",
            run_search,
        )
        candidates = await retrieve_candidates_for_changes(
            session,
            AsyncMock(),
            embedder,
            "tenant-test",
            [
                FactExtractChange(
                    fact=fact_text,
                    source_uuid=source_uuid,
                    target_uuid=target_uuid,
                ),
            ],
        )

    run_search.assert_awaited_once()
    assert run_search.await_args.args[2] == fact_text
    assert len(candidates[0]) == 1
    assert candidates[0][0].uuid == hit.fact_uuid

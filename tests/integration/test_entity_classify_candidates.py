import pytest
from agentmem.config import (
    ENTITY_CANDIDATE_K,
    MIN_VECTOR_SCORE,
)
from agentmem.models.entity import EntityCreate
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.pipeline.classify_candidates import classify_candidate_fetch_limit
from agentmem.pipeline.classify_entities import retrieve_entity_candidates
from agentmem.pipeline.normalize import normalize_entity_name
from agentmem.search.entities import search_entities_hybrid
from tests.helpers import (
    REPLAY_EMBEDDING_DIMENSIONS,
    REFERENCE_TIME,
    load_document,
)


@pytest.mark.integration
async def test_entity_classify_exact_short_circuit_skips_hybrid_search(
        knowledge_base,
        tenant_id,
        neo4j_driver,
        monkeypatch,
):
    entity = await knowledge_base.create_entity(
        tenant_id,
        EntityCreate(
            canonical_name="Acme Corporation",
            aliases=["ACME"],
            summary="Known entity for exact lookup.",
        ),
    )
    normalized = normalize_entity_name("ACME")
    dummy_embedding = [0.0] * REPLAY_EMBEDDING_DIMENSIONS

    hybrid_called = False

    async def _fail_hybrid(*args, **kwargs):
        del args, kwargs
        nonlocal hybrid_called
        hybrid_called = True
        raise AssertionError("hybrid search must not run on exact match")

    monkeypatch.setattr(
        "agentmem.pipeline.classify_entities.search_entities_hybrid",
        _fail_hybrid,
    )

    async with neo4j_driver.session() as session:
        candidates = await retrieve_entity_candidates(
            session,
            tenant_id,
            normalized,
            dummy_embedding,
            k=ENTITY_CANDIDATE_K,
        )

    assert not hybrid_called
    assert len(candidates) == 1
    assert candidates[0].uuid == entity.uuid


@pytest.mark.integration
async def test_entity_classify_hybrid_matches_search_entities_scope(
        knowledge_base,
        tenant_id,
        replay_embedder,
        neo4j_driver,
):
    await knowledge_base.add_document(
        load_document("company_info.json"),
        tenant_id=tenant_id,
        content_type=ContentType.JSON,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    query = "Lignum biomaterials"
    embedding = (await replay_embedder.embed([query]))[0]

    fetch_limit = classify_candidate_fetch_limit(ENTITY_CANDIDATE_K)

    async with neo4j_driver.session() as session:
        candidates = await retrieve_entity_candidates(
            session,
            tenant_id,
            normalize_entity_name(query),
            embedding,
            k=ENTITY_CANDIDATE_K,
        )
        search_hits = await search_entities_hybrid(
            session,
            tenant_id=tenant_id,
            query=query,
            query_embedding=embedding,
            limit=fetch_limit,
            allowed_chunk_uuids=None,
        )

    vector_scores = {
        hit.entity.uuid: hit.vector_score
        for hit in search_hits
        if hit.vector_score is not None
    }
    assert candidates
    for candidate in candidates:
        assert candidate.uuid in vector_scores
        assert candidate.similarity_score == vector_scores[candidate.uuid]
        assert candidate.similarity_score >= MIN_VECTOR_SCORE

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
from tests.helpers import (
    REFERENCE_TIME,
    load_document,
)


@pytest.mark.integration
async def test_entity_classify_exact_short_circuit_skips_hybrid_search(
        knowledge_base, graph_store,
        tenant_id,
        neo4j_driver,
        replay_embedder,
        monkeypatch,
):
    entity = await graph_store.create_entity(
        tenant_id,
        EntityCreate(
            canonical_name="Acme Corporation",
            aliases=["ACME"],
            summary="Known entity for exact lookup.",
        ),
    )
    normalized = normalize_entity_name("ACME")

    hybrid_called = False

    async def _fail_hybrid(*args, **kwargs):
        del args, kwargs
        nonlocal hybrid_called
        hybrid_called = True
        raise AssertionError("unified search must not run on exact match")

    monkeypatch.setattr(
        "agentmem.pipeline.classify_entities.run_search",
        _fail_hybrid,
    )

    async with neo4j_driver.session() as session:
        candidates = await retrieve_entity_candidates(
            session,
            neo4j_driver,
            replay_embedder,
            tenant_id,
            normalized,
            k=ENTITY_CANDIDATE_K,
        )

    assert not hybrid_called
    assert len(candidates) == 1
    assert candidates[0].uuid == entity.uuid


@pytest.mark.integration
async def test_entity_classify_hybrid_matches_search_entities_scope(
        knowledge_base, graph_store,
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
    normalized = normalize_entity_name(query)
    fetch_limit = classify_candidate_fetch_limit(ENTITY_CANDIDATE_K)

    async with neo4j_driver.session() as session:
        candidates = await retrieve_entity_candidates(
            session,
            neo4j_driver,
            replay_embedder,
            tenant_id,
            normalized,
            k=ENTITY_CANDIDATE_K,
        )

    search_results = await knowledge_base.search(
        normalized,
        tenant_id=tenant_id,
        search_scope=["entities"],
        limit=fetch_limit,
        graph_hop_seed_k=0,
    )

    vector_scores = {
        hit.entity.uuid: hit.vector_score
        for hit in search_results.entities
        if hit.vector_score is not None
    }
    assert candidates
    for candidate in candidates:
        assert candidate.uuid in vector_scores
        assert candidate.similarity_score == vector_scores[candidate.uuid]
        assert candidate.similarity_score >= MIN_VECTOR_SCORE

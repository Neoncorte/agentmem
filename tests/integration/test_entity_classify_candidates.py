import pytest
from tests.helpers import (
    REFERENCE_TIME,
    load_document,
)

from agentmem.config import (
    ENTITY_CANDIDATE_K,
    MIN_VECTOR_SCORE,
)
from agentmem.graph.entities import find_canonical_name_owners
from agentmem.models.entity import EntityCreate
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.extraction import EntityClassifyCandidate
from agentmem.pipeline.classify_candidates import classify_candidate_fetch_limit
from agentmem.pipeline.classify_entities import retrieve_entity_candidates
from agentmem.pipeline.normalize import normalize_entity_name


async def _create(graph_store, tenant_id, name, *, aliases=()):
    return await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name=name, aliases=list(aliases), summary=f"{name} summary."),
    )


@pytest.mark.integration
async def test_canonical_match_returns_all_same_name_entities_without_search(
    knowledge_base,
    graph_store,
    tenant_id,
    neo4j_driver,
    replay_embedder,
    monkeypatch,
):
    foreign = await _create(graph_store, tenant_id, "Eli Lilly", aliases=["Pfizer"])
    first = await _create(graph_store, tenant_id, "Pfizer")
    second = await _create(graph_store, tenant_id, "Pfizer")

    async def _fail_search(*args, **kwargs):
        del args, kwargs
        raise AssertionError("unified search must not run on a canonical name match")

    monkeypatch.setattr("agentmem.pipeline.classify_entities.run_search", _fail_search)

    async with neo4j_driver.session() as session:
        candidates = await retrieve_entity_candidates(
            session,
            neo4j_driver,
            replay_embedder,
            tenant_id,
            normalize_entity_name("Pfizer"),
        )

    assert [candidate.uuid for candidate in candidates] == [first.uuid, second.uuid, foreign.uuid]


@pytest.mark.integration
async def test_alias_match_is_supplemented_with_similar_entities(
    knowledge_base,
    graph_store,
    tenant_id,
    neo4j_driver,
    replay_embedder,
    monkeypatch,
):
    foreign = await _create(graph_store, tenant_id, "Eli Lilly", aliases=["Pfizer"])
    similar = EntityClassifyCandidate(
        uuid="similar",
        name="Pfizer Inc.",
        qualifier="Pharma.",
        summary="",
        entity_type="Company",
        similarity_score=0.9,
    )
    duplicate = similar.model_copy(update={"uuid": foreign.uuid, "name": "Eli Lilly"})

    async def _similar(*args, **kwargs):
        del args, kwargs
        return [duplicate, similar]

    monkeypatch.setattr(
        "agentmem.pipeline.classify_entities._vector_entity_candidates",
        _similar,
    )

    async with neo4j_driver.session() as session:
        candidates = await retrieve_entity_candidates(
            session,
            neo4j_driver,
            replay_embedder,
            tenant_id,
            normalize_entity_name("Pfizer"),
        )

    assert [candidate.uuid for candidate in candidates] == [foreign.uuid, "similar"]


@pytest.mark.integration
async def test_find_canonical_name_owners_ignores_aliases_and_other_tenants(
    knowledge_base,
    graph_store,
    tenant_id,
    neo4j_driver,
):
    await _create(graph_store, tenant_id, "Eli Lilly", aliases=["Pfizer"])
    owner = await _create(graph_store, tenant_id, "Pfizer")
    await _create(graph_store, f"{tenant_id}-other", "Pfizer")

    async with neo4j_driver.session() as session:
        owners = await find_canonical_name_owners(session, tenant_id, ["pfizer", "unknown"])

    assert owners == {"pfizer": {owner.uuid}}


@pytest.mark.integration
async def test_entity_classify_hybrid_matches_search_entities_scope(
    knowledge_base,
    graph_store,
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

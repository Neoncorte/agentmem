import pytest
from agentmem.graph import (
    documents as graph_documents,
    mentions as graph_mentions,
)
from agentmem.models.chunk import ChunkCreate
from agentmem.models.document import DocumentCreate
from agentmem.models.entity import EntityCreate
from agentmem.models.enums import SourceType
from agentmem.models.fact import FactCreate
from agentmem.models.search import (
    DateRange,
    SearchFilters,
)
from agentmem.pipeline.normalize import compute_fact_hash
from datetime import (
    UTC,
    datetime,
)

SEARCH_QUERY = "Lignum biomaterials"


async def _create_filtered_fixture(
        graph_store,
        neo4j_driver,
        tenant_id: str,
):
    """Two documents with distinct metadata, source, and reference_time anchors."""
    async with neo4j_driver.session() as session:
        doc_a = await graph_documents.create_document(
            session,
            tenant_id,
            DocumentCreate(
                content_hash="hash-prefilter-doc-a",
                source_type=SourceType.USER_MESSAGE,
                source_actor="alice",
                reference_time=datetime(2024, 1, 15, tzinfo=UTC),
                title="Alice session doc",
            ),
            promoted_metadata={"session_id": "sess-42", "version": 2},
        )
        doc_b = await graph_documents.create_document(
            session,
            tenant_id,
            DocumentCreate(
                content_hash="hash-prefilter-doc-b",
                source_type=SourceType.AGENT_MESSAGE,
                source_actor="researcher",
                reference_time=datetime(2024, 6, 1, tzinfo=UTC),
                title="Researcher session doc",
            ),
            promoted_metadata={"session_id": "sess-99", "version": 1},
        )

    chunk_a = await graph_store.create_chunk(
        tenant_id,
        ChunkCreate(
            document_uuid=doc_a.uuid,
            index=0,
            chunk_total=1,
            content="Lignum biomaterials alpha project in Daejeon.",
        ),
    )
    chunk_b = await graph_store.create_chunk(
        tenant_id,
        ChunkCreate(
            document_uuid=doc_b.uuid,
            index=0,
            chunk_total=1,
            content="Beta funding research notes without lignum.",
        ),
    )

    entity_a = await graph_store.create_entity(
        tenant_id,
        EntityCreate(
            canonical_name="Lignum Alpha",
            summary="Lignum biomaterials alpha project",
        ),
    )
    entity_b = await graph_store.create_entity(
        tenant_id,
        EntityCreate(canonical_name="Beta Research", summary="Beta funding research"),
    )
    shared = await graph_store.create_entity(
        tenant_id,
        EntityCreate(
            canonical_name="Shared Org",
            summary="Org spanning both lignum biomaterials documents",
        ),
    )

    async with neo4j_driver.session() as session:
        await graph_mentions.create_mention(session, tenant_id, chunk_a.uuid, entity_a.uuid)
        await graph_mentions.create_mention(session, tenant_id, chunk_b.uuid, entity_b.uuid)
        await graph_mentions.create_mention(session, tenant_id, chunk_a.uuid, shared.uuid)
        await graph_mentions.create_mention(session, tenant_id, chunk_b.uuid, shared.uuid)

    fact_a_text = "Shared Org operates Lignum biomaterials alpha in Daejeon."
    fact_b_text = "Shared Org funded beta research."
    cross_text = "Shared Org collaborates on lignum biomaterials across projects."

    fact_a = await graph_store.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=shared.uuid,
            target_entity_uuid=entity_a.uuid,
            predicate="OPERATES",
            fact=fact_a_text,
            fact_hash=compute_fact_hash(fact_a_text),
            source_chunk_uuids=[chunk_a.uuid],
        ),
    )
    await graph_store.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=shared.uuid,
            target_entity_uuid=entity_b.uuid,
            predicate="FUNDED",
            fact=fact_b_text,
            fact_hash=compute_fact_hash(fact_b_text),
            source_chunk_uuids=[chunk_b.uuid],
        ),
    )
    cross_fact = await graph_store.create_fact(
        tenant_id,
        FactCreate(
            source_entity_uuid=shared.uuid,
            target_entity_uuid=entity_a.uuid,
            predicate="COLLABORATES",
            fact=cross_text,
            fact_hash=compute_fact_hash(cross_text),
            source_chunk_uuids=[chunk_a.uuid, chunk_b.uuid],
        ),
    )

    return {
        "doc_a": doc_a,
        "doc_b": doc_b,
        "chunk_a": chunk_a,
        "chunk_b": chunk_b,
        "entity_a": entity_a,
        "entity_b": entity_b,
        "shared": shared,
        "fact_a": fact_a,
        "cross_fact": cross_fact,
    }


def _chunk_uuids(results) -> set[str]:
    return {hit.chunk_uuid for hit in results.chunks}


def _entity_uuids(results) -> set[str]:
    return {hit.entity.uuid for hit in results.entities}


def _fact_uuids(results) -> set[str]:
    return {hit.fact_uuid for hit in results.facts}


@pytest.mark.integration
async def test_search_prefilter_document_metadata_session_id(
        knowledge_base, graph_store,
        tenant_id,
        neo4j_driver,
):
    fixture = await _create_filtered_fixture(graph_store, neo4j_driver, tenant_id)
    filters = SearchFilters(document_metadata={"session_id": "sess-42"})

    results = await knowledge_base.search(
        SEARCH_QUERY,
        tenant_id=tenant_id,
        filters=filters,
        limit=20,
    )

    assert fixture["chunk_a"].uuid in _chunk_uuids(results)
    assert fixture["chunk_b"].uuid not in _chunk_uuids(results)
    assert fixture["entity_a"].uuid in _entity_uuids(results)
    assert fixture["entity_b"].uuid not in _entity_uuids(results)
    assert fixture["cross_fact"].uuid in _fact_uuids(results)


@pytest.mark.integration
async def test_search_prefilter_numeric_document_metadata(
        knowledge_base, graph_store,
        tenant_id,
        neo4j_driver,
):
    fixture = await _create_filtered_fixture(graph_store, neo4j_driver, tenant_id)
    filters = SearchFilters(document_metadata={"version": 2})

    results = await knowledge_base.search(
        SEARCH_QUERY,
        tenant_id=tenant_id,
        filters=filters,
        limit=20,
    )

    assert fixture["chunk_a"].uuid in _chunk_uuids(results)
    assert fixture["chunk_b"].uuid not in _chunk_uuids(results)
    assert fixture["entity_b"].uuid not in _entity_uuids(results)


@pytest.mark.integration
async def test_search_prefilter_source_type_and_actor(
        knowledge_base, graph_store,
        tenant_id,
        neo4j_driver,
):
    fixture = await _create_filtered_fixture(graph_store, neo4j_driver, tenant_id)
    filters = SearchFilters(
        source_type=[SourceType.USER_MESSAGE.value],
        source_actor="alice",
    )

    results = await knowledge_base.search(
        SEARCH_QUERY,
        tenant_id=tenant_id,
        filters=filters,
        limit=20,
    )

    assert fixture["chunk_a"].uuid in _chunk_uuids(results)
    assert fixture["chunk_b"].uuid not in _chunk_uuids(results)
    assert fixture["entity_b"].uuid not in _entity_uuids(results)


@pytest.mark.integration
async def test_search_prefilter_reference_time_range(
        knowledge_base, graph_store,
        tenant_id,
        neo4j_driver,
):
    fixture = await _create_filtered_fixture(graph_store, neo4j_driver, tenant_id)
    filters = SearchFilters(
        reference_time_range=DateRange(
            start=datetime(2024, 1, 1, tzinfo=UTC),
            end=datetime(2024, 3, 31, tzinfo=UTC),
        ),
    )

    results = await knowledge_base.search(
        SEARCH_QUERY,
        tenant_id=tenant_id,
        filters=filters,
        limit=20,
    )

    assert fixture["chunk_a"].uuid in _chunk_uuids(results)
    assert fixture["chunk_b"].uuid not in _chunk_uuids(results)
    assert fixture["cross_fact"].uuid in _fact_uuids(results)


@pytest.mark.integration
async def test_search_prefilter_empty_result_returns_zero_candidates(
        knowledge_base, graph_store,
        tenant_id,
        neo4j_driver,
):
    await _create_filtered_fixture(graph_store, neo4j_driver, tenant_id)
    filters = SearchFilters(document_metadata={"session_id": "missing"})

    results = await knowledge_base.search(
        SEARCH_QUERY,
        tenant_id=tenant_id,
        filters=filters,
        limit=20,
    )

    assert results.chunks == []
    assert results.entities == []
    assert results.facts == []
    assert results.total_candidates == 0

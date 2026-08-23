import pytest

from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.extraction import EntityExtractResult
from agentmem.pipeline import ingest as ingest_module
from agentmem.pipeline.extract_entities import extract_entities_from_chunk
from tests.helpers import (
    REFERENCE_TIME,
    chunk_mention_entity_uuids,
    count_nodes,
    count_relationships,
    list_entity_names,
    list_facts_for_tenant,
    load_document,
)

# Integration UUID sequence (tenant_id fixture consumes the first uuid4).
_CHUNK0_UUID = "00000003-0000-4000-8000-000000000003"


@pytest.mark.integration
async def test_add_document_multi_chunk_creates_chain(knowledge_base, graph_store, tenant_id, neo4j_driver):
    content = load_document("multi_section_long.md")

    report = await knowledge_base.add_document(
        content,
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        title="Acme multi-section report",
        reference_time=REFERENCE_TIME,
    )

    doc = await graph_store.get_document(tenant_id, report.document_uuid)
    chunks = await graph_store.list_chunks_for_document(tenant_id, report.document_uuid)

    assert doc.chunk_count >= 2
    assert len(chunks) == doc.chunk_count
    assert len(chunks) >= 2
    assert [chunk.index for chunk in chunks] == list(range(len(chunks)))
    assert all(chunk.chunk_total == doc.chunk_count for chunk in chunks)

    async with neo4j_driver.session() as session:
        has_chunk = await session.run(
            """
            MATCH (d:Document {uuid: $doc_uuid, tenant_id: $tenant_id})-[:HAS_CHUNK]->(c:Chunk)
            RETURN count(c) AS count
            """,
            doc_uuid=report.document_uuid,
            tenant_id=tenant_id,
        )
        assert (await has_chunk.single())["count"] == doc.chunk_count

        next_count = await session.run(
            """
            MATCH (d:Document {uuid: $doc_uuid, tenant_id: $tenant_id})-[:HAS_CHUNK]->(c0:Chunk)
            MATCH (c0)-[:NEXT_CHUNK]->(:Chunk)
            RETURN count(*) AS count
            """,
            doc_uuid=report.document_uuid,
            tenant_id=tenant_id,
        )
        assert (await next_count.single())["count"] == doc.chunk_count - 1

    assert report.entities_created >= 1 or report.entities_merged >= 1
    assert report.facts_created >= 1
    assert report.facts_merged >= 0
    assert report.facts_rejected == 0
    entity_names = await list_entity_names(knowledge_base._graph, tenant_id)
    assert entity_names.count("Acme Corp") == 1
    assert await count_nodes(knowledge_base._graph, tenant_id, "Entity") >= 1
    assert await count_nodes(knowledge_base._graph, tenant_id, "Chunk") == doc.chunk_count
    assert await count_relationships(knowledge_base._graph, tenant_id, "RELATES_TO") >= 1
    assert await count_relationships(knowledge_base._graph, tenant_id, "MENTIONS") >= 1


@pytest.mark.integration
async def test_add_document_multi_chunk_carry_through_persist(knowledge_base, graph_store, tenant_id):
    report = await knowledge_base.add_document(
        load_document("multi_section_long.md"),
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    chunks = await graph_store.list_chunks_for_document(tenant_id, report.document_uuid)
    assert len(chunks) >= 2

    chunk0 = next(chunk for chunk in chunks if chunk.index == 0)
    chunk1 = next(chunk for chunk in chunks if chunk.index == 1)
    chunk3 = next(chunk for chunk in chunks if chunk.index == 3)
    assert chunk0.uuid == _CHUNK0_UUID

    facts = await list_facts_for_tenant(knowledge_base._graph, tenant_id)
    chunk0_facts = [
        fact for fact in facts
        if chunk0.uuid in (fact.get("source_chunk_uuids") or [])
    ]
    assert chunk0_facts
    assert all(chunk0.uuid in fact["source_chunk_uuids"] for fact in chunk0_facts)

    chunk3_facts = [
        fact for fact in facts
        if chunk3.uuid in (fact.get("source_chunk_uuids") or [])
    ]
    assert not chunk3_facts
    assert chunk1.uuid != chunk0.uuid


@pytest.mark.integration
async def test_add_document_chunk_scoped_target_set_drops_unmentioned_entities(
        knowledge_base, graph_store,
        tenant_id,
        monkeypatch,
):
    """After chunk 0, chunk 1 target set must not include entities unmentioned in chunk 1."""
    target_sets_by_index: list[list[str]] = []
    original_classify = ingest_module.classify_entities_from_chunk

    async def _recording_classify(**kwargs):
        result = await original_classify(**kwargs)
        target_sets_by_index.append([entity.name for entity in result.target_entities])
        return result

    monkeypatch.setattr(
        ingest_module,
        "classify_entities_from_chunk",
        _recording_classify,
    )

    await knowledge_base.add_document(
        load_document("multi_section_long.md"),
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    assert len(target_sets_by_index) >= 2
    chunk1_names = set(target_sets_by_index[1])
    assert "North America Operations" not in chunk1_names


@pytest.mark.integration
async def test_add_document_entity_carry_through_skips_mentions(
        knowledge_base, graph_store,
        tenant_id,
        monkeypatch,
):
    original_extract = extract_entities_from_chunk
    call_count = 0

    async def _empty_extract_after_first_chunk(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count > 1:
            return EntityExtractResult(changes=[], warnings=[])
        return await original_extract(**kwargs)

    monkeypatch.setattr(
        ingest_module,
        "extract_entities_from_chunk",
        _empty_extract_after_first_chunk,
    )

    report = await knowledge_base.add_document(
        load_document("multi_section_long.md"),
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    chunks = await graph_store.list_chunks_for_document(tenant_id, report.document_uuid)
    chunk0 = next(chunk for chunk in chunks if chunk.index == 0)
    chunk1 = next(chunk for chunk in chunks if chunk.index == 1)

    chunk0_mentions = await chunk_mention_entity_uuids(
        knowledge_base._graph,
        tenant_id,
        chunk0.uuid,
    )
    assert chunk0_mentions

    acme_entity_uuid = next(
        entity_uuid
        for entity_uuid in chunk0_mentions
        if entity_uuid  # carry-through entity from chunk 0 extraction
    )

    chunk1_mentions = await chunk_mention_entity_uuids(
        knowledge_base._graph,
        tenant_id,
        chunk1.uuid,
    )
    assert acme_entity_uuid not in chunk1_mentions

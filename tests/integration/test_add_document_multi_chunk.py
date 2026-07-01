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
    load_document,
)

# Integration UUID sequence (tenant_id fixture consumes the first uuid4).
_CHUNK0_UUID = "00000003-0000-4000-8000-000000000003"
_CHUNK1_UUID = "0000000a-0000-4000-8000-00000000000a"
_CHUNK3_UUID = "0000000c-0000-4000-8000-00000000000c"
_ACME_ENTITY_UUID = "00000004-0000-4000-8000-000000000004"
_CHUNK0_FACT_UUID = "00000007-0000-4000-8000-000000000007"
_CHUNK3_FACT_UUID = "0000000e-0000-4000-8000-00000000000e"


@pytest.mark.integration
async def test_add_document_multi_chunk_creates_chain(knowledge_base, tenant_id, neo4j_driver):
    content = load_document("multi_section_long.md")

    report = await knowledge_base.add_document(
        content,
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        title="Acme multi-section report",
        reference_time=REFERENCE_TIME,
    )

    doc = await knowledge_base.get_document(tenant_id, report.document_uuid)
    chunks = await knowledge_base.list_chunks_for_document(tenant_id, report.document_uuid)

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
async def test_add_document_multi_chunk_carry_through_persist(knowledge_base, tenant_id):
    report = await knowledge_base.add_document(
        load_document("multi_section_long.md"),
        tenant_id=tenant_id,
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        reference_time=REFERENCE_TIME,
    )

    chunks = await knowledge_base.list_chunks_for_document(tenant_id, report.document_uuid)
    assert len(chunks) >= 2

    chunk0 = next(chunk for chunk in chunks if chunk.index == 0)
    chunk1 = next(chunk for chunk in chunks if chunk.index == 1)
    chunk3 = next(chunk for chunk in chunks if chunk.index == 3)
    assert chunk0.uuid == _CHUNK0_UUID
    assert chunk1.uuid == _CHUNK1_UUID
    assert chunk3.uuid == _CHUNK3_UUID

    chunk0_fact = await knowledge_base.get_fact(tenant_id, _CHUNK0_FACT_UUID)
    assert chunk0_fact.source_chunk_uuids == [chunk0.uuid]

    chunk3_fact = await knowledge_base.get_fact(tenant_id, _CHUNK3_FACT_UUID)
    assert chunk3_fact.source_chunk_uuids == [chunk3.uuid]
    assert chunk0.uuid not in chunk3_fact.source_chunk_uuids


@pytest.mark.integration
async def test_add_document_entity_carry_through_skips_mentions(
        knowledge_base,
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

    chunks = await knowledge_base.list_chunks_for_document(tenant_id, report.document_uuid)
    chunk0 = next(chunk for chunk in chunks if chunk.index == 0)
    chunk1 = next(chunk for chunk in chunks if chunk.index == 1)

    chunk0_mentions = await chunk_mention_entity_uuids(
        knowledge_base._graph,
        tenant_id,
        chunk0.uuid,
    )
    assert _ACME_ENTITY_UUID in chunk0_mentions

    chunk1_mentions = await chunk_mention_entity_uuids(
        knowledge_base._graph,
        tenant_id,
        chunk1.uuid,
    )
    assert _ACME_ENTITY_UUID not in chunk1_mentions

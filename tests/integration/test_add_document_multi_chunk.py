import pytest

from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from tests.helpers import (
    REFERENCE_TIME,
    count_nodes,
    count_relationships,
    list_entity_names,
    load_document,
)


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
    assert report.facts_created == 0
    assert report.facts_merged == 0
    assert report.facts_rejected == 0
    entity_names = await list_entity_names(knowledge_base._graph, tenant_id)
    assert entity_names.count("Acme Corp") == 1
    assert await count_nodes(knowledge_base._graph, tenant_id, "Entity") >= 1
    assert await count_nodes(knowledge_base._graph, tenant_id, "Chunk") == doc.chunk_count
    assert await count_relationships(knowledge_base._graph, tenant_id, "MENTIONS") >= 1

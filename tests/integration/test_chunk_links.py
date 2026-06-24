import pytest

from agentmem.models.chunk import ChunkCreate
from agentmem.models.document import DocumentCreate
from agentmem.models.errors import (
    AgentMemValidationError,
    NotFoundError,
)


async def _create_document_with_chunks(knowledge_base, tenant_id, *, chunk_count: int):
    doc = await knowledge_base.create_document(
        tenant_id,
        DocumentCreate(content_hash=f"hash-chunks-{chunk_count}", chunk_count=chunk_count),
    )
    chunks = []
    for index in range(chunk_count):
        chunk = await knowledge_base.create_chunk(
            tenant_id,
            ChunkCreate(
                document_uuid=doc.uuid,
                index=index,
                chunk_total=chunk_count,
                content=f"chunk-{index}",
            ),
        )
        chunks.append(chunk)
    await knowledge_base.link_document_chunks(
        tenant_id,
        doc.uuid,
        [chunk.uuid for chunk in chunks],
    )
    return doc, chunks


@pytest.mark.integration
async def test_multi_chunk_document_has_has_chunk_and_next_chain(knowledge_base, tenant_id, neo4j_driver):
    doc, chunks = await _create_document_with_chunks(knowledge_base, tenant_id, chunk_count=3)

    async with neo4j_driver.session() as session:
        has_chunk = await session.run(
            """
            MATCH (d:Document {uuid: $doc_uuid, tenant_id: $tenant_id})-[:HAS_CHUNK]->(c:Chunk)
            RETURN count(c) AS count
            """,
            doc_uuid=doc.uuid,
            tenant_id=tenant_id,
        )
        assert (await has_chunk.single())["count"] == 3

        next_chain = await session.run(
            """
            MATCH (c0:Chunk {uuid: $c0, tenant_id: $tenant_id})-[:NEXT_CHUNK]->(c1:Chunk {uuid: $c1, tenant_id: $tenant_id})
            RETURN count(*) AS count
            """,
            c0=chunks[0].uuid,
            c1=chunks[1].uuid,
            tenant_id=tenant_id,
        )
        assert (await next_chain.single())["count"] == 1

        next_chain_2 = await session.run(
            """
            MATCH (c0:Chunk {uuid: $c0, tenant_id: $tenant_id})-[:NEXT_CHUNK]->(c1:Chunk {uuid: $c1, tenant_id: $tenant_id})
            RETURN count(*) AS count
            """,
            c0=chunks[1].uuid,
            c1=chunks[2].uuid,
            tenant_id=tenant_id,
        )
        assert (await next_chain_2.single())["count"] == 1

    listed = await knowledge_base.list_chunks_for_document(tenant_id, doc.uuid)
    assert [chunk.index for chunk in listed] == [0, 1, 2]
    assert [chunk.content for chunk in listed] == ["chunk-0", "chunk-1", "chunk-2"]


@pytest.mark.integration
async def test_single_chunk_document_has_no_next_chunk(knowledge_base, tenant_id, neo4j_driver):
    doc, chunks = await _create_document_with_chunks(knowledge_base, tenant_id, chunk_count=1)

    async with neo4j_driver.session() as session:
        has_chunk = await session.run(
            """
            MATCH (d:Document {uuid: $doc_uuid, tenant_id: $tenant_id})-[:HAS_CHUNK]->(c:Chunk)
            RETURN count(c) AS count
            """,
            doc_uuid=doc.uuid,
            tenant_id=tenant_id,
        )
        assert (await has_chunk.single())["count"] == 1

        next_chunk = await session.run(
            """
            MATCH (c:Chunk {uuid: $chunk_uuid, tenant_id: $tenant_id})-[:NEXT_CHUNK]->()
            RETURN count(*) AS count
            """,
            chunk_uuid=chunks[0].uuid,
            tenant_id=tenant_id,
        )
        assert (await next_chunk.single())["count"] == 0


@pytest.mark.integration
async def test_link_rejects_chunk_from_other_document(knowledge_base, tenant_id, neo4j_driver):
    doc_a, chunks_a = await _create_document_with_chunks(knowledge_base, tenant_id, chunk_count=1)
    doc_b = await knowledge_base.create_document(
        tenant_id,
        DocumentCreate(content_hash="hash-other-doc", chunk_count=1),
    )

    with pytest.raises(AgentMemValidationError, match="belongs to document"):
        await knowledge_base.link_document_chunks(tenant_id, doc_b.uuid, [chunks_a[0].uuid])

    async with neo4j_driver.session() as session:
        has_chunk = await session.run(
            """
            MATCH (d:Document {uuid: $doc_uuid, tenant_id: $tenant_id})-[:HAS_CHUNK]->()
            RETURN count(*) AS count
            """,
            doc_uuid=doc_b.uuid,
            tenant_id=tenant_id,
        )
        assert (await has_chunk.single())["count"] == 0


@pytest.mark.integration
async def test_delete_document_cascades_chunks(knowledge_base, tenant_id):
    doc, chunks = await _create_document_with_chunks(knowledge_base, tenant_id, chunk_count=2)
    await knowledge_base.delete_document(tenant_id, doc.uuid)

    with pytest.raises(NotFoundError):
        await knowledge_base.get_document(tenant_id, doc.uuid)
    for chunk in chunks:
        with pytest.raises(NotFoundError):
            await knowledge_base.get_chunk(tenant_id, chunk.uuid)

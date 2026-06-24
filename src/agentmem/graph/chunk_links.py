from agentmem.models.errors import (
    AgentMemValidationError,
    NotFoundError,
)
from neo4j import (
    AsyncSession,
    AsyncTransaction,
)


async def link_document_chunks(
        session: AsyncSession,
        tenant_id: str,
        document_uuid: str,
        chunk_uuids_ordered: list[str],
) -> None:
    if not chunk_uuids_ordered:
        return

    await session.execute_write(
        _link_document_chunks_tx,
        tenant_id,
        document_uuid,
        chunk_uuids_ordered,
    )


async def _link_document_chunks_tx(
        tx: AsyncTransaction,
        tenant_id: str,
        document_uuid: str,
        chunk_uuids_ordered: list[str],
) -> None:
    document = await tx.run(
        """
        MATCH (d:Document {uuid: $document_uuid, tenant_id: $tenant_id})
        RETURN d
        """,
        document_uuid=document_uuid,
        tenant_id=tenant_id,
    )
    if await document.single() is None:
        raise NotFoundError(
            f"Document {document_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Document",
            uuid=document_uuid,
        )

    for chunk_uuid in chunk_uuids_ordered:
        chunk_result = await tx.run(
            """
            MATCH (c:Chunk {uuid: $chunk_uuid, tenant_id: $tenant_id})
            RETURN c.document_uuid AS document_uuid
            """,
            chunk_uuid=chunk_uuid,
            tenant_id=tenant_id,
        )
        record = await chunk_result.single()
        if record is None:
            raise NotFoundError(
                f"Chunk {chunk_uuid!r} not found",
                tenant_id=tenant_id,
                resource_type="Chunk",
                uuid=chunk_uuid,
            )
        if record["document_uuid"] != document_uuid:
            raise AgentMemValidationError(
                f"Chunk {chunk_uuid!r} belongs to document {record['document_uuid']!r}, "
                f"not {document_uuid!r}",
                tenant_id=tenant_id,
            )

    await tx.run(
        """
        MATCH (c:Chunk {tenant_id: $tenant_id})
        WHERE c.uuid IN $chunk_uuids
        OPTIONAL MATCH (c)-[n:NEXT_CHUNK]->(:Chunk {tenant_id: $tenant_id})
        DELETE n
        """,
        tenant_id=tenant_id,
        chunk_uuids=chunk_uuids_ordered,
    )

    for chunk_uuid in chunk_uuids_ordered:
        await tx.run(
            """
            MATCH (d:Document {uuid: $document_uuid, tenant_id: $tenant_id})
            MATCH (c:Chunk {uuid: $chunk_uuid, tenant_id: $tenant_id})
            MERGE (d)-[:HAS_CHUNK]->(c)
            """,
            document_uuid=document_uuid,
            chunk_uuid=chunk_uuid,
            tenant_id=tenant_id,
        )

    if len(chunk_uuids_ordered) <= 1:
        return

    for index in range(len(chunk_uuids_ordered) - 1):
        from_uuid = chunk_uuids_ordered[index]
        to_uuid = chunk_uuids_ordered[index + 1]
        await tx.run(
            """
            MATCH (c0:Chunk {uuid: $from_uuid, tenant_id: $tenant_id})
            MATCH (c1:Chunk {uuid: $to_uuid, tenant_id: $tenant_id})
            MERGE (c0)-[r:NEXT_CHUNK]->(c1)
            SET r.index = $to_index
            """,
            from_uuid=from_uuid,
            to_uuid=to_uuid,
            tenant_id=tenant_id,
            to_index=index + 1,
        )

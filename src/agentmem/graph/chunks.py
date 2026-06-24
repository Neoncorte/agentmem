import uuid
from agentmem.graph.utils import (
    node_to_dict,
    serialize_metadata,
)
from agentmem.models.chunk import (
    Chunk,
    ChunkCreate,
    ChunkUpdate,
)
from agentmem.models.errors import NotFoundError
from neo4j import AsyncSession


async def create_chunk(
        session: AsyncSession,
        tenant_id: str,
        data: ChunkCreate,
) -> Chunk:
    chunk_uuid = str(uuid.uuid4())
    params = {
        "uuid": chunk_uuid,
        "tenant_id": tenant_id,
        "document_uuid": data.document_uuid,
        "index": data.index,
        "chunk_total": data.chunk_total,
        "content": data.content,
        "metadata": serialize_metadata(data.metadata),
    }
    query = """
    CREATE (c:Chunk {
        uuid: $uuid,
        tenant_id: $tenant_id,
        document_uuid: $document_uuid,
        index: $index,
        chunk_total: $chunk_total,
        content: $content,
        metadata: $metadata
    })
    RETURN c
    """
    result = await session.run(query, params)
    record = await result.single()
    if record is None:
        raise RuntimeError("Failed to create chunk")
    return Chunk.model_validate(node_to_dict(record["c"]))


async def get_chunk(
        session: AsyncSession,
        tenant_id: str,
        chunk_uuid: str,
) -> Chunk:
    query = """
    MATCH (c:Chunk {uuid: $uuid, tenant_id: $tenant_id})
    RETURN c
    """
    result = await session.run(query, uuid=chunk_uuid, tenant_id=tenant_id)
    record = await result.single()
    if record is None:
        raise NotFoundError(
            f"Chunk {chunk_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Chunk",
            uuid=chunk_uuid,
        )
    return Chunk.model_validate(node_to_dict(record["c"]))


async def update_chunk(
        session: AsyncSession,
        tenant_id: str,
        chunk_uuid: str,
        data: ChunkUpdate,
) -> Chunk:
    updates = data.model_dump(exclude_unset=True)
    if not updates:
        return await get_chunk(session, tenant_id, chunk_uuid)

    set_clauses: list[str] = []
    params: dict[str, object] = {"uuid": chunk_uuid, "tenant_id": tenant_id}
    for field, value in updates.items():
        if field == "metadata" and value is not None:
            params[field] = serialize_metadata(value)
        else:
            params[field] = value
        set_clauses.append(f"c.{field} = ${field}")

    query = f"""
    MATCH (c:Chunk {{uuid: $uuid, tenant_id: $tenant_id}})
    SET {", ".join(set_clauses)}
    RETURN c
    """
    result = await session.run(query, params)
    record = await result.single()
    if record is None:
        raise NotFoundError(
            f"Chunk {chunk_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Chunk",
            uuid=chunk_uuid,
        )
    return Chunk.model_validate(node_to_dict(record["c"]))


async def delete_chunk(
        session: AsyncSession,
        tenant_id: str,
        chunk_uuid: str,
) -> None:
    query = """
    MATCH (c:Chunk {uuid: $uuid, tenant_id: $tenant_id})
    DETACH DELETE c
    """
    result = await session.run(query, uuid=chunk_uuid, tenant_id=tenant_id)
    summary = await result.consume()
    if summary.counters.nodes_deleted == 0:
        raise NotFoundError(
            f"Chunk {chunk_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Chunk",
            uuid=chunk_uuid,
        )


async def list_chunks_for_document(
        session: AsyncSession,
        tenant_id: str,
        document_uuid: str,
) -> list[Chunk]:
    query = """
    MATCH (c:Chunk {document_uuid: $document_uuid, tenant_id: $tenant_id})
    RETURN c
    ORDER BY c.index
    """
    result = await session.run(
        query,
        document_uuid=document_uuid,
        tenant_id=tenant_id,
    )
    records = await result.data()
    return [Chunk.model_validate(node_to_dict(record["c"])) for record in records]

import uuid
from agentmem.graph.utils import (
    node_to_dict,
    serialize_metadata,
)
from agentmem.models.document import (
    Document,
    DocumentCreate,
    DocumentUpdate,
)
from agentmem.models.errors import (
    AgentMemValidationError,
    NotFoundError,
)
from datetime import (
    UTC,
    datetime,
)
from neo4j import AsyncSession
from neo4j.exceptions import ConstraintError


async def create_document(
        session: AsyncSession,
        tenant_id: str,
        data: DocumentCreate,
) -> Document:
    document_uuid = str(uuid.uuid4())
    now = datetime.now(tz=UTC)
    reference_time = data.reference_time or now
    params = {
        "uuid": document_uuid,
        "tenant_id": tenant_id,
        "title": data.title,
        "content_type": data.content_type.value,
        "source_type": data.source_type.value,
        "source_actor": data.source_actor,
        "content_hash": data.content_hash,
        "ingested_at": now,
        "reference_time": reference_time,
        "metadata": serialize_metadata(data.metadata),
        "status": data.status.value,
        "chunk_count": data.chunk_count,
    }
    query = """
    CREATE (d:Document {
        uuid: $uuid,
        tenant_id: $tenant_id,
        title: $title,
        content_type: $content_type,
        source_type: $source_type,
        source_actor: $source_actor,
        content_hash: $content_hash,
        ingested_at: $ingested_at,
        reference_time: $reference_time,
        metadata: $metadata,
        status: $status,
        chunk_count: $chunk_count
    })
    RETURN d
    """
    try:
        result = await session.run(query, params)
        record = await result.single()
    except ConstraintError as exc:
        raise AgentMemValidationError(
            f"Document with content_hash {data.content_hash!r} already exists for tenant",
            tenant_id=tenant_id,
        ) from exc
    if record is None:
        raise RuntimeError("Failed to create document")
    return Document.model_validate(node_to_dict(record["d"]))


async def get_document(
        session: AsyncSession,
        tenant_id: str,
        document_uuid: str,
) -> Document:
    query = """
    MATCH (d:Document {uuid: $uuid, tenant_id: $tenant_id})
    RETURN d
    """
    result = await session.run(query, uuid=document_uuid, tenant_id=tenant_id)
    record = await result.single()
    if record is None:
        raise NotFoundError(
            f"Document {document_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Document",
            uuid=document_uuid,
        )
    return Document.model_validate(node_to_dict(record["d"]))


async def update_document(
        session: AsyncSession,
        tenant_id: str,
        document_uuid: str,
        data: DocumentUpdate,
) -> Document:
    updates = data.model_dump(exclude_unset=True)
    if not updates:
        return await get_document(session, tenant_id, document_uuid)

    set_clauses: list[str] = []
    params: dict[str, object] = {"uuid": document_uuid, "tenant_id": tenant_id}
    for field, value in updates.items():
        if field == "status" and value is not None:
            params[field] = value.value
        elif field == "metadata" and value is not None:
            params[field] = serialize_metadata(value)
        else:
            params[field] = value
        set_clauses.append(f"d.{field} = ${field}")

    query = f"""
    MATCH (d:Document {{uuid: $uuid, tenant_id: $tenant_id}})
    SET {", ".join(set_clauses)}
    RETURN d
    """
    result = await session.run(query, params)
    record = await result.single()
    if record is None:
        raise NotFoundError(
            f"Document {document_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Document",
            uuid=document_uuid,
        )
    return Document.model_validate(node_to_dict(record["d"]))


async def delete_document(
        session: AsyncSession,
        tenant_id: str,
        document_uuid: str,
) -> None:
    query = """
    MATCH (d:Document {uuid: $uuid, tenant_id: $tenant_id})
    OPTIONAL MATCH (d)-[:HAS_CHUNK]->(c:Chunk {tenant_id: $tenant_id})
    DETACH DELETE d, c
    """
    result = await session.run(query, uuid=document_uuid, tenant_id=tenant_id)
    summary = await result.consume()
    if summary.counters.nodes_deleted == 0:
        raise NotFoundError(
            f"Document {document_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Document",
            uuid=document_uuid,
        )

import uuid
from datetime import (
    UTC,
    datetime,
)

from neo4j import (
    AsyncSession,
    AsyncTransaction,
)
from neo4j.exceptions import ConstraintError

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


def _promoted_property_name(key: str) -> str:
    return f"metadata_{key}"


async def create_document(
    session: AsyncSession,
    tenant_id: str,
    data: DocumentCreate,
    *,
    promoted_metadata: dict[str, object] | None = None,
) -> Document:
    document_uuid = str(uuid.uuid4())
    now = datetime.now(tz=UTC)
    reference_time = data.reference_time or now
    params: dict[str, object] = {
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
        "chunk_count": data.chunk_count,
    }
    set_clauses = [
        "uuid: $uuid",
        "tenant_id: $tenant_id",
        "title: $title",
        "content_type: $content_type",
        "source_type: $source_type",
        "source_actor: $source_actor",
        "content_hash: $content_hash",
        "ingested_at: $ingested_at",
        "reference_time: $reference_time",
        "metadata: $metadata",
        "chunk_count: $chunk_count",
    ]
    for key, value in (promoted_metadata or {}).items():
        prop = _promoted_property_name(key)
        param_name = f"promoted_{key}"
        params[param_name] = value
        set_clauses.append(f"{prop}: ${param_name}")

    query = f"""
    CREATE (d:Document {{
        {", ".join(set_clauses)}
    }})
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


async def document_exists_by_content_hash(
    session: AsyncSession,
    tenant_id: str,
    content_hash: str,
) -> bool:
    result = await session.run(
        """
        MATCH (d:Document {tenant_id: $tenant_id, content_hash: $content_hash})
        RETURN count(d) AS count
        """,
        tenant_id=tenant_id,
        content_hash=content_hash,
    )
    record = await result.single()
    return int(record["count"]) > 0


async def find_incomplete_document_uuid(
    session: AsyncSession,
    tenant_id: str,
    content_hash: str,
) -> str | None:
    """Return the document left with missing chunks by an ingest that was killed midway."""
    result = await session.run(
        """
        MATCH (d:Document {tenant_id: $tenant_id, content_hash: $content_hash})
        OPTIONAL MATCH (c:Chunk {tenant_id: $tenant_id, document_uuid: d.uuid})
        WITH d, count(c) AS persisted_chunks
        WHERE persisted_chunks < d.chunk_count
        RETURN d.uuid AS uuid
        """,
        tenant_id=tenant_id,
        content_hash=content_hash,
    )
    record = await result.single()
    return record["uuid"] if record is not None else None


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
        if field == "metadata" and value is not None:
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
    await session.execute_write(
        _delete_document_cascade_tx,
        tenant_id,
        document_uuid,
    )


async def _delete_document_cascade_tx(
    tx: AsyncTransaction,
    tenant_id: str,
    document_uuid: str,
) -> None:
    doc_result = await tx.run(
        """
        MATCH (d:Document {uuid: $document_uuid, tenant_id: $tenant_id})
        RETURN d
        """,
        document_uuid=document_uuid,
        tenant_id=tenant_id,
    )
    if await doc_result.single() is None:
        raise NotFoundError(
            f"Document {document_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Document",
            uuid=document_uuid,
        )

    chunk_result = await tx.run(
        """
        MATCH (c:Chunk {document_uuid: $document_uuid, tenant_id: $tenant_id})
        RETURN collect(c.uuid) AS chunk_uuids
        """,
        document_uuid=document_uuid,
        tenant_id=tenant_id,
    )
    chunk_record = await chunk_result.single()
    chunk_uuids: list[str] = chunk_record["chunk_uuids"] if chunk_record else []

    if chunk_uuids:
        await tx.run(
            """
            UNWIND $chunk_uuids AS chunk_uuid
            MATCH ()-[r:RELATES_TO {tenant_id: $tenant_id}]->()
            WHERE chunk_uuid IN r.source_chunk_uuids
            WITH r, [u IN r.source_chunk_uuids WHERE NOT u IN $chunk_uuids] AS remaining
            WHERE size(remaining) = 0
            DELETE r
            """,
            chunk_uuids=chunk_uuids,
            tenant_id=tenant_id,
        )
        await tx.run(
            """
            UNWIND $chunk_uuids AS chunk_uuid
            MATCH ()-[r:RELATES_TO {tenant_id: $tenant_id}]->()
            WHERE chunk_uuid IN r.source_chunk_uuids
            WITH r, [u IN r.source_chunk_uuids WHERE NOT u IN $chunk_uuids] AS remaining
            WHERE size(remaining) > 0
            SET r.source_chunk_uuids = remaining
            """,
            chunk_uuids=chunk_uuids,
            tenant_id=tenant_id,
        )

        entity_result = await tx.run(
            """
            UNWIND $chunk_uuids AS chunk_uuid
            MATCH (c:Chunk {uuid: chunk_uuid, tenant_id: $tenant_id})-[m:MENTIONS]->(e:Entity)
            RETURN collect(DISTINCT e.uuid) AS entity_uuids
            """,
            chunk_uuids=chunk_uuids,
            tenant_id=tenant_id,
        )
        entity_record = await entity_result.single()
        candidate_entity_uuids: list[str] = entity_record["entity_uuids"] if entity_record else []

        await tx.run(
            """
            UNWIND $chunk_uuids AS chunk_uuid
            MATCH (c:Chunk {uuid: chunk_uuid, tenant_id: $tenant_id})-[m:MENTIONS]->()
            DELETE m
            """,
            chunk_uuids=chunk_uuids,
            tenant_id=tenant_id,
        )

        if candidate_entity_uuids:
            await tx.run(
                """
                UNWIND $entity_uuids AS entity_uuid
                MATCH (e:Entity {uuid: entity_uuid, tenant_id: $tenant_id})
                WHERE NOT (()-[:MENTIONS]->(e))
                  AND NOT (e)-[:RELATES_TO {tenant_id: $tenant_id}]-()
                  AND NOT ()-[:RELATES_TO {tenant_id: $tenant_id}]->(e)
                DETACH DELETE e
                """,
                entity_uuids=candidate_entity_uuids,
                tenant_id=tenant_id,
            )

        await tx.run(
            """
            MATCH (c:Chunk {document_uuid: $document_uuid, tenant_id: $tenant_id})
            DETACH DELETE c
            """,
            document_uuid=document_uuid,
            tenant_id=tenant_id,
        )

    delete_doc = await tx.run(
        """
        MATCH (d:Document {uuid: $document_uuid, tenant_id: $tenant_id})
        DETACH DELETE d
        RETURN count(d) AS deleted
        """,
        document_uuid=document_uuid,
        tenant_id=tenant_id,
    )
    delete_record = await delete_doc.single()
    if delete_record is None or delete_record["deleted"] == 0:
        raise NotFoundError(
            f"Document {document_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Document",
            uuid=document_uuid,
        )

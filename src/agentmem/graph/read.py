from agentmem.graph.facts import relationship_to_fact
from agentmem.graph.utils import node_to_dict
from agentmem.models.chunk import Chunk
from agentmem.models.document import Document
from agentmem.models.entity import Entity
from agentmem.models.errors import NotFoundError
from agentmem.models.fact import Fact
from neo4j import AsyncSession


def _entity_from_node(node: object) -> Entity:
    return Entity.model_validate(node_to_dict(node))


def _chunk_from_node(node: object) -> Chunk:
    return Chunk.model_validate(node_to_dict(node))


def _document_from_node(node: object) -> Document:
    return Document.model_validate(node_to_dict(node))


async def list_incident_facts_for_entity(
        session: AsyncSession,
        *,
        tenant_id: str,
        entity_uuid: str,
        limit: int,
) -> list[tuple[Fact, Entity, Entity]]:
    result = await session.run(
        """
        MATCH (e:Entity {uuid: $entity_uuid, tenant_id: $tenant_id})
        MATCH (e)-[r:RELATES_TO {tenant_id: $tenant_id}]-(:Entity {tenant_id: $tenant_id})
        WITH DISTINCT r
        MATCH (source:Entity {tenant_id: $tenant_id})-[r]->(target:Entity {tenant_id: $tenant_id})
        RETURN r, source, target
        ORDER BY r.created_at DESC
        LIMIT $limit
        """,
        entity_uuid=entity_uuid,
        tenant_id=tenant_id,
        limit=limit,
    )

    facts: list[tuple[Fact, Entity, Entity]] = []
    async for record in result:
        source = _entity_from_node(record["source"])
        target = _entity_from_node(record["target"])
        facts.append(
            (
                relationship_to_fact(
                    record["r"],
                    source_entity_uuid=source.uuid,
                    target_entity_uuid=target.uuid,
                ),
                source,
                target,
            ),
        )

    if facts:
        return facts

    entity_result = await session.run(
        """
        MATCH (e:Entity {uuid: $entity_uuid, tenant_id: $tenant_id})
        RETURN e
        """,
        entity_uuid=entity_uuid,
        tenant_id=tenant_id,
    )
    entity_record = await entity_result.single()
    if entity_record is None:
        raise NotFoundError(
            f"Entity {entity_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Entity",
            uuid=entity_uuid,
        )
    return []


async def load_chunk_document_pairs(
        session: AsyncSession,
        *,
        tenant_id: str,
        chunk_uuids: list[str],
) -> list[tuple[str, Chunk, Document]]:
    if not chunk_uuids:
        return []
    result = await session.run(
        """
        UNWIND $chunk_uuids AS chunk_uuid
        MATCH (c:Chunk {uuid: chunk_uuid, tenant_id: $tenant_id})
        MATCH (d:Document {uuid: c.document_uuid, tenant_id: $tenant_id})
        RETURN chunk_uuid, c, d
        ORDER BY c.index
        """,
        chunk_uuids=chunk_uuids,
        tenant_id=tenant_id,
    )
    records = await result.data()
    return [
        (
            record["chunk_uuid"],
            _chunk_from_node(record["c"]),
            _document_from_node(record["d"]),
        )
        for record in records
    ]


async def load_chunk_document_pair(
        session: AsyncSession,
        *,
        tenant_id: str,
        chunk_uuid: str,
) -> tuple[Chunk, Document]:
    result = await session.run(
        """
        MATCH (c:Chunk {uuid: $chunk_uuid, tenant_id: $tenant_id})
        MATCH (d:Document {uuid: c.document_uuid, tenant_id: $tenant_id})
        RETURN c, d
        """,
        chunk_uuid=chunk_uuid,
        tenant_id=tenant_id,
    )
    record = await result.single()
    if record is None:
        raise NotFoundError(
            f"Chunk {chunk_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Chunk",
            uuid=chunk_uuid,
        )
    return _chunk_from_node(record["c"]), _document_from_node(record["d"])

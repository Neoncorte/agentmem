import uuid
from agentmem.graph.utils import node_to_dict
from agentmem.models.entity import (
    Entity,
    EntityCreate,
    EntityUpdate,
)
from agentmem.models.errors import NotFoundError
from datetime import (
    UTC,
    datetime,
)
from neo4j import AsyncSession


async def create_entity(
        session: AsyncSession,
        tenant_id: str,
        data: EntityCreate,
) -> Entity:
    entity_uuid = str(uuid.uuid4())
    now = datetime.now(tz=UTC)
    params = {
        "uuid": entity_uuid,
        "tenant_id": tenant_id,
        "canonical_name": data.canonical_name,
        "summary": data.summary,
        "name_embedding": data.name_embedding,
        "entity_type": data.entity_type,
        "aliases": data.aliases,
        "created_at": now,
        "updated_at": now,
    }
    query = """
    CREATE (e:Entity {
        uuid: $uuid,
        tenant_id: $tenant_id,
        canonical_name: $canonical_name,
        summary: $summary,
        name_embedding: $name_embedding,
        entity_type: $entity_type,
        aliases: $aliases,
        created_at: $created_at,
        updated_at: $updated_at
    })
    RETURN e
    """
    result = await session.run(query, params)
    record = await result.single()
    if record is None:
        raise RuntimeError("Failed to create entity")
    return Entity.model_validate(node_to_dict(record["e"]))


async def get_entity(
        session: AsyncSession,
        tenant_id: str,
        entity_uuid: str,
) -> Entity:
    query = """
    MATCH (e:Entity {uuid: $uuid, tenant_id: $tenant_id})
    RETURN e
    """
    result = await session.run(query, uuid=entity_uuid, tenant_id=tenant_id)
    record = await result.single()
    if record is None:
        raise NotFoundError(
            f"Entity {entity_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Entity",
            uuid=entity_uuid,
        )
    return Entity.model_validate(node_to_dict(record["e"]))


async def update_entity(
        session: AsyncSession,
        tenant_id: str,
        entity_uuid: str,
        data: EntityUpdate,
) -> Entity:
    updates = data.model_dump(exclude_unset=True)
    if not updates:
        return await get_entity(session, tenant_id, entity_uuid)

    updates["updated_at"] = datetime.now(tz=UTC)
    set_clauses: list[str] = []
    params: dict[str, object] = {"uuid": entity_uuid, "tenant_id": tenant_id}
    for field, value in updates.items():
        params[field] = value
        set_clauses.append(f"e.{field} = ${field}")

    query = f"""
    MATCH (e:Entity {{uuid: $uuid, tenant_id: $tenant_id}})
    SET {", ".join(set_clauses)}
    RETURN e
    """
    result = await session.run(query, params)
    record = await result.single()
    if record is None:
        raise NotFoundError(
            f"Entity {entity_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Entity",
            uuid=entity_uuid,
        )
    return Entity.model_validate(node_to_dict(record["e"]))


async def delete_entity(
        session: AsyncSession,
        tenant_id: str,
        entity_uuid: str,
) -> None:
    query = """
    MATCH (e:Entity {uuid: $uuid, tenant_id: $tenant_id})
    OPTIONAL MATCH (e)-[r:RELATES_TO {tenant_id: $tenant_id}]-()
    DELETE r, e
    """
    result = await session.run(query, uuid=entity_uuid, tenant_id=tenant_id)
    summary = await result.consume()
    if summary.counters.nodes_deleted == 0:
        raise NotFoundError(
            f"Entity {entity_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Entity",
            uuid=entity_uuid,
        )

import uuid
from agentmem.config import CLASSIFY_VOCAB_CAP
from agentmem.graph.utils import node_to_dict
from agentmem.models.entity import (
    Entity,
    EntityCreate,
    EntityUpdate,
)
from agentmem.models.errors import NotFoundError
from agentmem.pipeline.vocab_cap import apply_vocab_cap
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
        "qualifier": data.qualifier,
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
        qualifier: $qualifier,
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


async def find_entity_by_normalized_name(
        session: AsyncSession,
        tenant_id: str,
        normalized: str,
) -> Entity | None:
    query = """
    MATCH (e:Entity {tenant_id: $tenant_id})
    WHERE toLower(trim(e.canonical_name)) = $normalized
       OR ANY(a IN e.aliases WHERE toLower(trim(a)) = $normalized)
    RETURN e
    LIMIT 1
    """
    result = await session.run(query, tenant_id=tenant_id, normalized=normalized)
    record = await result.single()
    if record is None:
        return None
    return Entity.model_validate(node_to_dict(record["e"]))


async def list_entity_type_frequencies(
        session: AsyncSession,
        tenant_id: str,
) -> list[tuple[str, int]]:
    query = """
    MATCH (e:Entity {tenant_id: $tenant_id})
    WHERE e.entity_type IS NOT NULL AND trim(e.entity_type) <> ""
    RETURN e.entity_type AS entity_type, count(e) AS frequency
    ORDER BY entity_type
    """
    result = await session.run(query, tenant_id=tenant_id)
    records = await result.data()
    return [
        (record["entity_type"], int(record["frequency"]))
        for record in records
        if record.get("entity_type")
    ]


async def list_distinct_entity_types(
        session: AsyncSession,
        tenant_id: str,
) -> list[str]:
    frequencies = await list_entity_type_frequencies(session, tenant_id)
    return sorted(entity_type for entity_type, _ in frequencies)


async def list_entity_types_for_classify_prompt(
        session: AsyncSession,
        tenant_id: str,
        *,
        cap: int | None = None,
) -> tuple[list[str], bool, int]:
    limit = CLASSIFY_VOCAB_CAP if cap is None else cap
    frequencies = await list_entity_type_frequencies(session, tenant_id)
    total_count = len(frequencies)
    capped = total_count > limit
    entity_types = apply_vocab_cap(frequencies, cap=limit)
    return entity_types, capped, total_count


async def merge_entity_aliases(
        session: AsyncSession,
        tenant_id: str,
        entity_uuid: str,
        new_aliases: list[str],
) -> Entity:
    now = datetime.now(tz=UTC)
    query = """
    MATCH (e:Entity {uuid: $uuid, tenant_id: $tenant_id})
    SET e.aliases = [x IN e.aliases + $new_aliases WHERE x IS NOT NULL AND trim(x) <> ""]
    WITH e
    SET e.aliases = reduce(
        acc = [],
        x IN e.aliases |
        CASE WHEN x IN acc THEN acc ELSE acc + x END
    )
    SET e.updated_at = $updated_at
    RETURN e
    """
    result = await session.run(
        query,
        uuid=entity_uuid,
        tenant_id=tenant_id,
        new_aliases=new_aliases,
        updated_at=now,
    )
    record = await result.single()
    if record is None:
        raise NotFoundError(
            f"Entity {entity_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Entity",
            uuid=entity_uuid,
        )
    return Entity.model_validate(node_to_dict(record["e"]))

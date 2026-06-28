import uuid
from agentmem.graph.utils import (
    node_to_dict,
    to_python_datetime,
)
from agentmem.models.errors import NotFoundError
from agentmem.models.fact import (
    Fact,
    FactCreate,
    FactUpdate,
)
from datetime import (
    UTC,
    datetime,
)
from neo4j import AsyncSession


def _relationship_to_fact(
        relationship: object,
        *,
        source_entity_uuid: str,
        target_entity_uuid: str,
) -> Fact:
    data = dict(relationship)
    for key in ("created_at", "valid_at", "invalid_at", "expired_at", "reference_time"):
        if key in data:
            data[key] = to_python_datetime(data[key])
    data["source_entity_uuid"] = source_entity_uuid
    data["target_entity_uuid"] = target_entity_uuid
    return Fact.model_validate(data)


async def create_fact(
        session: AsyncSession,
        tenant_id: str,
        data: FactCreate,
) -> Fact:
    fact_uuid = str(uuid.uuid4())
    now = datetime.now(tz=UTC)
    params = {
        "fact_uuid": fact_uuid,
        "tenant_id": tenant_id,
        "source_uuid": data.source_entity_uuid,
        "target_uuid": data.target_entity_uuid,
        "predicate": data.predicate,
        "fact": data.fact,
        "source_chunk_uuids": data.source_chunk_uuids,
        "fact_embedding": data.fact_embedding,
        "fact_hash": data.fact_hash,
        "valid_at": data.valid_at,
        "invalid_at": data.invalid_at,
        "expired_at": data.expired_at,
        "reference_time": data.reference_time,
        "created_at": now,
    }
    query = """
    MATCH (a:Entity {uuid: $source_uuid, tenant_id: $tenant_id})
    MATCH (b:Entity {uuid: $target_uuid, tenant_id: $tenant_id})
    CREATE (a)-[r:RELATES_TO {
        uuid: $fact_uuid,
        tenant_id: $tenant_id,
        predicate: $predicate,
        fact: $fact,
        source_chunk_uuids: $source_chunk_uuids,
        fact_embedding: $fact_embedding,
        fact_hash: $fact_hash,
        valid_at: $valid_at,
        invalid_at: $invalid_at,
        expired_at: $expired_at,
        reference_time: $reference_time,
        created_at: $created_at
    }]->(b)
    RETURN r, a.uuid AS source_entity_uuid, b.uuid AS target_entity_uuid
    """
    result = await session.run(query, params)
    record = await result.single()
    if record is None:
        raise NotFoundError(
            "One or both entities not found for fact creation",
            tenant_id=tenant_id,
            resource_type="Entity",
            uuid=data.source_entity_uuid,
        )
    return _relationship_to_fact(
        record["r"],
        source_entity_uuid=record["source_entity_uuid"],
        target_entity_uuid=record["target_entity_uuid"],
    )


async def get_fact(
        session: AsyncSession,
        tenant_id: str,
        fact_uuid: str,
) -> Fact:
    query = """
    MATCH (a:Entity {tenant_id: $tenant_id})-[r:RELATES_TO {uuid: $uuid, tenant_id: $tenant_id}]->(b:Entity {tenant_id: $tenant_id})
    RETURN r, a.uuid AS source_entity_uuid, b.uuid AS target_entity_uuid
    """
    result = await session.run(query, uuid=fact_uuid, tenant_id=tenant_id)
    record = await result.single()
    if record is None:
        raise NotFoundError(
            f"Fact {fact_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Fact",
            uuid=fact_uuid,
        )
    return _relationship_to_fact(
        record["r"],
        source_entity_uuid=record["source_entity_uuid"],
        target_entity_uuid=record["target_entity_uuid"],
    )


async def update_fact(
        session: AsyncSession,
        tenant_id: str,
        fact_uuid: str,
        data: FactUpdate,
) -> Fact:
    updates = data.model_dump(exclude_unset=True)
    if not updates:
        return await get_fact(session, tenant_id, fact_uuid)

    set_clauses: list[str] = []
    params: dict[str, object] = {"uuid": fact_uuid, "tenant_id": tenant_id}
    for field, value in updates.items():
        params[field] = value
        set_clauses.append(f"r.{field} = ${field}")

    query = f"""
    MATCH (a:Entity {{tenant_id: $tenant_id}})-[r:RELATES_TO {{uuid: $uuid, tenant_id: $tenant_id}}]->(b:Entity {{tenant_id: $tenant_id}})
    SET {", ".join(set_clauses)}
    RETURN r, a.uuid AS source_entity_uuid, b.uuid AS target_entity_uuid
    """
    result = await session.run(query, params)
    record = await result.single()
    if record is None:
        raise NotFoundError(
            f"Fact {fact_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Fact",
            uuid=fact_uuid,
        )
    return _relationship_to_fact(
        record["r"],
        source_entity_uuid=record["source_entity_uuid"],
        target_entity_uuid=record["target_entity_uuid"],
    )


async def delete_fact(
        session: AsyncSession,
        tenant_id: str,
        fact_uuid: str,
) -> None:
    query = """
    MATCH ()-[r:RELATES_TO {uuid: $uuid, tenant_id: $tenant_id}]->()
    DELETE r
    """
    result = await session.run(query, uuid=fact_uuid, tenant_id=tenant_id)
    summary = await result.consume()
    if summary.counters.relationships_deleted == 0:
        raise NotFoundError(
            f"Fact {fact_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Fact",
            uuid=fact_uuid,
        )


async def find_fact_by_hash_in_group(
        session: AsyncSession,
        tenant_id: str,
        source_uuid: str,
        target_uuid: str,
        fact_hash: str,
) -> Fact | None:
    query = """
    MATCH (a:Entity {uuid: $source_uuid, tenant_id: $tenant_id})
          -[r:RELATES_TO {tenant_id: $tenant_id, fact_hash: $fact_hash}]
          ->(b:Entity {uuid: $target_uuid, tenant_id: $tenant_id})
    RETURN r, a.uuid AS source_entity_uuid, b.uuid AS target_entity_uuid
    """
    result = await session.run(
        query,
        tenant_id=tenant_id,
        source_uuid=source_uuid,
        target_uuid=target_uuid,
        fact_hash=fact_hash,
    )
    record = await result.single()
    if record is None:
        return None
    return _relationship_to_fact(
        record["r"],
        source_entity_uuid=record["source_entity_uuid"],
        target_entity_uuid=record["target_entity_uuid"],
    )


async def find_fact_by_dedup_key(
        session: AsyncSession,
        tenant_id: str,
        source_uuid: str,
        target_uuid: str,
        predicate: str,
        fact_hash: str,
) -> Fact | None:
    query = """
    MATCH (a:Entity {uuid: $source_uuid, tenant_id: $tenant_id})
          -[r:RELATES_TO {tenant_id: $tenant_id, predicate: $predicate, fact_hash: $fact_hash}]
          ->(b:Entity {uuid: $target_uuid, tenant_id: $tenant_id})
    RETURN r, a.uuid AS source_entity_uuid, b.uuid AS target_entity_uuid
    """
    result = await session.run(
        query,
        tenant_id=tenant_id,
        source_uuid=source_uuid,
        target_uuid=target_uuid,
        predicate=predicate,
        fact_hash=fact_hash,
    )
    record = await result.single()
    if record is None:
        return None
    return _relationship_to_fact(
        record["r"],
        source_entity_uuid=record["source_entity_uuid"],
        target_entity_uuid=record["target_entity_uuid"],
    )


async def append_fact_provenance(
        session: AsyncSession,
        tenant_id: str,
        fact_uuid: str,
        chunk_uuid: str,
) -> Fact:
    query = """
    MATCH ()-[r:RELATES_TO {uuid: $fact_uuid, tenant_id: $tenant_id}]->()
    SET r.source_chunk_uuids = [
        x IN r.source_chunk_uuids + [$chunk_uuid]
        WHERE NOT x IN r.source_chunk_uuids
    ]
    WITH r
    MATCH (a:Entity {tenant_id: $tenant_id})-[r]->(b:Entity {tenant_id: $tenant_id})
    RETURN r, a.uuid AS source_entity_uuid, b.uuid AS target_entity_uuid
    """
    result = await session.run(
        query,
        fact_uuid=fact_uuid,
        tenant_id=tenant_id,
        chunk_uuid=chunk_uuid,
    )
    record = await result.single()
    if record is None:
        raise NotFoundError(
            f"Fact {fact_uuid!r} not found",
            tenant_id=tenant_id,
            resource_type="Fact",
            uuid=fact_uuid,
        )
    return _relationship_to_fact(
        record["r"],
        source_entity_uuid=record["source_entity_uuid"],
        target_entity_uuid=record["target_entity_uuid"],
    )


async def list_distinct_predicates(
        session: AsyncSession,
        tenant_id: str,
) -> list[str]:
    query = """
    MATCH ()-[r:RELATES_TO {tenant_id: $tenant_id}]->()
    RETURN DISTINCT r.predicate AS predicate
    ORDER BY predicate
    """
    result = await session.run(query, tenant_id=tenant_id)
    records = await result.data()
    return [record["predicate"] for record in records if record.get("predicate")]

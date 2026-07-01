import uuid
from agentmem.config import CLASSIFY_VOCAB_CAP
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
from agentmem.pipeline.vocab_cap import apply_vocab_cap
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
    SET r.source_chunk_uuids = CASE
        WHEN $chunk_uuid IN r.source_chunk_uuids
        THEN r.source_chunk_uuids
        ELSE r.source_chunk_uuids + [$chunk_uuid]
    END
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


async def list_predicate_frequencies(
        session: AsyncSession,
        tenant_id: str,
) -> list[tuple[str, int]]:
    query = """
    MATCH ()-[r:RELATES_TO {tenant_id: $tenant_id}]->()
    WHERE r.predicate IS NOT NULL AND trim(r.predicate) <> ""
    RETURN r.predicate AS predicate, count(r) AS frequency
    ORDER BY predicate
    """
    result = await session.run(query, tenant_id=tenant_id)
    records = await result.data()
    return [
        (record["predicate"], int(record["frequency"]))
        for record in records
        if record.get("predicate")
    ]


async def list_distinct_predicates(
        session: AsyncSession,
        tenant_id: str,
) -> list[str]:
    frequencies = await list_predicate_frequencies(session, tenant_id)
    return sorted(predicate for predicate, _ in frequencies)


async def list_predicates_for_classify_prompt(
        session: AsyncSession,
        tenant_id: str,
        *,
        cap: int | None = None,
) -> tuple[list[str], bool, int]:
    limit = CLASSIFY_VOCAB_CAP if cap is None else cap
    frequencies = await list_predicate_frequencies(session, tenant_id)
    total_count = len(frequencies)
    capped = total_count > limit
    predicates = apply_vocab_cap(frequencies, cap=limit)
    return predicates, capped, total_count


async def expand_incident_facts(
        session: AsyncSession,
        *,
        tenant_id: str,
        seed_entity_uuids: list[str],
        max_edges: int,
        allowed_chunk_uuids: frozenset[str] | None = None,
) -> list:
    """1-hop RELATES_TO expansion from seed entities; returns GraphHopEdge rows."""
    from agentmem.search.graph_hop import GraphHopEdge

    del max_edges

    if not seed_entity_uuids:
        return []

    params: dict[str, object] = {
        "tenant_id": tenant_id,
        "seed_entity_uuids": seed_entity_uuids,
    }
    prefilter_clause = ""
    if allowed_chunk_uuids is not None:
        params["allowed_chunk_uuids"] = list(allowed_chunk_uuids)
        prefilter_clause = (
            "AND ANY(u IN r.source_chunk_uuids WHERE u IN $allowed_chunk_uuids)"
        )

    result = await session.run(
        f"""
        UNWIND $seed_entity_uuids AS seed_uuid
        MATCH (e:Entity {{uuid: seed_uuid, tenant_id: $tenant_id}})
              -[r:RELATES_TO {{tenant_id: $tenant_id}}]-
              (:Entity {{tenant_id: $tenant_id}})
        WHERE true {prefilter_clause}
        RETURN r.uuid AS fact_uuid,
               seed_uuid AS seed_entity_uuid,
               r.source_chunk_uuids AS source_chunk_uuids
        """,
        params,
    )
    records = await result.data()
    return [
        GraphHopEdge(
            fact_uuid=record["fact_uuid"],
            seed_entity_uuid=record["seed_entity_uuid"],
            source_chunk_uuids=record.get("source_chunk_uuids") or [],
        )
        for record in records
    ]

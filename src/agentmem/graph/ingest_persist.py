import uuid
from agentmem.graph.utils import serialize_metadata
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from dataclasses import dataclass
from datetime import (
    UTC,
    datetime,
)
from neo4j import AsyncTransaction


@dataclass
class EntityWrite:
    action: str
    entity_uuid: str
    canonical_name: str
    qualifier: str
    summary: str
    entity_type: str | None
    aliases: list[str]
    name_embedding: list[float] | None


@dataclass
class FactWrite:
    action: str
    fact_uuid: str
    source_entity_uuid: str
    target_entity_uuid: str
    predicate: str
    fact: str
    fact_hash: str
    fact_embedding: list[float] | None


@dataclass
class IngestPersistPlan:
    tenant_id: str
    document_uuid: str
    title: str | None
    content_type: ContentType
    source_type: SourceType
    source_actor: str | None
    content_hash: str
    reference_time: datetime
    metadata: dict
    promoted_metadata: dict[str, object]
    chunk_uuid: str
    chunk_content: str
    chunk_index: int
    chunk_total: int
    create_document: bool
    prev_chunk_uuid: str | None
    entities: list[EntityWrite]
    facts: list[FactWrite]
    mention_entity_uuids: list[str]


async def persist_ingest_plan(tx: AsyncTransaction, plan: IngestPersistPlan) -> None:
    now = datetime.now(tz=UTC)

    if plan.create_document:
        doc_params: dict[str, object] = {
            "uuid": plan.document_uuid,
            "tenant_id": plan.tenant_id,
            "title": plan.title,
            "content_type": plan.content_type.value,
            "source_type": plan.source_type.value,
            "source_actor": plan.source_actor,
            "content_hash": plan.content_hash,
            "ingested_at": now,
            "reference_time": plan.reference_time,
            "metadata": serialize_metadata(plan.metadata),
            "chunk_count": plan.chunk_total,
        }
        doc_set = [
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
        for key, value in plan.promoted_metadata.items():
            param = f"promoted_{key}"
            doc_params[param] = value
            doc_set.append(f"metadata_{key}: ${param}")

        await tx.run(
            f"""
            CREATE (d:Document {{
                {", ".join(doc_set)}
            }})
            """,
            doc_params,
        )

    await tx.run(
        """
        CREATE (c:Chunk {
            uuid: $uuid,
            tenant_id: $tenant_id,
            document_uuid: $document_uuid,
            index: $index,
            chunk_total: $chunk_total,
            content: $content,
            metadata: $metadata
        })
        WITH c
        MATCH (d:Document {uuid: $document_uuid, tenant_id: $tenant_id})
        MERGE (d)-[:HAS_CHUNK]->(c)
        """,
        {
            "uuid": plan.chunk_uuid,
            "tenant_id": plan.tenant_id,
            "document_uuid": plan.document_uuid,
            "index": plan.chunk_index,
            "chunk_total": plan.chunk_total,
            "content": plan.chunk_content,
            "metadata": serialize_metadata({}),
        },
    )

    if plan.prev_chunk_uuid is not None:
        await tx.run(
            """
            MATCH (c0:Chunk {uuid: $prev_uuid, tenant_id: $tenant_id})
            MATCH (c1:Chunk {uuid: $chunk_uuid, tenant_id: $tenant_id})
            MERGE (c0)-[r:NEXT_CHUNK]->(c1)
            SET r.index = $to_index
            """,
            {
                "prev_uuid": plan.prev_chunk_uuid,
                "chunk_uuid": plan.chunk_uuid,
                "tenant_id": plan.tenant_id,
                "to_index": plan.chunk_index,
            },
        )

    for entity in plan.entities:
        if entity.action == "create":
            await tx.run(
                """
                CREATE (e:Entity {
                    uuid: $uuid,
                    tenant_id: $tenant_id,
                    canonical_name: $canonical_name,
                    qualifier: $qualifier,
                    summary: $summary,
                    name_embedding: $name_embedding,
                    entity_type: $entity_type,
                    aliases: $aliases,
                    created_at: $now,
                    updated_at: $now
                })
                """,
                {
                    "uuid": entity.entity_uuid,
                    "tenant_id": plan.tenant_id,
                    "canonical_name": entity.canonical_name,
                    "qualifier": entity.qualifier,
                    "summary": entity.summary,
                    "name_embedding": entity.name_embedding,
                    "entity_type": entity.entity_type,
                    "aliases": entity.aliases,
                    "now": now,
                },
            )
        elif entity.action == "update":
            await tx.run(
                """
                MATCH (e:Entity {uuid: $uuid, tenant_id: $tenant_id})
                SET e.canonical_name = $canonical_name,
                    e.qualifier = $qualifier,
                    e.summary = $summary,
                    e.name_embedding = coalesce($name_embedding, e.name_embedding),
                    e.entity_type = coalesce($entity_type, e.entity_type),
                    e.aliases = reduce(
                        acc = e.aliases,
                        x IN $new_aliases |
                        CASE WHEN x IN acc OR trim(x) = "" THEN acc ELSE acc + x END
                    ),
                    e.updated_at = $now
                """,
                {
                    "uuid": entity.entity_uuid,
                    "tenant_id": plan.tenant_id,
                    "canonical_name": entity.canonical_name,
                    "qualifier": entity.qualifier,
                    "summary": entity.summary,
                    "name_embedding": entity.name_embedding,
                    "entity_type": entity.entity_type,
                    "new_aliases": entity.aliases,
                    "now": now,
                },
            )

    for fact in plan.facts:
        if fact.action == "create":
            await tx.run(
                """
                MATCH (a:Entity {uuid: $source_uuid, tenant_id: $tenant_id})
                MATCH (b:Entity {uuid: $target_uuid, tenant_id: $tenant_id})
                CREATE (a)-[r:RELATES_TO {
                    uuid: $fact_uuid,
                    tenant_id: $tenant_id,
                    predicate: $predicate,
                    fact: $fact,
                    source_chunk_uuids: [$chunk_uuid],
                    fact_embedding: $fact_embedding,
                    fact_hash: $fact_hash,
                    created_at: $now
                }]->(b)
                """,
                {
                    "source_uuid": fact.source_entity_uuid,
                    "target_uuid": fact.target_entity_uuid,
                    "tenant_id": plan.tenant_id,
                    "fact_uuid": fact.fact_uuid,
                    "predicate": fact.predicate,
                    "fact": fact.fact,
                    "chunk_uuid": plan.chunk_uuid,
                    "fact_embedding": fact.fact_embedding,
                    "fact_hash": fact.fact_hash,
                    "now": now,
                },
            )
        elif fact.action == "update":
            endpoint_result = await tx.run(
                """
                MATCH (a:Entity {tenant_id: $tenant_id})
                      -[r:RELATES_TO {uuid: $fact_uuid, tenant_id: $tenant_id}]
                      ->(b:Entity {tenant_id: $tenant_id})
                RETURN a.uuid AS source_uuid,
                       b.uuid AS target_uuid,
                       r.created_at AS created_at,
                       r.fact_embedding AS fact_embedding,
                       r.source_chunk_uuids AS source_chunk_uuids
                """,
                {
                    "fact_uuid": fact.fact_uuid,
                    "tenant_id": plan.tenant_id,
                },
            )
            endpoint_record = await endpoint_result.single()
            rewire_endpoints = (
                    endpoint_record is not None
                    and (
                            endpoint_record["source_uuid"] != fact.source_entity_uuid
                            or endpoint_record["target_uuid"] != fact.target_entity_uuid
                    )
            )
            if rewire_endpoints:
                await tx.run(
                    """
                    MATCH (old_a:Entity {tenant_id: $tenant_id})
                          -[r:RELATES_TO {uuid: $fact_uuid, tenant_id: $tenant_id}]
                          ->(old_b:Entity {tenant_id: $tenant_id})
                    WITH r,
                         r.created_at AS created_at,
                         r.fact_embedding AS old_embedding,
                         r.source_chunk_uuids AS old_chunks
                    DELETE r
                    WITH created_at, old_embedding, old_chunks
                    MATCH (new_a:Entity {uuid: $source_uuid, tenant_id: $tenant_id})
                    MATCH (new_b:Entity {uuid: $target_uuid, tenant_id: $tenant_id})
                    CREATE (new_a)-[r2:RELATES_TO {
                        uuid: $fact_uuid,
                        tenant_id: $tenant_id,
                        predicate: $predicate,
                        fact: $fact,
                        source_chunk_uuids: CASE
                            WHEN $chunk_uuid IN old_chunks
                            THEN old_chunks
                            ELSE old_chunks + [$chunk_uuid]
                        END,
                        fact_embedding: coalesce($fact_embedding, old_embedding),
                        fact_hash: $fact_hash,
                        created_at: created_at
                    }]->(new_b)
                    """,
                    {
                        "source_uuid": fact.source_entity_uuid,
                        "target_uuid": fact.target_entity_uuid,
                        "tenant_id": plan.tenant_id,
                        "fact_uuid": fact.fact_uuid,
                        "predicate": fact.predicate,
                        "fact": fact.fact,
                        "chunk_uuid": plan.chunk_uuid,
                        "fact_embedding": fact.fact_embedding,
                        "fact_hash": fact.fact_hash,
                    },
                )
            else:
                await tx.run(
                    """
                    MATCH ()-[r:RELATES_TO {uuid: $fact_uuid, tenant_id: $tenant_id}]->()
                    SET r.fact = $fact,
                        r.predicate = $predicate,
                        r.fact_hash = $fact_hash,
                        r.fact_embedding = coalesce($fact_embedding, r.fact_embedding),
                        r.source_chunk_uuids = CASE
                            WHEN $chunk_uuid IN r.source_chunk_uuids
                            THEN r.source_chunk_uuids
                            ELSE r.source_chunk_uuids + [$chunk_uuid]
                        END
                    """,
                    {
                        "fact_uuid": fact.fact_uuid,
                        "tenant_id": plan.tenant_id,
                        "fact": fact.fact,
                        "predicate": fact.predicate,
                        "fact_hash": fact.fact_hash,
                        "fact_embedding": fact.fact_embedding,
                        "chunk_uuid": plan.chunk_uuid,
                    },
                )
        elif fact.action == "merge":
            await tx.run(
                """
                MATCH ()-[r:RELATES_TO {uuid: $fact_uuid, tenant_id: $tenant_id}]->()
                SET r.source_chunk_uuids = CASE
                    WHEN $chunk_uuid IN r.source_chunk_uuids
                    THEN r.source_chunk_uuids
                    ELSE r.source_chunk_uuids + [$chunk_uuid]
                END
                """,
                {
                    "fact_uuid": fact.fact_uuid,
                    "tenant_id": plan.tenant_id,
                    "chunk_uuid": plan.chunk_uuid,
                },
            )

    for entity_uuid in plan.mention_entity_uuids:
        await tx.run(
            """
            MATCH (c:Chunk {uuid: $chunk_uuid, tenant_id: $tenant_id})
            MATCH (e:Entity {uuid: $entity_uuid, tenant_id: $tenant_id})
            MERGE (c)-[:MENTIONS]->(e)
            """,
            chunk_uuid=plan.chunk_uuid,
            entity_uuid=entity_uuid,
            tenant_id=plan.tenant_id,
        )

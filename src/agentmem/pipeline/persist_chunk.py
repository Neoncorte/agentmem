from agentmem.clients.protocols import EmbedderClient
from agentmem.graph import entities as graph_entities
from agentmem.graph.ingest_persist import (
    EntityWrite,
    IngestPersistPlan,
)
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.extraction import (
    CarryOverEntity,
    CarryOverFact,
    ClassifiedEntityChange,
    ClassifiedFactChange,
)
from dataclasses import dataclass
from datetime import datetime
from neo4j import AsyncSession


@dataclass
class ChunkPersistOutcome:
    plan: IngestPersistPlan
    entities_created: int
    entities_merged: int
    facts_created: int
    facts_merged: int
    facts_rejected: int
    warnings: list[str]
    persisted_carry_over: list[CarryOverEntity]


async def build_chunk_persist_plan(
        session: AsyncSession,
        *,
        tenant_id: str,
        document_uuid: str,
        chunk_uuid: str,
        chunk_content: str,
        chunk_index: int,
        chunk_total: int,
        create_document: bool,
        prev_chunk_uuid: str | None,
        title: str | None,
        content_type: ContentType,
        source_type: SourceType,
        source_actor: str | None,
        content_hash: str,
        reference_time: datetime,
        metadata: dict,
        promoted_metadata: dict[str, object],
        classified: list[ClassifiedEntityChange],
        target_entities: list[CarryOverEntity],
        classified_facts: list[ClassifiedFactChange],
        target_facts: list[CarryOverFact],
        embedder_client: EmbedderClient,
) -> ChunkPersistOutcome:
    del classified_facts, target_facts
    warnings: list[str] = []
    entity_writes: list[EntityWrite] = []
    mention_entity_uuids = [entity.uuid for entity in target_entities]
    entities_created = 0
    entities_merged = 0

    embed_texts: list[str] = []
    embed_entity_indices: list[int] = []

    def _queue_name_embedding(write_index: int, canonical_name: str, prior_name: str) -> None:
        if canonical_name.strip() != prior_name.strip():
            embed_texts.append(canonical_name.strip())
            embed_entity_indices.append(write_index)

    for item in classified:
        raw_name = item.name.strip()
        summary = item.summary.strip()

        if item.action == "insert":
            entity_writes.append(
                EntityWrite(
                    action="create",
                    entity_uuid=item.uuid,
                    canonical_name=raw_name,
                    summary=summary,
                    entity_type=item.entity_type,
                    aliases=[],
                    name_embedding=None,
                ),
            )
            embed_texts.append(raw_name)
            embed_entity_indices.append(len(entity_writes) - 1)
            entities_created += 1
            continue

        if item.action == "unchanged":
            continue

        existing = await graph_entities.get_entity(
            session,
            tenant_id,
            item.uuid,
        )
        new_aliases: list[str] = []
        canonical_name = existing.canonical_name
        if raw_name != existing.canonical_name.strip():
            canonical_name = raw_name
            if raw_name not in existing.aliases:
                new_aliases.append(raw_name)

        entity_writes.append(
            EntityWrite(
                action="update",
                entity_uuid=existing.uuid,
                canonical_name=canonical_name,
                summary=summary,
                entity_type=item.entity_type,
                aliases=new_aliases,
                name_embedding=None,
            ),
        )
        _queue_name_embedding(
            len(entity_writes) - 1,
            canonical_name,
            existing.canonical_name,
        )
        entities_merged += 1

    if embed_texts:
        embeddings = await embedder_client.embed(embed_texts)
        for offset, write_index in enumerate(embed_entity_indices):
            entity_writes[write_index].name_embedding = embeddings[offset]

    plan = IngestPersistPlan(
        tenant_id=tenant_id,
        document_uuid=document_uuid,
        title=title,
        content_type=content_type,
        source_type=source_type,
        source_actor=source_actor,
        content_hash=content_hash,
        reference_time=reference_time,
        metadata=metadata,
        promoted_metadata=promoted_metadata,
        chunk_uuid=chunk_uuid,
        chunk_content=chunk_content,
        chunk_index=chunk_index,
        chunk_total=chunk_total,
        create_document=create_document,
        prev_chunk_uuid=prev_chunk_uuid,
        entities=entity_writes,
        facts=[],
        mention_entity_uuids=mention_entity_uuids,
    )
    return ChunkPersistOutcome(
        plan=plan,
        entities_created=entities_created,
        entities_merged=entities_merged,
        facts_created=0,
        facts_merged=0,
        facts_rejected=0,
        warnings=warnings,
        persisted_carry_over=list(target_entities),
    )

import uuid
from agentmem.clients.protocols import EmbedderClient
from agentmem.graph import (
    entities as graph_entities,
    facts as graph_facts,
)
from agentmem.graph.ingest_persist import (
    EntityWrite,
    FactWrite,
    IngestPersistPlan,
)
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.extraction import (
    ExtractedEntity,
    ExtractedFact,
    ExtractionResult,
)
from agentmem.pipeline.normalize import (
    compute_fact_hash,
    normalize_entity_name,
)
from agentmem.pipeline.validate import (
    validate_extracted_entity,
    validate_extracted_fact,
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
        extraction: ExtractionResult,
        embedder_client: EmbedderClient,
) -> ChunkPersistOutcome:
    warnings: list[str] = []
    facts_rejected = 0

    valid_entities: list[ExtractedEntity] = []
    for entity in extraction.entities:
        reason = validate_extracted_entity(entity)
        if reason:
            warnings.append(reason)
        else:
            valid_entities.append(entity)

    valid_facts: list[tuple[ExtractedFact, str]] = []
    for fact in extraction.facts:
        normalized_predicate, reason = validate_extracted_fact(
            fact,
            valid_entities,
            chunk_content,
        )
        if reason:
            warnings.append(reason)
            facts_rejected += 1
        else:
            valid_facts.append((fact, normalized_predicate))

    entity_writes: list[EntityWrite] = []
    name_to_uuid: dict[str, str] = {}
    mention_entity_uuids: list[str] = []
    mention_entity_uuid_set: set[str] = set()
    entities_created = 0
    entities_merged = 0

    embed_texts: list[str] = []
    embed_entity_indices: list[int] = []

    def _mention_entity(entity_uuid: str) -> None:
        if entity_uuid not in mention_entity_uuid_set:
            mention_entity_uuid_set.add(entity_uuid)
            mention_entity_uuids.append(entity_uuid)

    for entity in valid_entities:
        normalized = normalize_entity_name(entity.name)
        if normalized in name_to_uuid:
            entity_uuid = name_to_uuid[normalized]
            for write in entity_writes:
                if write.entity_uuid != entity_uuid:
                    continue
                raw_name = entity.name.strip()
                if raw_name != write.canonical_name.strip() and raw_name not in write.aliases:
                    write.aliases.append(raw_name)
                break
            _mention_entity(entity_uuid)
            entities_merged += 1
            continue

        existing = await graph_entities.find_entity_by_normalized_name(
            session,
            tenant_id,
            normalized,
        )
        if existing is not None:
            new_aliases: list[str] = []
            if entity.name.strip() != existing.canonical_name.strip():
                if entity.name.strip() not in existing.aliases:
                    new_aliases.append(entity.name.strip())
            entity_writes.append(
                EntityWrite(
                    action="merge",
                    entity_uuid=existing.uuid,
                    canonical_name=existing.canonical_name,
                    summary=existing.summary,
                    entity_type=existing.entity_type,
                    aliases=new_aliases,
                    name_embedding=None,
                ),
            )
            name_to_uuid[normalized] = existing.uuid
            _mention_entity(existing.uuid)
            entities_merged += 1
        else:
            entity_uuid = str(uuid.uuid4())
            entity_writes.append(
                EntityWrite(
                    action="create",
                    entity_uuid=entity_uuid,
                    canonical_name=entity.name.strip(),
                    summary=entity.summary.strip(),
                    entity_type=entity.entity_type,
                    aliases=[],
                    name_embedding=None,
                ),
            )
            embed_texts.append(entity.name.strip())
            embed_entity_indices.append(len(entity_writes) - 1)
            name_to_uuid[normalized] = entity_uuid
            _mention_entity(entity_uuid)
            entities_created += 1

    fact_writes: list[FactWrite] = []
    chunk_fact_dedup: set[tuple[str, str, str, str]] = set()
    facts_created = 0
    facts_merged = 0
    embed_fact_indices: list[int] = []

    for fact, normalized_predicate in valid_facts:
        source_norm = normalize_entity_name(fact.source_name)
        target_norm = normalize_entity_name(fact.target_name)
        source_uuid = name_to_uuid.get(source_norm)
        target_uuid = name_to_uuid.get(target_norm)
        if source_uuid is None or target_uuid is None:
            warnings.append(
                f"Fact rejected: unresolved entity endpoints for {fact.fact!r}",
            )
            facts_rejected += 1
            continue

        fact_hash = compute_fact_hash(fact.fact)
        dedup_key = (source_uuid, target_uuid, normalized_predicate, fact_hash)
        if dedup_key in chunk_fact_dedup:
            facts_merged += 1
            continue

        existing_fact = await graph_facts.find_fact_by_dedup_key(
            session,
            tenant_id,
            source_uuid,
            target_uuid,
            normalized_predicate,
            fact_hash,
        )
        if existing_fact is not None:
            fact_writes.append(
                FactWrite(
                    action="merge",
                    fact_uuid=existing_fact.uuid,
                    source_entity_uuid=source_uuid,
                    target_entity_uuid=target_uuid,
                    predicate=normalized_predicate,
                    fact=fact.fact.strip(),
                    fact_hash=fact_hash,
                    fact_embedding=None,
                    valid_at=fact.valid_at,
                    invalid_at=fact.invalid_at,
                ),
            )
            chunk_fact_dedup.add(dedup_key)
            facts_merged += 1
        else:
            fact_uuid = str(uuid.uuid4())
            fact_writes.append(
                FactWrite(
                    action="create",
                    fact_uuid=fact_uuid,
                    source_entity_uuid=source_uuid,
                    target_entity_uuid=target_uuid,
                    predicate=normalized_predicate,
                    fact=fact.fact.strip(),
                    fact_hash=fact_hash,
                    fact_embedding=None,
                    valid_at=fact.valid_at,
                    invalid_at=fact.invalid_at,
                ),
            )
            embed_texts.append(fact.fact.strip())
            embed_fact_indices.append(len(fact_writes) - 1)
            chunk_fact_dedup.add(dedup_key)
            facts_created += 1

    if embed_texts:
        embeddings = await embedder_client.embed(embed_texts)
        entity_embed_idx = 0
        for write_index in embed_entity_indices:
            entity_writes[write_index].name_embedding = embeddings[entity_embed_idx]
            entity_embed_idx += 1
        fact_embed_offset = len(embed_entity_indices)
        for offset, write_index in enumerate(embed_fact_indices):
            fact_writes[write_index].fact_embedding = embeddings[fact_embed_offset + offset]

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
        facts=fact_writes,
        mention_entity_uuids=mention_entity_uuids,
    )
    return ChunkPersistOutcome(
        plan=plan,
        entities_created=entities_created,
        entities_merged=entities_merged,
        facts_created=facts_created,
        facts_merged=facts_merged,
        facts_rejected=facts_rejected,
        warnings=warnings,
    )

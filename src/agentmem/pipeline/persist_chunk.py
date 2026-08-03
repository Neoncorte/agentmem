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
from agentmem.models.entity import Entity
from agentmem.models.enums import (
    ContentType,
    SourceType,
)
from agentmem.models.extraction import (
    CarryOverEntity,
    CarryOverFact,
    ClassifiedEntityChange,
    ClassifiedFactChange,
    EntitySummaryChange,
)
from agentmem.models.fact import Fact
from agentmem.pipeline.normalize import (
    compute_fact_hash,
    entity_embedding_text,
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


def mention_entity_uuids_from_classified(
        classified: list[ClassifiedEntityChange],
) -> list[str]:
    return [item.uuid for item in classified]


def _summary_by_uuid(
        summary_changes: list[EntitySummaryChange],
) -> dict[str, EntitySummaryChange]:
    return {change.uuid: change for change in summary_changes}


def _resolved_summary(
        entity_uuid: str,
        *,
        fallback: str,
        summary_changes: dict[str, EntitySummaryChange],
) -> str:
    change = summary_changes.get(entity_uuid)
    if change is None or change.action == "unchanged":
        return fallback
    if change.action == "update" and change.summary is not None:
        return change.summary
    return fallback


def build_entity_writes_with_summaries(
        classified: list[ClassifiedEntityChange],
        summary_changes: list[EntitySummaryChange],
        *,
        existing_by_uuid: dict[str, Entity],
) -> tuple[list[EntityWrite], int, int]:
    entity_writes: list[EntityWrite] = []
    entities_created = 0
    entities_merged = 0
    summaries = _summary_by_uuid(summary_changes)
    classified_uuids = {item.uuid for item in classified}

    for item in classified:
        raw_name = item.name.strip()
        qualifier = item.qualifier.strip()

        if item.action == "insert":
            entity_writes.append(
                EntityWrite(
                    action="create",
                    entity_uuid=item.uuid,
                    canonical_name=raw_name,
                    qualifier=qualifier,
                    summary=_resolved_summary(
                        item.uuid,
                        fallback="",
                        summary_changes=summaries,
                    ),
                    entity_type=item.entity_type,
                    aliases=[],
                    name_embedding=None,
                ),
            )
            entities_created += 1
            continue

        if item.action == "unchanged":
            summary_change = summaries.get(item.uuid)
            if summary_change is None or summary_change.action != "update":
                continue

            existing = existing_by_uuid[item.uuid]
            entity_writes.append(
                EntityWrite(
                    action="update",
                    entity_uuid=existing.uuid,
                    canonical_name=existing.canonical_name,
                    qualifier=existing.qualifier,
                    summary=summary_change.summary or existing.summary,
                    entity_type=existing.entity_type,
                    aliases=[],
                    name_embedding=None,
                ),
            )
            entities_merged += 1
            continue

        existing = existing_by_uuid[item.uuid]
        new_aliases: list[str] = []
        canonical_name = existing.canonical_name
        if raw_name != existing.canonical_name.strip():
            canonical_name = raw_name
            prior_canonical = existing.canonical_name.strip()
            if (
                    prior_canonical
                    and prior_canonical != raw_name
                    and prior_canonical not in existing.aliases
            ):
                new_aliases.append(prior_canonical)

        entity_writes.append(
            EntityWrite(
                action="update",
                entity_uuid=existing.uuid,
                canonical_name=canonical_name,
                qualifier=qualifier,
                summary=_resolved_summary(
                    item.uuid,
                    fallback=existing.summary,
                    summary_changes=summaries,
                ),
                entity_type=item.entity_type,
                aliases=new_aliases,
                name_embedding=None,
            ),
        )
        entities_merged += 1

    for entity_uuid, summary_change in summaries.items():
        if entity_uuid in classified_uuids:
            continue
        if summary_change.action != "update":
            continue

        existing = existing_by_uuid[entity_uuid]
        entity_writes.append(
            EntityWrite(
                action="update",
                entity_uuid=existing.uuid,
                canonical_name=existing.canonical_name,
                qualifier=existing.qualifier,
                summary=summary_change.summary or existing.summary,
                entity_type=existing.entity_type,
                aliases=[],
                name_embedding=None,
            ),
        )
        entities_merged += 1

    return entity_writes, entities_created, entities_merged


def build_entity_writes_for_classified(
        classified: list[ClassifiedEntityChange],
        *,
        existing_by_uuid: dict[str, Entity],
) -> tuple[list[EntityWrite], int, int]:
    return build_entity_writes_with_summaries(
        classified,
        [],
        existing_by_uuid=existing_by_uuid,
    )


def build_fact_writes_for_classified(
        classified: list[ClassifiedFactChange],
        *,
        existing_by_uuid: dict[str, Fact],
) -> tuple[list[FactWrite], int, int]:
    fact_writes: list[FactWrite] = []
    facts_created = 0
    facts_merged = 0

    for item in classified:
        fact_text = item.fact.strip()
        predicate = item.predicate.strip()

        if item.action == "insert":
            fact_writes.append(
                FactWrite(
                    action="create",
                    fact_uuid=item.uuid,
                    source_entity_uuid=item.source_uuid,
                    target_entity_uuid=item.target_uuid,
                    predicate=predicate,
                    fact=fact_text,
                    fact_hash=compute_fact_hash(fact_text),
                    fact_embedding=None,
                ),
            )
            facts_created += 1
            continue

        if item.action == "unchanged":
            fact_writes.append(
                FactWrite(
                    action="merge",
                    fact_uuid=item.uuid,
                    source_entity_uuid=item.source_uuid,
                    target_entity_uuid=item.target_uuid,
                    predicate=predicate,
                    fact=fact_text,
                    fact_hash="",
                    fact_embedding=None,
                ),
            )
            facts_merged += 1
            continue

        fact_writes.append(
            FactWrite(
                action="update",
                fact_uuid=item.uuid,
                source_entity_uuid=item.source_uuid,
                target_entity_uuid=item.target_uuid,
                predicate=predicate,
                fact=fact_text,
                fact_hash=compute_fact_hash(fact_text),
                fact_embedding=None,
            ),
        )
        facts_merged += 1

    return fact_writes, facts_created, facts_merged


def collect_embedding_batch(
        entity_writes: list[EntityWrite],
        fact_writes: list[FactWrite],
        *,
        existing_entities: dict[str, Entity],
        existing_facts: dict[str, Fact],
) -> tuple[list[str], list[tuple[str, int, str]]]:
    texts: list[str] = []
    indices: list[tuple[str, int, str]] = []

    for write_index, entity in enumerate(entity_writes):
        if entity.action == "create":
            texts.append(entity_embedding_text(entity.canonical_name, entity.qualifier))
            indices.append(("entity", write_index, "name_embedding"))
            continue

        if entity.action == "update":
            prior = existing_entities[entity.entity_uuid]
            next_text = entity_embedding_text(entity.canonical_name, entity.qualifier)
            prior_text = entity_embedding_text(prior.canonical_name, prior.qualifier)
            if next_text != prior_text:
                texts.append(next_text)
                indices.append(("entity", write_index, "name_embedding"))

    for write_index, fact in enumerate(fact_writes):
        if fact.action == "create":
            texts.append(fact.fact.strip())
            indices.append(("fact", write_index, "fact_embedding"))
            continue

        if fact.action == "update":
            prior = existing_facts[fact.fact_uuid].fact
            if fact.fact.strip() != prior.strip():
                texts.append(fact.fact.strip())
                indices.append(("fact", write_index, "fact_embedding"))

    return texts, indices


def _apply_embeddings(
        entity_writes: list[EntityWrite],
        fact_writes: list[FactWrite],
        embeddings: list[list[float]],
        indices: list[tuple[str, int, str]],
) -> None:
    for offset, (kind, write_index, field) in enumerate(indices):
        if kind == "entity":
            entity_writes[write_index].name_embedding = embeddings[offset]
        else:
            fact_writes[write_index].fact_embedding = embeddings[offset]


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
        summary_changes: list[EntitySummaryChange],
        classified_facts: list[ClassifiedFactChange],
        target_facts: list[CarryOverFact],
        embedder_client: EmbedderClient,
) -> ChunkPersistOutcome:
    del target_facts
    warnings: list[str] = []

    existing_entities: dict[str, Entity] = {}
    summary_by_uuid = _summary_by_uuid(summary_changes)
    classified_uuids = {item.uuid for item in classified}
    for item in classified:
        if item.action == "update":
            existing_entities[item.uuid] = await graph_entities.get_entity(
                session,
                tenant_id,
                item.uuid,
            )
            continue
        if item.action == "unchanged":
            summary_change = summary_by_uuid.get(item.uuid)
            if summary_change is not None and summary_change.action == "update":
                existing_entities[item.uuid] = await graph_entities.get_entity(
                    session,
                    tenant_id,
                    item.uuid,
                )

    for entity_uuid, summary_change in summary_by_uuid.items():
        if entity_uuid in classified_uuids:
            continue
        if summary_change.action == "update":
            existing_entities[entity_uuid] = await graph_entities.get_entity(
                session,
                tenant_id,
                entity_uuid,
            )

    existing_facts: dict[str, Fact] = {}
    for item in classified_facts:
        if item.action == "update":
            existing_facts[item.uuid] = await graph_facts.get_fact(
                session,
                tenant_id,
                item.uuid,
            )

    entity_writes, entities_created, entities_merged = build_entity_writes_with_summaries(
        classified,
        summary_changes,
        existing_by_uuid=existing_entities,
    )
    fact_writes, facts_created, facts_merged = build_fact_writes_for_classified(
        classified_facts,
        existing_by_uuid=existing_facts,
    )

    embed_texts, embed_indices = collect_embedding_batch(
        entity_writes,
        fact_writes,
        existing_entities=existing_entities,
        existing_facts=existing_facts,
    )
    if embed_texts:
        embeddings = await embedder_client.embed(embed_texts)
        _apply_embeddings(entity_writes, fact_writes, embeddings, embed_indices)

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
        mention_entity_uuids=[entity.uuid for entity in target_entities],
    )
    return ChunkPersistOutcome(
        plan=plan,
        entities_created=entities_created,
        entities_merged=entities_merged,
        facts_created=facts_created,
        facts_merged=facts_merged,
        facts_rejected=0,
        warnings=warnings,
    )

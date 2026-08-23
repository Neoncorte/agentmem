from agentmem.config import DEFAULT_ENTITY_FACTS_LIMIT
from agentmem.graph import (
    chunks,
    documents,
    entities,
    facts,
)
from agentmem.graph.driver import GraphSessionFactory
from agentmem.graph.read import (
    list_incident_facts_for_entity,
    load_chunk_document_pair,
    load_chunk_document_pairs,
)
from agentmem.models.entity import Entity
from agentmem.models.errors import AgentMemValidationError
from agentmem.models.fact import Fact
from agentmem.models.read import (
    ChunkDetail,
    DocumentReference,
    DocumentWithContent,
    EntityFactSummary,
    EntityWithFacts,
    FactWithProvenance,
)
from agentmem.models.search import EntitySummary
from agentmem.search.citation import format_source_citation


def _entity_to_summary(entity: Entity) -> EntitySummary:
    return EntitySummary(
        uuid=entity.uuid,
        canonical_name=entity.canonical_name,
        qualifier=entity.qualifier,
        summary=entity.summary,
        entity_type=entity.entity_type,
    )


def _entity_with_facts(
        entity: Entity,
        fact_rows: list[tuple[Fact, Entity, Entity]],
) -> EntityWithFacts:
    fact_summaries = [
        EntityFactSummary(
            fact_uuid=fact.uuid,
            fact=fact.fact,
            predicate=fact.predicate,
            source_entity=_entity_to_summary(source),
            target_entity=_entity_to_summary(target),
        )
        for fact, source, target in fact_rows
    ]
    return EntityWithFacts(
        uuid=entity.uuid,
        canonical_name=entity.canonical_name,
        qualifier=entity.qualifier,
        summary=entity.summary,
        entity_type=entity.entity_type,
        aliases=list(entity.aliases),
        facts=fact_summaries,
    )


async def get_entity_with_facts(
        graph: GraphSessionFactory,
        tenant_id: str,
        entity_uuid: str,
        *,
        facts_limit: int = DEFAULT_ENTITY_FACTS_LIMIT,
) -> EntityWithFacts:
    if facts_limit <= 0:
        raise AgentMemValidationError("facts_limit must be positive")
    async with graph.session() as session:
        entity = await entities.get_entity(session, tenant_id, entity_uuid)
        fact_rows = await list_incident_facts_for_entity(
            session,
            tenant_id=tenant_id,
            entity_uuid=entity_uuid,
            limit=facts_limit,
        )
        return _entity_with_facts(entity, fact_rows)


async def get_fact_with_provenance(
        graph: GraphSessionFactory,
        tenant_id: str,
        fact_uuid: str,
) -> FactWithProvenance:
    async with graph.session() as session:
        fact = await facts.get_fact(session, tenant_id, fact_uuid)
        source_entity = await entities.get_entity(session, tenant_id, fact.source_entity_uuid)
        target_entity = await entities.get_entity(session, tenant_id, fact.target_entity_uuid)
        chunk_pairs = await load_chunk_document_pairs(
            session,
            tenant_id=tenant_id,
            chunk_uuids=list(fact.source_chunk_uuids),
        )
        source_citations = [
            format_source_citation(document, chunk)
            for _, chunk, document in chunk_pairs
        ]
        return FactWithProvenance(
            fact_uuid=fact.uuid,
            fact=fact.fact,
            predicate=fact.predicate,
            source_entity=_entity_to_summary(source_entity),
            target_entity=_entity_to_summary(target_entity),
            created_at=fact.created_at,
            source_citations=source_citations,
        )


def _chunk_detail_from_nodes(document, chunk) -> ChunkDetail:
    citation = format_source_citation(document, chunk)
    return ChunkDetail(
        chunk_uuid=chunk.uuid,
        chunk_index=chunk.index,
        chunk_total=chunk.chunk_total,
        label=citation.label,
        content=chunk.content,
        document=DocumentReference(
            document_uuid=document.uuid,
            document_title=document.title,
            source_type=document.source_type.value,
            source_actor=document.source_actor,
        ),
    )


async def get_chunk_detail(
        graph: GraphSessionFactory,
        tenant_id: str,
        chunk_uuid: str,
) -> ChunkDetail:
    async with graph.session() as session:
        chunk, document = await load_chunk_document_pair(
            session,
            tenant_id=tenant_id,
            chunk_uuid=chunk_uuid,
        )
        return _chunk_detail_from_nodes(document, chunk)


async def get_document_with_content(
        graph: GraphSessionFactory,
        tenant_id: str,
        document_uuid: str,
) -> DocumentWithContent:
    async with graph.session() as session:
        document = await documents.get_document(session, tenant_id, document_uuid)
        chunk_models = await chunks.list_chunks_for_document(
            session,
            tenant_id,
            document_uuid,
        )
        content = "\n\n".join(chunk.content for chunk in chunk_models)
        return DocumentWithContent(
            uuid=document.uuid,
            title=document.title,
            content_type=document.content_type,
            source_type=document.source_type,
            source_actor=document.source_actor,
            ingested_at=document.ingested_at,
            reference_time=document.reference_time,
            metadata=dict(document.metadata),
            chunk_count=document.chunk_count,
            content=content,
        )

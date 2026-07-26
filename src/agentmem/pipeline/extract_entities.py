from agentmem.clients.protocols import (
    EmbedderClient,
    LLMClient,
)
from agentmem.graph.driver import GraphSessionFactory
from agentmem.models.domain_vocabulary import DomainVocabulary
from agentmem.models.extraction import (
    CarryOverEntity,
    EntityExtractLLMResponse,
    EntityExtractResult,
)
from agentmem.pipeline.entity_extract_hint import (
    build_entity_extract_carry_over_hint,
    search_entity_extract_hint,
)
from agentmem.pipeline.prompts.entity_extract import build_entity_extract_messages
from agentmem.pipeline.short_id import build_carry_over_id_mapper
from agentmem.pipeline.validate_entity_extract import (
    remap_llm_ids,
    validate_entity_extract_batch,
)
from neo4j import AsyncSession


async def extract_entities_from_chunk(
        *,
        session: AsyncSession,
        graph: GraphSessionFactory,
        llm_client: LLMClient,
        embedder_client: EmbedderClient,
        tenant_id: str,
        chunk_text: str,
        prev_chunk_entities: list[CarryOverEntity],
        domain_vocabulary: DomainVocabulary | None = None,
        section_path: str | None = None,
) -> EntityExtractResult:
    search_hits = await search_entity_extract_hint(
        graph,
        tenant_id=tenant_id,
        chunk_text=chunk_text,
        embedder_client=embedder_client,
    )
    carry_over_hint = build_entity_extract_carry_over_hint(
        prev_chunk_entities,
        search_hits,
    )
    prev_uuids = {entity.uuid for entity in prev_chunk_entities}
    graph_similar_entities = [
        entity for entity in carry_over_hint if entity.uuid not in prev_uuids
    ]
    id_mapper = build_carry_over_id_mapper(carry_over_hint)
    recommended_entity_types = (
        domain_vocabulary.recommended_entity_types
        if domain_vocabulary is not None and domain_vocabulary.has_entity_types()
        else None
    )
    messages = build_entity_extract_messages(
        chunk_text,
        prev_chunk_entities,
        graph_similar_entities,
        id_mapper,
        recommended_entity_types=recommended_entity_types,
        section_path=section_path,
    )
    response = await llm_client.complete_json(
        messages,
        EntityExtractLLMResponse,
    )
    remapped = remap_llm_ids(response.entities, id_mapper)
    changes, warnings = validate_entity_extract_batch(
        remapped,
        id_mapper=id_mapper,
        carry_over=carry_over_hint,
    )
    return EntityExtractResult(
        changes=changes,
        carry_over_hint=carry_over_hint,
        warnings=warnings,
    )

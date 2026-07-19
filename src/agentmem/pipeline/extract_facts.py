from agentmem.clients.protocols import LLMClient
from agentmem.models.domain_vocabulary import DomainVocabulary
from agentmem.models.extraction import (
    CarryOverEntity,
    CarryOverFact,
    FactExtractLLMResponse,
    FactExtractResult,
)
from agentmem.pipeline.prompts.fact_extract import build_fact_extract_messages
from agentmem.pipeline.short_id import (
    build_entity_id_mapper,
    build_fact_carry_over_id_mapper,
)
from agentmem.pipeline.validate_fact_extract import (
    remap_fact_llm_ids,
    validate_fact_extract_batch,
)


async def extract_facts_from_chunk(
        *,
        llm_client: LLMClient,
        chunk_text: str,
        target_entities: list[CarryOverEntity],
        prev_chunk_facts: list[CarryOverFact],
        prev_chunk_entities: list[CarryOverEntity],
        graph_similar_entities: list[CarryOverEntity],
        extract_unchanged_uuids: frozenset[str],
        domain_vocabulary: DomainVocabulary | None = None,
) -> FactExtractResult:
    entity_id_mapper = build_entity_id_mapper(target_entities)
    fact_id_mapper = build_fact_carry_over_id_mapper(prev_chunk_facts)
    recommended_predicates = (
        domain_vocabulary.recommended_predicates
        if domain_vocabulary is not None and domain_vocabulary.has_predicates()
        else None
    )
    messages, prompt_warnings = build_fact_extract_messages(
        chunk_text,
        target_entities,
        prev_chunk_facts,
        entity_id_mapper,
        fact_id_mapper,
        prev_chunk_entities=prev_chunk_entities,
        graph_similar_entities=graph_similar_entities,
        extract_unchanged_uuids=extract_unchanged_uuids,
        recommended_predicates=recommended_predicates,
    )
    response = await llm_client.complete_json(
        messages,
        FactExtractLLMResponse,
    )
    remapped = remap_fact_llm_ids(
        response.facts,
        fact_id_mapper=fact_id_mapper,
        entity_id_mapper=entity_id_mapper,
        target_entities=target_entities,
    )
    changes, warnings = validate_fact_extract_batch(remapped)
    warnings = [*prompt_warnings, *warnings]
    return FactExtractResult(changes=changes, warnings=warnings)

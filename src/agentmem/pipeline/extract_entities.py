from agentmem.clients.protocols import LLMClient
from agentmem.models.extraction import (
    CarryOverEntity,
    EntityExtractLLMResponse,
    EntityExtractResult,
)
from agentmem.pipeline.prompts.entity_extract import build_entity_extract_messages
from agentmem.pipeline.short_id import build_carry_over_id_mapper
from agentmem.pipeline.validate_entity_extract import (
    remap_llm_ids,
    validate_entity_extract_batch,
)


async def extract_entities_from_chunk(
        *,
        llm_client: LLMClient,
        chunk_text: str,
        prev_chunk_entities: list[CarryOverEntity],
) -> EntityExtractResult:
    id_mapper = build_carry_over_id_mapper(prev_chunk_entities)
    messages = build_entity_extract_messages(
        chunk_text,
        prev_chunk_entities,
        id_mapper,
    )
    response = await llm_client.complete_json(
        messages,
        EntityExtractLLMResponse,
    )
    remapped = remap_llm_ids(response.entities, id_mapper)
    changes, warnings = validate_entity_extract_batch(
        remapped,
        id_mapper=id_mapper,
        carry_over=prev_chunk_entities,
    )
    return EntityExtractResult(changes=changes, warnings=warnings)

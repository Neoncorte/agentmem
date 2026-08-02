from agentmem.clients.protocols import LLMClient
from agentmem.models.extraction import (
    CarryOverEntity,
    EntitySummaryGenLLMResponse,
    EntitySummaryGenResult,
)
from agentmem.pipeline.prompts.entity_summary_gen import build_entity_summary_gen_messages
from agentmem.pipeline.short_id import build_entity_id_mapper
from agentmem.pipeline.validate_entity_summary_gen import (
    remap_summary_gen_llm_ids,
    validate_entity_summary_gen_batch,
)


async def generate_entity_summaries_from_chunk(
        *,
        llm_client: LLMClient,
        chunk_text: str,
        target_entities: list[CarryOverEntity],
) -> EntitySummaryGenResult:
    current_summaries = {entity.uuid: entity.summary for entity in target_entities}
    expected_uuids = frozenset(current_summaries)
    id_mapper = build_entity_id_mapper(target_entities)
    messages = build_entity_summary_gen_messages(
        chunk_text,
        target_entities,
        id_mapper,
    )
    response = await llm_client.complete_json(
        messages,
        EntitySummaryGenLLMResponse,
    )
    remapped = remap_summary_gen_llm_ids(response.entities, id_mapper)
    changes, warnings = validate_entity_summary_gen_batch(
        remapped,
        id_mapper=id_mapper,
        expected_uuids=expected_uuids,
        current_summaries=current_summaries,
    )
    return EntitySummaryGenResult(changes=changes, warnings=warnings)

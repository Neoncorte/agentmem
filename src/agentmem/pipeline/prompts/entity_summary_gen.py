import json

from agentmem.clients.protocols import ChatMessage
from agentmem.config import (
    ENTITY_SUMMARY_GEN_PROMPT_VERSION,
    ENTITY_SUMMARY_SOFT_LIMIT_TOKENS,
)
from agentmem.models.extraction import CarryOverEntity
from agentmem.pipeline.prompts.chunk_text import format_current_chunk_text_block
from agentmem.pipeline.short_id import CarryOverIdMapper

_TARGET_ENTITIES_SECTION_TITLE = (
    "Target entities for this chunk (return one summary result per entity):"
)

_SUMMARY_RULES = """
SUMMARY RULES:

Scope
- Generate or update a full standalone summary for each target entity using ONLY the current
  chunk text and that entity's current summary (when present).
- Do not create new entities, change entity identity, deduplicate, or extract facts.

Actions (one per input entity)
- unchanged: current summary remains accurate; do NOT return a summary field.
- update: return a full replacement summary consolidating current summary (if any) with new
  confirmed details from the chunk.
- New entities with empty current summary MUST receive update with a full summary.

Summary content
- Each summary must be self-contained and understandable without the chunk.
- Include only information confirmed by the current summary (if any) and the current chunk text.
- Preserve the distinction between the entity itself and other entities related to it.
- Do NOT absorb separately mentioned services, technologies, industries, capabilities, organizations,
  or people into the main entity's summary as a list substitute — those remain distinct entities.

Length
- Target roughly {soft_limit} tokens per summary (soft guidance only).
"""

_OUTPUT_DISCIPLINE = """
OUTPUT DISCIPLINE:
- Return exactly one result per input entity, matched by id (e1, e2, …).
- Return ONLY the JSON matching the response schema. No preamble or trailing notes.
"""


def build_entity_summary_gen_messages(
        chunk_text: str,
        target_entities: list[CarryOverEntity],
        id_mapper: CarryOverIdMapper,
) -> list[ChatMessage]:
    entities_payload = []
    for entity in target_entities:
        item: dict[str, str] = {
            "id": id_mapper.to_prompt_id(entity.uuid),
            "name": entity.name,
            "qualifier": entity.qualifier,
            "summary": entity.summary,
        }
        if entity.entity_type is not None:
            item["entity_type"] = entity.entity_type
        entities_payload.append(item)

    entities_block = json.dumps(entities_payload, ensure_ascii=False, indent=2)
    chunk_block = format_current_chunk_text_block(chunk_text)

    system = (
        f"Prompt version: {ENTITY_SUMMARY_GEN_PROMPT_VERSION}\n\n"
        "Generate or update entity summaries for the chunk-scoped target entity set.\n\n"
        f"{_SUMMARY_RULES.format(soft_limit=ENTITY_SUMMARY_SOFT_LIMIT_TOKENS).strip()}\n\n"
        f"{_OUTPUT_DISCIPLINE.strip()}"
    )
    user = (
        f"{chunk_block}\n\n"
        f"{_TARGET_ENTITIES_SECTION_TITLE}\n"
        f"{entities_block}\n\n"
        "Return structured summary results for each target entity."
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]

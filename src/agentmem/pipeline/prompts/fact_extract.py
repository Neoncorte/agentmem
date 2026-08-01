import json
import logging

from agentmem.clients.protocols import ChatMessage
from agentmem.models.extraction import (
    CarryOverEntity,
    CarryOverFact,
)
from agentmem.pipeline.domain_vocabulary import format_predicates_for_extract_hint
from agentmem.pipeline.prompts.chunk_text import format_current_chunk_text_block
from agentmem.pipeline.short_id import CarryOverIdMapper

logger = logging.getLogger(__name__)

_TARGET_ENTITIES_INTRO = (
    "Target entities for this chunk (endpoints must come from this set):"
)
_PREV_CHUNK_FACTS_SECTION_TITLE = "Facts from the previous chunk (use id only for updates):"

_FACT_RULES = """
FACT RULES:

Scope and grounding
- Extract ONLY facts explicitly supported by the current chunk text below — no world knowledge.

Carry-over policy
- Output ONLY changes relative to facts from the previous chunk:
  - new facts linking entities from the target entity set;
  - updates to previous-chunk facts whose fact text and/or endpoints changed per this chunk.
- Do NOT re-emit unchanged facts from the previous chunk. An empty list is valid.
- For updates to facts from the previous chunk, include the carry-over id field.

Fact text
- fact: one self-contained sentence understandable without the chunk; no filler.
- Prefer full entity names from the target entity set when the chunk provides them.

Endpoints
- source and target MUST reference entities from the target entity set (use id or name).
- Each fact is a directed edge source → target. Write the fact sentence first, then set
  source and target to match it (grammatical subject → source, recipient/object → target).

Self-loops vs directed edges
- Self-loop (source = target) ONLY for a scalar attribute naming no other target-set entity.
  If the text relates this entity to another target-set entity (e.g. role at, member of,
  provided by, used by) — even when that second entity is only named elsewhere in the chunk,
  such as a heading or intro — source and target must be the two distinct entities.
- Do NOT extract a self-loop fact if the information is already captured in the entity's qualifier —
  facts should add detail beyond what the qualifier already states.

Do not extract
- Do not assign predicates, temporal fields, or evidence quotes.
"""

_OUTPUT_DISCIPLINE = """
OUTPUT DISCIPLINE:
- Per fact item, output fields in order: fact, source, target (id only for carry-over updates).
- Return ONLY the JSON matching the response schema. No preamble or trailing notes.
"""

_DOMAIN_PREDICATES_HINT = """
DOMAIN RELATIONSHIP HINT (soft recommendation, not a whitelist):
When this chunk explicitly supports directed relationships between entities in the target set
typical of these relationship types, consider extracting them: {labels}.
Also extract any other facts that satisfy the FACT RULES above.
This hint does not override chunk-only extraction, endpoint rules, carry-over policy, or post-validation.
"""


def build_fact_extract_messages(
        chunk_text: str,
        target_entities: list[CarryOverEntity],
        prev_chunk_facts: list[CarryOverFact],
        entity_id_mapper: CarryOverIdMapper,
        fact_id_mapper: CarryOverIdMapper,
        *,
        recommended_predicates: list[str] | None = None,
) -> tuple[list[ChatMessage], list[str]]:
    warnings: list[str] = []

    carry_over_payload: list[dict[str, str]] = []
    for fact in prev_chunk_facts:
        source_id = entity_id_mapper.uuid_to_id.get(fact.source_uuid)
        target_id = entity_id_mapper.uuid_to_id.get(fact.target_uuid)
        if source_id is None or target_id is None:
            logger.debug(
                "Carry-over fact excluded from prompt: endpoint entity not in "
                "current chunk target set (fact=%r)",
                fact.fact,
            )
            continue
        carry_over_payload.append(
            {
                "id": fact_id_mapper.to_prompt_id(fact.uuid),
                "fact": fact.fact,
                "source": source_id,
                "target": target_id,
            },
        )

    entity_payload: list[dict[str, str]] = []
    for entity in target_entities:
        item: dict[str, str] = {
            "id": entity_id_mapper.to_prompt_id(entity.uuid),
            "name": entity.name,
            "qualifier": entity.qualifier,
        }
        if entity.entity_type is not None:
            item["entity_type"] = entity.entity_type
        entity_payload.append(item)
    entity_section = ""
    if entity_payload:
        entity_section = (
            f"{_TARGET_ENTITIES_INTRO}\n"
            f"{json.dumps(entity_payload, ensure_ascii=False, indent=2)}\n\n"
        )
    prev_facts_section = ""
    if carry_over_payload:
        prev_facts_section = (
            f"{_PREV_CHUNK_FACTS_SECTION_TITLE}\n"
            f"{json.dumps(carry_over_payload, ensure_ascii=False, indent=2)}\n\n"
        )

    rules_block = _FACT_RULES.strip()
    if recommended_predicates:
        hint_labels = format_predicates_for_extract_hint(recommended_predicates)
        rules_block = (
            f"{rules_block}\n\n"
            f"{_DOMAIN_PREDICATES_HINT.format(labels=hint_labels).strip()}"
        )
    system = (
        "You extract facts from a single text chunk for a structured knowledge graph. "
        "Return only fact changes relative to facts from the previous chunk.\n\n"
        f"{rules_block}\n\n"
        f"{_OUTPUT_DISCIPLINE.strip()}"
    )
    user = (
        f"{entity_section}"
        f"{prev_facts_section}"
        f"{format_current_chunk_text_block(chunk_text)}\n\n"
        "Return structured fact changes extracted from this chunk only."
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ], warnings

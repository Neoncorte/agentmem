import json
import logging

from agentmem.clients.protocols import ChatMessage
from agentmem.models.extraction import (
    CarryOverEntity,
    CarryOverFact,
)
from agentmem.pipeline.domain_vocabulary import format_predicates_for_extract_hint
from agentmem.pipeline.prompts.chunk_text import format_current_chunk_text_block
from agentmem.pipeline.prompts.fact_extract_entities import (
    split_target_entities_for_fact_prompt,
)
from agentmem.pipeline.prompts.prompt_sections import format_entity_list_section
from agentmem.pipeline.short_id import CarryOverIdMapper

logger = logging.getLogger(__name__)

_THIS_CHUNK_ENTITIES_SECTION_TITLE = "Entities extracted or updated in this chunk:"
_PREV_CHUNK_ENTITIES_SECTION_TITLE = "Entities from the previous chunk:"
_GRAPH_SIMILAR_ENTITIES_SECTION_TITLE = "Similar entities found in the graph:"
_PREV_CHUNK_FACTS_SECTION_TITLE = "Facts from the previous chunk (use id only for updates):"

_FACT_RULES = """
FACT RULES:
1. Extract ONLY facts explicitly supported by the current chunk text below — no world knowledge.
2. Output ONLY changes relative to facts from the previous chunk:
   - new facts linking entities from the target entity set;
   - updates to previous-chunk facts whose fact text and/or endpoints changed per this chunk.
3. Do NOT re-emit unchanged facts from the previous chunk. An empty list is valid.
4. fact: one self-contained sentence understandable without the chunk; no filler.
5. Prefer full entity names from the target entity set when the chunk provides them.
6. source and target MUST reference entities from the target entity set (use id or name).
7. Self-loop (source = target) ONLY for a scalar attribute naming no other target-set entity.
   If the text relates this entity to another target-set entity (e.g. role at, member of,
   provided by, used by) — even when that second entity is only named elsewhere in the chunk,
   such as a heading or intro — source and target must be the two distinct entities.
   Do NOT extract a self-loop fact if the information is already captured in the entity's qualifier —
   facts should add detail beyond what the qualifier already states.
8. For updates to facts from the previous chunk, include the carry-over id field.
9. Do not assign predicates, temporal fields, or evidence quotes.
10. Each fact is a directed edge source → target. Write the fact sentence first, then set
    source and target to match it (grammatical subject → source, recipient/object → target).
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
        prev_chunk_entities: list[CarryOverEntity],
        graph_similar_entities: list[CarryOverEntity],
        extract_unchanged_uuids: frozenset[str],
        recommended_predicates: list[str] | None = None,
) -> tuple[list[ChatMessage], list[str]]:
    warnings: list[str] = []
    this_chunk_entities, prev_chunk_target_entities, graph_similar_target_entities = (
        split_target_entities_for_fact_prompt(
            target_entities,
            prev_chunk_entities=prev_chunk_entities,
            graph_similar_entities=graph_similar_entities,
            extract_unchanged_uuids=extract_unchanged_uuids,
        )
    )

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

    entity_sections = (
            format_entity_list_section(
                _THIS_CHUNK_ENTITIES_SECTION_TITLE,
                this_chunk_entities,
                entity_id_mapper,
                include_entity_type=True,
            )
            + format_entity_list_section(
        _PREV_CHUNK_ENTITIES_SECTION_TITLE,
        prev_chunk_target_entities,
        entity_id_mapper,
        include_entity_type=True,
    )
            + format_entity_list_section(
        _GRAPH_SIMILAR_ENTITIES_SECTION_TITLE,
        graph_similar_target_entities,
        entity_id_mapper,
        include_entity_type=True,
    )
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
        "Target entities for this chunk (endpoints must come from any list below):\n\n"
        f"{entity_sections}"
        f"{prev_facts_section}"
        f"{format_current_chunk_text_block(chunk_text)}\n\n"
        "Return structured fact changes extracted from this chunk only."
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ], warnings

import json

from agentmem.clients.protocols import ChatMessage
from agentmem.models.extraction import (
    CarryOverEntity,
    CarryOverFact,
)
from agentmem.pipeline.short_id import CarryOverIdMapper

_FACT_RULES = """
FACT RULES:
1. Extract ONLY facts explicitly supported by the chunk text below — no world knowledge.
2. Output ONLY changes relative to carry-over facts:
   - new facts linking entities from the target entity set;
   - updates to carry-over facts whose fact text and/or endpoints changed per this chunk.
3. Do NOT re-emit unchanged carry-over facts. An empty list is valid.
4. fact: one self-contained sentence understandable without the chunk; no filler.
5. Prefer full entity names from the target entity set when the chunk provides them.
6. source and target MUST reference entities from the target entity set (use id or name).
7. Self-loop (source = target) ONLY for a scalar attribute naming no other target-set entity.
   If the text relates this entity to another target-set entity (e.g. role at, member of,
   provided by, used by) — even when that second entity is only named elsewhere in the chunk,
   such as a heading or intro — source and target must be the two distinct entities.
8. For carry-over fact updates, include the carry-over id field.
9. Do not assign predicates, temporal fields, or evidence quotes.
10. Each fact is a directed edge source → target. Write the fact sentence first, then set
    source and target to match it (grammatical subject → source, recipient/object → target).
"""

_OUTPUT_DISCIPLINE = """
OUTPUT DISCIPLINE:
- Per fact item, output fields in order: fact, source, target (id only for carry-over updates).
- Return ONLY the JSON matching the response schema. No preamble or trailing notes.
"""


def _entity_prompt_item(
        entity: CarryOverEntity,
        entity_id_mapper: CarryOverIdMapper,
) -> dict[str, str]:
    item: dict[str, str] = {
        "id": entity_id_mapper.to_prompt_id(entity.uuid),
        "name": entity.name,
        "summary": entity.summary,
    }
    if entity.entity_type is not None:
        item["entity_type"] = entity.entity_type
    return item


def _split_target_entities(
        target_entities: list[CarryOverEntity],
        chunk_entity_uuids: frozenset[str],
) -> tuple[list[CarryOverEntity], list[CarryOverEntity]]:
    chunk_entities = [
        entity for entity in target_entities if entity.uuid in chunk_entity_uuids
    ]
    existing_entities = [
        entity for entity in target_entities if entity.uuid not in chunk_entity_uuids
    ]
    return chunk_entities, existing_entities


def build_fact_extract_messages(
        chunk_text: str,
        target_entities: list[CarryOverEntity],
        carry_over_facts: list[CarryOverFact],
        entity_id_mapper: CarryOverIdMapper,
        fact_id_mapper: CarryOverIdMapper,
        *,
        chunk_entity_uuids: frozenset[str],
) -> tuple[list[ChatMessage], list[str]]:
    warnings: list[str] = []
    chunk_entities, existing_entities = _split_target_entities(
        target_entities,
        chunk_entity_uuids,
    )
    chunk_payload = [
        _entity_prompt_item(entity, entity_id_mapper)
        for entity in chunk_entities
    ]
    existing_payload = [
        _entity_prompt_item(entity, entity_id_mapper)
        for entity in existing_entities
    ]
    carry_over_payload: list[dict[str, str]] = []
    for fact in carry_over_facts:
        source_id = entity_id_mapper.uuid_to_id.get(fact.source_uuid)
        target_id = entity_id_mapper.uuid_to_id.get(fact.target_uuid)
        if source_id is None or target_id is None:
            warnings.append(
                "Carry-over fact skipped: endpoint not in target entity set "
                f"({fact.fact!r})",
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

    chunk_block = (
        json.dumps(chunk_payload, ensure_ascii=False, indent=2)
        if chunk_payload
        else "(none — no entities extracted or updated from this chunk)"
    )
    existing_block = (
        json.dumps(existing_payload, ensure_ascii=False, indent=2)
        if existing_payload
        else "(none — first chunk or empty carry-over)"
    )
    carry_over_block = (
        json.dumps(carry_over_payload, ensure_ascii=False, indent=2)
        if carry_over_payload
        else "(none — first chunk or empty carry-over)"
    )

    system = (
        "You extract facts from a single text chunk for a structured knowledge graph. "
        "Return only fact changes relative to the carry-over list.\n"
        f"{_FACT_RULES.strip()}\n"
        f"{_OUTPUT_DISCIPLINE.strip()}"
    )
    user = (
        "Target entities for this chunk (endpoints must come from either list):\n\n"
        f"Entities extracted or updated from this chunk:\n"
        f"{chunk_block}\n\n"
        f"Existing entities (from prior chunks / carry-over):\n"
        f"{existing_block}\n\n"
        f"Carry-over facts from the previous chunk (use id only for updates):\n"
        f"{carry_over_block}\n\n"
        f"Chunk text:\n"
        f"---\n"
        f"{chunk_text}\n"
        f"---\n\n"
        "Return structured fact changes extracted from this chunk only."
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ], warnings

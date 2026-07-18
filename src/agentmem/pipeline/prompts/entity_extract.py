import json

from agentmem.clients.protocols import ChatMessage
from agentmem.config import (
    ENTITY_EXTRACT_PROMPT_VERSION,
    ENTITY_SUMMARY_SOFT_LIMIT_TOKENS,
)
from agentmem.models.extraction import CarryOverEntity
from agentmem.pipeline.short_id import CarryOverIdMapper

_ENTITY_EXCLUSIONS = """
NEVER extract entities that are:
- Pronouns or unresolved references ("he", "the city", "this issue", "that rule")
- Wide abstract concepts or feelings (joy, balance, growth, motivation, resilience)
- Generic common nouns or bare object words (day, life, people, work, stuff, things, time)
- Generic media/event nouns unless uniquely identified ("photo", "game", "meeting", "event")
- Broad institutional nouns unless explicitly named ("government", "company", "team")
- Dates, times, timestamps, durations, quantities, prices, or coordinates as entities
  (keep them in fact text as properties of the relevant entity)
- Bare relational or kinship terms ("dad", "boss", "dog", "cat") — qualify with possessor
  ("Nisha's dad", "Jordan's cat") when the possessor is named in the chunk
- Sentence fragments, clauses, imperative verb phrases, or quoted slogans as entity names
- Multiple-choice labels, template tokens, or rubric scaffolding from structured forms
When in doubt, do NOT extract the entity.
"""

_ENTITY_RULES = f"""
ENTITY RULES:
1. Extract ONLY entities explicitly mentioned in the chunk text below.
2. Use the most specific form present ("road cycling" not "cycling", "wool coat" not "coat").
3. Prefer full names when the chunk provides them.
4. Entity names must be noun phrases for discrete things — at most 5 words.
5. When someone owns, uses, or created something specific, qualify it with the possessor
   when helpful ("James's notebook", "Calvin's guitar") rather than a bare generic noun.
6. Extract named objects, places, organizations, and activities when specific enough to
   distinguish them from other items of the same category.
7. Do NOT extract relationships, actions, roles, or temporal information as entities.
8. Summary: 1-3 factual sentences; max ~{ENTITY_SUMMARY_SOFT_LIMIT_TOKENS} tokens.
   Output the complete standalone description of the entity (not a chunk-only delta).
   For updates, the summary replaces the carry-over summary entirely.
   State facts directly; avoid filler verbs like "mentioned", "discussed", "noted", "stated".
9. Do not use outside or world knowledge — only the current chunk text.
10. Carry-over block lists entities from the previous chunk target set plus tenant search hints.
    Use it only for entities also mentioned in this chunk.
11. Output the full chunk-relevant entity set — one item per mentioned entity:
    - insert: new entity mentioned in this chunk — {{name, summary}} without id;
    - unchanged: carry-over entity mentioned without field changes — {{id, action: "unchanged"}};
    - update: carry-over entity with changed name and/or summary — {{id, action: "update", ...}}.
12. Do not include carry-over or hint entities that are not mentioned in this chunk.
    An empty list is valid only when the chunk has no extractable entities.
13. Name and summary must identify the entity without the chunk; if a name is ambiguous
    on its own, disambiguate in name or summary from chunk meaning, or omit the entity.
{_ENTITY_EXCLUSIONS.strip()}
"""

_OUTPUT_DISCIPLINE = """
OUTPUT DISCIPLINE:
- Entity name: a literal mention from the chunk, not a full sentence or action item.
- Return ONLY the JSON matching the response schema. No preamble or trailing notes.
"""

_DOMAIN_ENTITY_TYPES_HINT = """
DOMAIN ENTITY TYPE HINT (soft recommendation, not a whitelist):
When this chunk explicitly names discrete entities typical of these categories, consider extracting them: {labels}.
Also extract any other discrete entities that satisfy the ENTITY RULES above.
This hint does not override chunk-only extraction, no world knowledge, carry-over policy, or post-validation.
"""


def build_entity_extract_messages(
        chunk_text: str,
        carry_over: list[CarryOverEntity],
        id_mapper: CarryOverIdMapper,
        *,
        recommended_entity_types: list[str] | None = None,
) -> list[ChatMessage]:
    carry_over_payload = [
        {
            "id": id_mapper.to_prompt_id(entity.uuid),
            "name": entity.name,
            "summary": entity.summary,
        }
        for entity in carry_over
    ]
    carry_over_block = (
        json.dumps(carry_over_payload, ensure_ascii=False, indent=2)
        if carry_over_payload
        else "(none — first chunk or empty carry-over)"
    )
    rules_block = _ENTITY_RULES.strip()
    if recommended_entity_types:
        rules_block = (
            f"{rules_block}\n"
            f"{_DOMAIN_ENTITY_TYPES_HINT.format(labels=', '.join(recommended_entity_types)).strip()}"
        )
    system = (
        "You extract entities from a single text chunk for a structured knowledge graph. "
        "Return the full set of entities mentioned in this chunk.\n"
        f"{rules_block}\n"
        f"{_OUTPUT_DISCIPLINE.strip()}"
    )
    user = (
        f"Carry-over entities (previous chunk target set plus tenant search hints; "
        f"use id for unchanged/update only when the entity is mentioned in this chunk):\n"
        f"{carry_over_block}\n\n"
        f"Chunk text:\n"
        f"---\n"
        f"{chunk_text}\n"
        f"---\n\n"
        "Return structured entities mentioned in this chunk only."
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]

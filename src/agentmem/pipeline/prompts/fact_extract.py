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
_SECTION_PATH_SECTION_TITLE = (
    "Section path (use to restore context for deictic references):"
)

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
- When a section path is present, use it together with the target entity set to resolve
  deictic references in the chunk (we, our, us, our team, our company) to the correct
  source/target endpoints — typically the org or page subject named in the path.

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

_FACT_NEGATIVE_EXAMPLES = """
NEGATIVE EXAMPLES (illustrative — apply the same logic to the current chunk):

<EXAMPLE>
Chunk text: "Horizon Systems provides Data Migration Suite and Audit Portal to enterprise clients."
Target entities: e1 Horizon Systems (Company), e2 Data Migration Suite (Product), e3 Audit Portal (Product)
Good: directed facts e1→e2 and e1→e3 ("Horizon Systems provides Data Migration Suite…").
Do NOT: self-loop on e2 or e3 ("Data Migration Suite is an enterprise product") when the chunk names the
provider org and a provide/offering relation — use directed edges between the two distinct entities.
</EXAMPLE>

<EXAMPLE>
Chunk text: "Dr. Ana Morales – Director of Research at Cedar Institute. 18 years in structural biology."
Target entities: e1 Dr. Ana Morales (Person), e2 Cedar Institute (Organization)
Good: directed e1→e2 "Dr. Ana Morales is Director of Research at Cedar Institute" (role title names a
second target-set entity).
Do NOT: only a self-loop e1→e1 about years of experience while omitting the role-at-org edge in the
same line — when the chunk states a person's role at another target-set entity, source and target must
be those two distinct entities, not a self-loop.
</EXAMPLE>

<EXAMPLE>
Previous-chunk facts: f1 fact="Lakeside Manufacturing is headquartered in Portland." source=e1 target=e2
Chunk text: "Lakeside Manufacturing moved its headquarters to Chicago."
Good: update f1 (include id) with revised fact text and/or endpoints reflecting the move.
Do NOT: re-emit f1 unchanged — carry-over facts with no material change must be omitted from output.
Do NOT: output f1 unchanged and also add a new duplicate fact for the same relationship.
</EXAMPLE>

<EXAMPLE>
Chunk text: "Pioneer Analytics joined the Open Science Consortium."
Target entities: e1 Pioneer Analytics (Company), e2 Open Science Consortium (Program)
Good: e1→e2 "Pioneer Analytics joined the Open Science Consortium" (grammatical subject → source).
Do NOT: e2→e1 with swapped endpoints unless the chunk states the relationship in that direction.
</EXAMPLE>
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


def format_section_path_block(section_path: str | None) -> str:
    if not section_path:
        return ""
    return f"{_SECTION_PATH_SECTION_TITLE}\n{section_path}\n\n"


def build_fact_extract_messages(
        chunk_text: str,
        target_entities: list[CarryOverEntity],
        prev_chunk_facts: list[CarryOverFact],
        entity_id_mapper: CarryOverIdMapper,
        fact_id_mapper: CarryOverIdMapper,
        *,
        recommended_predicates: list[str] | None = None,
        section_path: str | None = None,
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

    rules_block = f"{_FACT_RULES.strip()}\n\n{_FACT_NEGATIVE_EXAMPLES.strip()}"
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
        f"{format_section_path_block(section_path)}"
        f"{format_current_chunk_text_block(chunk_text)}\n\n"
        "Return structured fact changes extracted from this chunk only."
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ], warnings

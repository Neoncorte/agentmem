import json

from agentmem.clients.protocols import ChatMessage
from agentmem.models.extraction import (
    EntityClassifyCandidate,
    EntityExtractChange,
)
from agentmem.pipeline.normalize import normalize_entity_name
from agentmem.pipeline.short_id import CarryOverIdMapper

_CANONICAL_NAME_MATCH_NOTE = (
    "The candidate's name matches the change item's name exactly; "
    "merge if they are the same entity, or rename the change item if it "
    "refers to a distinct entity."
)

_CLASSIFY_RULES = """
CLASSIFY RULES:

- For each entity change, decide insert (new entity) or merge (same entity as a candidate).
- insert: no matching existing entity; id MUST be null; return name and qualifier from the change item;
  entity_type is required — choose a concise type for this entity (reuse tenant vocabulary when appropriate).
- merge: same entity as a candidate; set id to that candidate's id; return consolidated name and
  qualifier for the merged entity; keep the candidate's entity_type unless you need a rare refinement.
- Do not invent entities beyond the change items provided.
- Choose merge only when names/semantics clearly refer to the same entity; similarity_score
  (when present) is a retrieval hint only — it does not override name/semantic judgment.
"""

_OUTPUT_DISCIPLINE = """
OUTPUT DISCIPLINE:
- Return one classification per input change item, in the same order.
- Use only candidate id values from the payload (e1, e2, …); null for insert.
- Return ONLY the JSON matching the response schema. No preamble or trailing notes.
"""


def build_entity_classify_messages(
        changes: list[EntityExtractChange],
        candidates_by_change: list[list[EntityClassifyCandidate]],
        id_mapper: CarryOverIdMapper,
        entity_types: list[str],
        *,
        entity_type_vocab_capped: bool = False,
        entity_type_vocab_total: int = 0,
        graph_vocab_display_count: int | None = None,
) -> list[ChatMessage]:
    if len(changes) != len(candidates_by_change):
        raise ValueError("changes and candidates_by_change must have the same length")

    items_payload = []
    for change, candidates in zip(changes, candidates_by_change, strict=True):
        candidate_payload = []
        for candidate in candidates:
            entry: dict[str, object] = {
                "id": id_mapper.to_prompt_id(candidate.uuid),
                "name": candidate.name,
                "qualifier": candidate.qualifier,
            }
            if candidate.entity_type is not None:
                entry["entity_type"] = candidate.entity_type
            if candidate.similarity_score is not None:
                entry["similarity_score"] = round(candidate.similarity_score, 4)
            if (
                    change.name is not None
                    and normalize_entity_name(change.name)
                    == normalize_entity_name(candidate.name)
            ):
                entry["note"] = _CANONICAL_NAME_MATCH_NOTE
            candidate_payload.append(entry)
        items_payload.append(
            {
                "name": change.name,
                "qualifier": change.qualifier,
                "candidates": candidate_payload,
            },
        )

    entity_types_block = (
        json.dumps(entity_types, ensure_ascii=False)
        if entity_types
        else "(none yet for this tenant)"
    )
    if entity_type_vocab_capped:
        display_count = (
            graph_vocab_display_count
            if graph_vocab_display_count is not None
            else len(entity_types)
        )
        vocab_intro = (
            "Known entity types in this tenant "
            f"(top {display_count} by frequency of {entity_type_vocab_total}; "
            "soft vocabulary, prefer reuse when appropriate; "
            "new types allowed when none match):\n"
        )
    else:
        vocab_intro = (
            "Known entity types in this tenant (soft vocabulary, not exhaustive):\n"
        )
    changes_block = json.dumps(items_payload, ensure_ascii=False, indent=2)

    system = (
        "Classify each entity change against existing graph candidates and deduplicate "
        "by returning insert or merge for each item.\n\n"
        f"{_CLASSIFY_RULES.strip()}\n\n"
        f"{_OUTPUT_DISCIPLINE.strip()}"
    )
    user = (
        f"{vocab_intro}"
        f"{entity_types_block}\n\n"
        f"Entity changes to classify:\n"
        f"{changes_block}\n\n"
        "Return structured classifications for each change item."
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]

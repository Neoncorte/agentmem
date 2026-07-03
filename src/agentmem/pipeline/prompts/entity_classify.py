import json

from agentmem.clients.protocols import ChatMessage
from agentmem.config import ENTITY_SUMMARY_SOFT_LIMIT_TOKENS
from agentmem.models.extraction import (
    EntityClassifyCandidate,
    EntityExtractChange,
)
from agentmem.pipeline.short_id import CarryOverIdMapper

_CLASSIFY_RULES = f"""
CLASSIFY RULES:
1. For each entity change, decide insert | update | unchanged against the candidate list.
2. insert: no matching existing entity; id MUST be null.
3. update: merge with an existing entity (graph candidate or carry-over match); set id to that entity's id.
4. unchanged: duplicate of an existing entity; set id; keep canonical fields from the matched entity
   (name/summary in output should reflect the consolidated entity after merge).
5. Consolidate summary from the change and relevant candidates/carry-over context when updating.
6. Summary: max ~{ENTITY_SUMMARY_SOFT_LIMIT_TOKENS} tokens.
7. entity_type: assign a concise type label (required); reuse tenant vocabulary when appropriate.
8. Do not invent entities beyond the change items provided.
9. Each candidate includes similarity_score (higher = closer retrieval match). Prefer update/unchanged
   only when similarity_score is high AND names/semantics clearly refer to the same entity.
"""

_OUTPUT_DISCIPLINE = """
OUTPUT DISCIPLINE:
- Return one classification per input change item, in the same order.
- Use only id values from the candidate lists; null for insert.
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
        candidate_payload = [
            {
                "id": id_mapper.to_prompt_id(candidate.uuid),
                "name": candidate.name,
                "summary": candidate.summary,
                **(
                    {"entity_type": candidate.entity_type}
                    if candidate.entity_type is not None
                    else {}
                ),
                **(
                    {"similarity_score": round(candidate.similarity_score, 4)}
                    if candidate.similarity_score is not None
                    else {}
                ),
            }
            for candidate in candidates
        ]
        items_payload.append(
            {
                "name": change.name,
                "summary": change.summary,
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
        "You classify entity changes for deduplication against existing graph entities. "
        "Return insert, update, or unchanged for each change item.\n"
        f"{_CLASSIFY_RULES.strip()}\n"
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

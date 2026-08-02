import json

from agentmem.clients.protocols import ChatMessage
from agentmem.config import FACT_CLASSIFY_PROMPT_VERSION
from agentmem.models.extraction import (
    FactClassifyCandidate,
    FactExtractChange,
)
from agentmem.pipeline.short_id import CarryOverIdMapper

_CLASSIFY_RULES = """
CLASSIFY RULES:

Actions (pick one per input change item)
- insert: no matching existing fact for the same endpoint pair (order may differ); id MUST be null.
- update: merge with an existing fact (graph candidate or carry-over match); set id to that fact's id.
- unchanged: duplicate of an existing fact; set id; keep fact text and predicate from the matched fact.

Predicate
- Assign a SCREAMING_SNAKE_CASE label for each classified item.
- Prefer reuse from tenant vocabulary when semantically equivalent; new predicates allowed when none match.

Endpoints
- Endpoints on the change item are fixed from extraction.
- Candidates may list inverted source/target for the same entity pair — merge only when the semantic
  relationship is the same (including symmetric relations), otherwise insert.

Candidates and similarity_score
- Each candidate includes similarity_score (higher = closer retrieval match).
- Prefer update or unchanged only when similarity_score is high AND the fact text describes the same
  relationship.

Scope
- Do not invent facts beyond the change items provided.
"""

_OUTPUT_DISCIPLINE = """
OUTPUT DISCIPLINE:
- Return one classification per input change item, in the same order.
- Use only candidate id values from the payload (e1, e2, …); null for insert.
- Return ONLY the JSON matching the response schema. No preamble or trailing notes.
"""


def build_fact_classify_messages(
        changes: list[FactExtractChange],
        candidates_by_change: list[list[FactClassifyCandidate]],
        id_mapper: CarryOverIdMapper,
        entity_id_mapper: CarryOverIdMapper,
        predicates: list[str],
        *,
        predicate_vocab_capped: bool = False,
        predicate_vocab_total: int = 0,
        graph_vocab_display_count: int | None = None,
) -> list[ChatMessage]:
    if len(changes) != len(candidates_by_change):
        raise ValueError("changes and candidates_by_change must have the same length")

    items_payload = []
    for change, candidates in zip(changes, candidates_by_change, strict=True):
        candidate_payload = [
            {
                "id": id_mapper.to_prompt_id(candidate.uuid),
                "fact": candidate.fact,
                "predicate": candidate.predicate,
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
                "fact": change.fact,
                "source_id": entity_id_mapper.to_prompt_id(change.source_uuid),
                "target_id": entity_id_mapper.to_prompt_id(change.target_uuid),
                "candidates": candidate_payload,
            },
        )

    predicates_block = (
        json.dumps(predicates, ensure_ascii=False)
        if predicates
        else "(none yet for this tenant)"
    )
    if predicate_vocab_capped:
        display_count = (
            graph_vocab_display_count
            if graph_vocab_display_count is not None
            else len(predicates)
        )
        vocab_intro = (
            "Known predicates in this tenant "
            f"(top {display_count} by frequency of {predicate_vocab_total}; "
            "soft vocabulary, prefer reuse when equivalent; "
            "new predicates allowed when none match):\n"
        )
    else:
        vocab_intro = (
            "Known predicates in this tenant "
            "(soft vocabulary, prefer reuse when equivalent):\n"
        )
    changes_block = json.dumps(items_payload, ensure_ascii=False, indent=2)

    system = (
        "You classify fact changes for deduplication against existing graph facts. "
        "Return insert, update, or unchanged for each change item.\n\n"
        f"{_CLASSIFY_RULES.strip()}\n\n"
        f"{_OUTPUT_DISCIPLINE.strip()}"
    )
    user = (
        f"{vocab_intro}"
        f"{predicates_block}\n\n"
        f"Fact changes to classify:\n"
        f"{changes_block}\n\n"
        "Return structured classifications for each change item."
    )
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]

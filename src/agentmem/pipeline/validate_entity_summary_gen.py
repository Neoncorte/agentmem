from agentmem.config import MAX_ENTITY_SUMMARY_LENGTH
from agentmem.models.extraction import (
    EntitySummaryChange,
    EntitySummaryGenLLMItem,
)
from agentmem.pipeline.short_id import CarryOverIdMapper
from collections import Counter
from dataclasses import dataclass

_VALID_ACTIONS = frozenset({"unchanged", "update"})


@dataclass(frozen=True)
class _RemappedSummaryGenItem:
    action: str
    summary: str | None
    llm_id: str | None
    resolved_uuid: str | None


def remap_summary_gen_llm_ids(
        items: list[EntitySummaryGenLLMItem],
        id_mapper: CarryOverIdMapper,
) -> list[_RemappedSummaryGenItem]:
    remapped: list[_RemappedSummaryGenItem] = []
    for item in items:
        resolved_uuid = id_mapper.resolve_id(item.id) if item.id is not None else None
        remapped.append(
            _RemappedSummaryGenItem(
                action=item.action,
                summary=item.summary,
                llm_id=item.id,
                resolved_uuid=resolved_uuid,
            ),
        )
    return remapped


def validate_entity_summary_gen_batch(
        items: list[_RemappedSummaryGenItem],
        *,
        id_mapper: CarryOverIdMapper,
        expected_uuids: frozenset[str],
        current_summaries: dict[str, str],
) -> tuple[list[EntitySummaryChange], list[str]]:
    del id_mapper

    warnings: list[str] = []
    changes: list[EntitySummaryChange] = []

    duplicate_ids: set[str | None] = set()
    id_counts = Counter(item.llm_id for item in items if item.llm_id is not None)
    duplicate_ids = {prompt_id for prompt_id, count in id_counts.items() if count > 1}

    seen_uuids: set[str] = set()
    for item in items:
        action = item.action
        llm_id = item.llm_id
        display_id = llm_id or "<missing>"

        if llm_id is not None and llm_id in duplicate_ids:
            warnings.append(
                f"Entity summary rejected: ambiguous duplicate id {llm_id!r}",
            )
            continue

        if item.resolved_uuid is None:
            warnings.append(
                f"Entity summary rejected: unknown id {display_id!r}",
            )
            continue

        entity_uuid = item.resolved_uuid
        if entity_uuid not in expected_uuids:
            warnings.append(
                f"Entity summary rejected: id {display_id!r} not in target entity set",
            )
            continue

        if entity_uuid in seen_uuids:
            warnings.append(
                f"Entity summary rejected: duplicate result for entity {entity_uuid!r}",
            )
            continue

        if action not in _VALID_ACTIONS:
            warnings.append(
                f"Entity summary rejected: invalid action {action!r} for id {display_id!r}",
            )
            continue

        if action == "unchanged":
            if not current_summaries.get(entity_uuid, "").strip():
                warnings.append(
                    f"Entity summary rejected: unchanged action invalid for entity "
                    f"with empty current summary (id {display_id!r})",
                )
                continue
            if item.summary is not None and item.summary.strip():
                warnings.append(
                    f"Entity summary rejected: unchanged action must not include summary "
                    f"for id {display_id!r}",
                )
                continue
            seen_uuids.add(entity_uuid)
            changes.append(
                EntitySummaryChange(
                    uuid=entity_uuid,
                    action="unchanged",
                ),
            )
            continue

        summary_text = (item.summary or "").strip()
        if not summary_text:
            warnings.append(
                f"Entity summary rejected: empty summary for update id {display_id!r}",
            )
            continue

        if len(summary_text) > MAX_ENTITY_SUMMARY_LENGTH:
            warnings.append(
                f"Entity summary rejected: summary exceeds max length "
                f"({MAX_ENTITY_SUMMARY_LENGTH}) for id {display_id!r}",
            )
            continue

        seen_uuids.add(entity_uuid)
        changes.append(
            EntitySummaryChange(
                uuid=entity_uuid,
                action="update",
                summary=summary_text,
            ),
        )

    for entity_uuid in expected_uuids:
        if entity_uuid not in seen_uuids:
            warnings.append(
                f"Entity summary missing for entity {entity_uuid!r}; "
                f"keeping current summary",
            )

    return changes, warnings

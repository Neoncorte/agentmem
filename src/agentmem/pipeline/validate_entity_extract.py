from agentmem.config import MAX_ENTITY_EXTRACT_SUMMARY_LENGTH
from agentmem.models.extraction import (
    CarryOverEntity,
    EntityExtractChange,
    EntityExtractLLMItem,
)
from agentmem.pipeline.normalize import normalize_entity_name
from agentmem.pipeline.short_id import CarryOverIdMapper
from dataclasses import dataclass


@dataclass(frozen=True)
class _RemappedEntityExtractItem:
    name: str
    summary: str
    llm_id: str | None
    carry_over_uuid: str | None


def remap_llm_ids(
        items: list[EntityExtractLLMItem],
        id_mapper: CarryOverIdMapper,
) -> list[_RemappedEntityExtractItem]:
    remapped: list[_RemappedEntityExtractItem] = []
    for item in items:
        carry_over_uuid = id_mapper.resolve_id(item.id) if item.id is not None else None
        remapped.append(
            _RemappedEntityExtractItem(
                name=item.name,
                summary=item.summary,
                llm_id=item.id,
                carry_over_uuid=carry_over_uuid,
            ),
        )
    return remapped


def validate_entity_extract_batch(
        items: list[_RemappedEntityExtractItem],
        *,
        id_mapper: CarryOverIdMapper,
        carry_over: list[CarryOverEntity],
) -> tuple[list[EntityExtractChange], list[str]]:
    del id_mapper

    changes: list[EntityExtractChange] = []
    warnings: list[str] = []
    seen_normalized_names: set[str] = set()

    carry_over_by_norm: dict[str, list[CarryOverEntity]] = {}
    for entity in carry_over:
        carry_over_by_norm.setdefault(normalize_entity_name(entity.name), []).append(entity)

    for item in items:
        name = item.name.strip()
        summary = item.summary.strip()
        display_name = item.name if item.name.strip() else item.name

        if not name:
            warnings.append(f"Entity {display_name!r} rejected: empty name")
            continue

        if not summary:
            warnings.append(f"Entity {name!r} rejected: empty summary")
            continue

        if len(summary) > MAX_ENTITY_EXTRACT_SUMMARY_LENGTH:
            warnings.append(
                f"Entity {name!r} rejected: summary length {len(summary)} "
                f"exceeds {MAX_ENTITY_EXTRACT_SUMMARY_LENGTH}",
            )
            continue

        if item.llm_id is not None and item.carry_over_uuid is None:
            warnings.append(
                f"Entity {name!r} rejected: unresolved carry-over id {item.llm_id!r}",
            )
            continue

        normalized = normalize_entity_name(name)
        if normalized in seen_normalized_names:
            warnings.append(
                f"Entity {name!r} rejected: duplicate normalized name {name!r}",
            )
            continue

        carry_over_uuid = item.carry_over_uuid
        if carry_over_uuid is None:
            matches = carry_over_by_norm.get(normalized, [])
            if len(matches) > 1:
                warnings.append(
                    f"Entity {name!r} rejected: ambiguous carry-over name match",
                )
                continue
            if len(matches) == 1:
                carry_over_uuid = matches[0].uuid

        seen_normalized_names.add(normalized)
        changes.append(
            EntityExtractChange(
                name=name,
                summary=summary,
                uuid=carry_over_uuid,
            ),
        )

    return changes, warnings

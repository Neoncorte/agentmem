import uuid

from agentmem.config import MAX_ENTITY_SUMMARY_LENGTH
from agentmem.models.extraction import (
    CarryOverEntity,
    ClassifiedEntityChange,
    EntityClassifyCandidate,
    EntityClassifyLLMItem,
)
from agentmem.pipeline.short_id import CarryOverIdMapper
from dataclasses import dataclass

_VALID_ACTIONS = frozenset({"insert", "update", "unchanged"})


@dataclass(frozen=True)
class _RemappedClassifyItem:
    action: str
    name: str
    summary: str
    entity_type: str | None
    llm_id: str | None
    resolved_uuid: str | None


def remap_classify_llm_ids(
        items: list[EntityClassifyLLMItem],
        id_mapper: CarryOverIdMapper,
) -> list[_RemappedClassifyItem]:
    remapped: list[_RemappedClassifyItem] = []
    for item in items:
        resolved_uuid = id_mapper.resolve_id(item.id) if item.id is not None else None
        remapped.append(
            _RemappedClassifyItem(
                action=item.action,
                name=item.name,
                summary=item.summary,
                entity_type=item.entity_type,
                llm_id=item.id,
                resolved_uuid=resolved_uuid,
            ),
        )
    return remapped


def validate_entity_classify_batch(
        items: list[_RemappedClassifyItem],
        *,
        id_mapper: CarryOverIdMapper,
        matched_entities: dict[str, CarryOverEntity | EntityClassifyCandidate],
) -> tuple[list[ClassifiedEntityChange], list[str]]:
    del id_mapper, matched_entities

    classified: list[ClassifiedEntityChange] = []
    warnings: list[str] = []

    for item in items:
        name = item.name.strip()
        summary = item.summary.strip()
        display_name = item.name if item.name.strip() else item.name
        action = item.action

        if action not in _VALID_ACTIONS:
            warnings.append(
                f"Entity {display_name!r} rejected: invalid action {action!r}",
            )
            continue

        if not name:
            warnings.append(f"Entity {display_name!r} rejected: empty name")
            continue

        if not summary:
            warnings.append(f"Entity {name!r} rejected: empty summary")
            continue

        if len(summary) > MAX_ENTITY_SUMMARY_LENGTH:
            warnings.append(
                f"Entity {name!r} rejected: summary length {len(summary)} "
                f"exceeds {MAX_ENTITY_SUMMARY_LENGTH}",
            )
            continue

        if action == "insert":
            if item.llm_id is not None:
                warnings.append(
                    f"Entity {name!r} rejected: insert action must not include id",
                )
                continue
            classified.append(
                ClassifiedEntityChange(
                    action="insert",
                    uuid=str(uuid.uuid4()),
                    name=name,
                    summary=summary,
                    entity_type=item.entity_type,
                ),
            )
            continue

        if item.resolved_uuid is None:
            warnings.append(
                f"Entity {name!r} rejected: unresolved id {item.llm_id!r}",
            )
            continue

        classified.append(
            ClassifiedEntityChange(
                action=action,
                uuid=item.resolved_uuid,
                name=name,
                summary=summary,
                entity_type=item.entity_type,
            ),
        )

    return classified, warnings

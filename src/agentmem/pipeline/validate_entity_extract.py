from agentmem.config import MAX_ENTITY_SUMMARY_LENGTH
from agentmem.models.extraction import (
    CarryOverEntity,
    EntityExtractChange,
    EntityExtractLLMItem,
)
from agentmem.pipeline.normalize import normalize_entity_name
from agentmem.pipeline.short_id import CarryOverIdMapper
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class _RemappedEntityExtractItem:
    llm_id: str | None
    action: Literal["insert", "update", "unchanged"] | None
    name: str | None
    summary: str | None
    carry_over_uuid: str | None


def _resolve_action(
        item: EntityExtractLLMItem,
) -> Literal["insert", "update", "unchanged"] | None:
    if item.id is None and item.action is None:
        return "insert"
    if item.action == "unchanged":
        return "unchanged"
    if item.action == "update":
        return "update"
    return None


def remap_llm_ids(
        items: list[EntityExtractLLMItem],
        id_mapper: CarryOverIdMapper,
) -> list[_RemappedEntityExtractItem]:
    remapped: list[_RemappedEntityExtractItem] = []
    for item in items:
        carry_over_uuid = id_mapper.resolve_id(item.id) if item.id is not None else None
        remapped.append(
            _RemappedEntityExtractItem(
                llm_id=item.id,
                action=_resolve_action(item),
                name=item.name,
                summary=item.summary,
                carry_over_uuid=carry_over_uuid,
            ),
        )
    return remapped


def _strip_optional(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped else None


def validate_entity_extract_batch(
        items: list[_RemappedEntityExtractItem],
        *,
        id_mapper: CarryOverIdMapper,
        carry_over: list[CarryOverEntity],
) -> tuple[list[EntityExtractChange], list[str]]:
    del id_mapper, carry_over

    changes: list[EntityExtractChange] = []
    warnings: list[str] = []
    seen_uuids: set[str] = set()
    seen_insert_names: set[str] = set()

    for item in items:
        action = item.action
        if action is None:
            warnings.append("Entity rejected: invalid action")
            continue

        if action == "insert":
            if item.llm_id is not None:
                warnings.append(
                    f"Entity rejected: insert must not include id {item.llm_id!r}",
                )
                continue

            name = _strip_optional(item.name)
            summary = _strip_optional(item.summary)
            if not name:
                warnings.append("Entity rejected: empty name")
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

            normalized = normalize_entity_name(name)
            if normalized in seen_insert_names:
                warnings.append(
                    f"Entity {name!r} rejected: duplicate normalized name {name!r}",
                )
                continue
            seen_insert_names.add(normalized)
            changes.append(
                EntityExtractChange(action="insert", name=name, summary=summary),
            )
            continue

        if item.carry_over_uuid is None:
            if item.llm_id is None:
                warnings.append(
                    f"Entity rejected: orphan action without id (action {action!r})",
                )
            else:
                warnings.append(
                    f"Entity rejected: unresolved carry-over id {item.llm_id!r}",
                )
            continue

        if action == "unchanged":
            if item.name is not None:
                warnings.append(
                    f"Entity rejected: unexpected fields on unchanged "
                    f"(carry-over id {item.llm_id!r})",
                )
                continue
            if item.summary is not None:
                warnings.append(
                    f"Entity rejected: unexpected fields on unchanged "
                    f"(carry-over id {item.llm_id!r})",
                )
                continue

            uuid = item.carry_over_uuid
            if uuid in seen_uuids:
                warnings.append(
                    f"Entity rejected: duplicate carry-over id {item.llm_id!r}",
                )
                continue
            seen_uuids.add(uuid)
            changes.append(
                EntityExtractChange(action="unchanged", uuid=uuid),
            )
            continue

        name = _strip_optional(item.name)
        summary = _strip_optional(item.summary)
        if name is None and summary is None:
            warnings.append(
                f"Entity rejected: update requires name or summary "
                f"(carry-over id {item.llm_id!r})",
            )
            continue
        if summary is not None and len(summary) > MAX_ENTITY_SUMMARY_LENGTH:
            display = name or item.llm_id or "?"
            warnings.append(
                f"Entity {display!r} rejected: summary length {len(summary)} "
                f"exceeds {MAX_ENTITY_SUMMARY_LENGTH}",
            )
            continue

        uuid = item.carry_over_uuid
        if uuid in seen_uuids:
            warnings.append(
                f"Entity rejected: duplicate carry-over id {item.llm_id!r}",
            )
            continue
        seen_uuids.add(uuid)
        changes.append(
            EntityExtractChange(
                action="update",
                uuid=uuid,
                name=name,
                summary=summary,
            ),
        )

    return changes, warnings

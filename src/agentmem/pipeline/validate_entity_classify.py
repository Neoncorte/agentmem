import uuid
from collections import defaultdict
from dataclasses import dataclass

from agentmem.models.extraction import (
    CarryOverEntity,
    ClassifiedEntityChange,
    EntityClassifyCandidate,
    EntityClassifyLLMItem,
    EntityExtractChange,
)
from agentmem.pipeline.entity_rename import (
    is_rename_allowed,
    names_share_word,
)
from agentmem.pipeline.normalize import normalize_entity_name
from agentmem.pipeline.short_id import CarryOverIdMapper

_VALID_ACTIONS = frozenset({"insert", "merge"})


@dataclass(frozen=True)
class _RemappedClassifyItem:
    action: str
    name: str
    qualifier: str | None
    entity_type: str
    llm_id: str | None
    resolved_uuid: str | None


def _non_empty_stripped(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped if stripped else None


def _build_insert_qualifier_queues(
    insert_changes: list[EntityExtractChange],
) -> dict[str, list[str]]:
    queues: dict[str, list[str]] = defaultdict(list)
    for change in insert_changes:
        if change.name is None:
            continue
        normalized = normalize_entity_name(change.name)
        if not normalized:
            continue
        qualifier = (change.qualifier or "").strip()
        if qualifier:
            queues[normalized].append(qualifier)
    return queues


def _take_insert_qualifier_by_name(
    name: str,
    qualifier_queues: dict[str, list[str]],
) -> str | None:
    normalized = normalize_entity_name(name)
    if not normalized:
        return None
    queue = qualifier_queues.get(normalized)
    if not queue:
        return None
    return queue.pop(0)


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
                qualifier=item.qualifier,
                entity_type=item.entity_type,
                llm_id=item.id,
                resolved_uuid=resolved_uuid,
            ),
        )
    return remapped


def _merge_resolved_fields(
    item: _RemappedClassifyItem,
    matched: CarryOverEntity | EntityClassifyCandidate,
) -> tuple[str, str, str | None]:
    name = _non_empty_stripped(item.name) or matched.name.strip()
    qualifier = _non_empty_stripped(item.qualifier) or matched.qualifier.strip()
    entity_type = _non_empty_stripped(item.entity_type) or matched.entity_type
    return name, qualifier, entity_type


def _merge_needs_update(
    resolved_name: str,
    resolved_qualifier: str,
    resolved_entity_type: str | None,
    matched: CarryOverEntity | EntityClassifyCandidate,
) -> bool:
    if resolved_name != matched.name.strip():
        return True
    if resolved_qualifier != matched.qualifier.strip():
        return True
    if resolved_entity_type != matched.entity_type:
        return True
    return False


def validate_entity_classify_batch(
    items: list[_RemappedClassifyItem],
    *,
    insert_changes: list[EntityExtractChange],
    id_mapper: CarryOverIdMapper,
    matched_entities: dict[str, CarryOverEntity | EntityClassifyCandidate],
    candidate_uuids_by_change: list[set[str]],
    name_owners: dict[str, set[str]],
) -> tuple[list[ClassifiedEntityChange], list[str]]:
    del id_mapper
    # Items are positional, so a short response cannot be matched to its change items.
    is_aligned = len(items) == len(insert_changes) == len(candidate_uuids_by_change)
    owners = {name: set(uuids) for name, uuids in name_owners.items()}

    classified: list[ClassifiedEntityChange] = []
    warnings: list[str] = []
    insert_qualifier_queues = _build_insert_qualifier_queues(insert_changes)

    for index, item in enumerate(items):
        action = item.action
        llm_name = _non_empty_stripped(item.name)
        llm_qualifier = _non_empty_stripped(item.qualifier)
        entity_type = _non_empty_stripped(item.entity_type)
        display_name = llm_name or item.name

        if action not in _VALID_ACTIONS:
            warnings.append(
                f"Entity {display_name!r} rejected: invalid action {action!r}",
            )
            continue

        if not llm_name:
            warnings.append(f"Entity {display_name!r} rejected: empty name")
            continue

        if entity_type is None:
            warnings.append(f"Entity {llm_name!r} rejected: empty entity_type")
            continue

        if action == "insert":
            qualifier = llm_qualifier
            if qualifier is None:
                qualifier = _take_insert_qualifier_by_name(
                    llm_name,
                    insert_qualifier_queues,
                )
            if qualifier is None:
                warnings.append(
                    f"Entity {llm_name!r} rejected: empty qualifier and no matching "
                    f"insert change by name",
                )
                continue
            if item.llm_id is not None:
                warnings.append(
                    f"Entity {llm_name!r} rejected: insert action must not include id",
                )
                continue
            classified.append(
                ClassifiedEntityChange(
                    action="insert",
                    uuid=str(uuid.uuid4()),
                    name=llm_name,
                    qualifier=qualifier,
                    entity_type=entity_type,
                ),
            )
            continue

        if item.resolved_uuid is None:
            warnings.append(
                f"Entity {llm_name!r} rejected: unresolved id {item.llm_id!r}",
            )
            continue

        matched = matched_entities.get(item.resolved_uuid)
        if matched is None:
            warnings.append(
                f"Entity {llm_name!r} rejected: merge id {item.llm_id!r} "
                f"not found in matched candidates",
            )
            continue

        change = insert_changes[index] if is_aligned else None
        if (
            change is not None
            and change.name
            and item.resolved_uuid not in candidate_uuids_by_change[index]
            and not names_share_word(change.name, matched.name)
        ):
            # The id belongs to a candidate of another change item.
            qualifier = _non_empty_stripped(change.qualifier) or llm_qualifier
            if qualifier is None:
                warnings.append(
                    f"Entity {change.name!r} rejected: merge into {matched.name!r} "
                    f"is not among its candidates and it has no qualifier",
                )
                continue
            warnings.append(
                f"Entity {change.name!r} inserted: merge into {matched.name!r} "
                f"is not among its candidates",
            )
            classified.append(
                ClassifiedEntityChange(
                    action="insert",
                    uuid=str(uuid.uuid4()),
                    name=change.name.strip(),
                    qualifier=qualifier,
                    entity_type=entity_type,
                ),
            )
            continue

        resolved_name, resolved_qualifier, resolved_entity_type = _merge_resolved_fields(
            item,
            matched,
        )
        if is_rename_allowed(
            matched.uuid,
            matched.name,
            resolved_name,
            entity_type=matched.entity_type,
            name_owners=owners,
        ):
            owners.setdefault(normalize_entity_name(resolved_name), set()).add(matched.uuid)
        else:
            warnings.append(
                f"Entity rename {matched.name!r} -> {resolved_name!r} rejected: name kept",
            )
            resolved_name = matched.name.strip()

        if _merge_needs_update(
            resolved_name,
            resolved_qualifier,
            resolved_entity_type,
            matched,
        ):
            classified.append(
                ClassifiedEntityChange(
                    action="update",
                    uuid=item.resolved_uuid,
                    name=resolved_name,
                    qualifier=resolved_qualifier,
                    entity_type=resolved_entity_type,
                ),
            )
        else:
            classified.append(
                ClassifiedEntityChange(
                    action="unchanged",
                    uuid=item.resolved_uuid,
                    name=resolved_name,
                    qualifier=resolved_qualifier,
                    entity_type=resolved_entity_type,
                ),
            )

    return classified, warnings

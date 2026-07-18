from agentmem.models.extraction import (
    CarryOverEntity,
    ClassifiedEntityChange,
    EntityClassifyCandidate,
    EntityExtractChange,
)


def carry_over_hint_by_uuid(
        carry_over_hint: list[CarryOverEntity],
) -> dict[str, CarryOverEntity]:
    return {entity.uuid: entity for entity in carry_over_hint}


def resolve_extract_entities(
        changes: list[EntityExtractChange],
        carry_over_hint: list[CarryOverEntity],
) -> tuple[list[CarryOverEntity], list[ClassifiedEntityChange], list[str]]:
    hint_by_uuid = carry_over_hint_by_uuid(carry_over_hint)
    resolved: list[CarryOverEntity] = []
    persist_updates: list[ClassifiedEntityChange] = []
    warnings: list[str] = []

    for change in changes:
        if change.action == "insert":
            continue

        hint = hint_by_uuid.get(change.uuid or "")
        if hint is None:
            display_uuid = change.uuid or "?"
            warnings.append(
                f"Entity skipped: carry-over uuid {display_uuid!r} not found in hint",
            )
            continue

        if change.action == "unchanged":
            resolved.append(hint)
            continue

        merged_name = change.name if change.name is not None else hint.name
        merged_summary = change.summary if change.summary is not None else hint.summary
        resolved.append(
            CarryOverEntity(
                uuid=hint.uuid,
                name=merged_name,
                summary=merged_summary,
                entity_type=hint.entity_type,
            ),
        )
        persist_updates.append(
            ClassifiedEntityChange(
                action="update",
                uuid=hint.uuid,
                name=merged_name,
                summary=merged_summary,
                entity_type=hint.entity_type,
            ),
        )

    return resolved, persist_updates, warnings


def _classified_to_carry_over(
        item: ClassifiedEntityChange,
        matched_entities: dict[str, CarryOverEntity | EntityClassifyCandidate],
) -> CarryOverEntity:
    if item.action == "insert":
        return CarryOverEntity(
            uuid=item.uuid,
            name=item.name,
            summary=item.summary,
            entity_type=item.entity_type,
        )

    if item.action == "update":
        return CarryOverEntity(
            uuid=item.uuid,
            name=item.name,
            summary=item.summary,
            entity_type=item.entity_type,
        )

    matched = matched_entities[item.uuid]
    return CarryOverEntity(
        uuid=item.uuid,
        name=matched.name,
        summary=matched.summary,
        entity_type=matched.entity_type,
    )


def build_chunk_target_entity_set(
        resolved_extract: list[CarryOverEntity],
        classified_inserts: list[ClassifiedEntityChange],
        *,
        matched_entities: dict[str, CarryOverEntity | EntityClassifyCandidate],
) -> tuple[list[CarryOverEntity], list[str]]:
    if not resolved_extract and not classified_inserts:
        return [], []

    classified_records = [
        _classified_to_carry_over(item, matched_entities)
        for item in classified_inserts
    ]

    warnings: list[str] = []
    by_uuid = {entity.uuid: entity for entity in resolved_extract}
    for record in classified_records:
        if record.uuid in by_uuid:
            warnings.append(
                f"Target entity set: classify result overwrites extract entry "
                f"for uuid {record.uuid!r}",
            )
        by_uuid[record.uuid] = record

    ordered_uuids = [entity.uuid for entity in resolved_extract]
    for record in classified_records:
        if record.uuid not in ordered_uuids:
            ordered_uuids.append(record.uuid)

    return [by_uuid[uuid] for uuid in ordered_uuids], warnings

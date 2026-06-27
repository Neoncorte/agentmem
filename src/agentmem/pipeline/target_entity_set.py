from agentmem.models.extraction import (
    CarryOverEntity,
    ClassifiedEntityChange,
    EntityClassifyCandidate,
    EntityExtractChange,
)
from agentmem.pipeline.normalize import normalize_entity_name


def build_chunk_target_entity_set(
        prev_chunk_entities: list[CarryOverEntity],
        changes: list[EntityExtractChange],
        classified: list[ClassifiedEntityChange],
        *,
        matched_entities: dict[str, CarryOverEntity | EntityClassifyCandidate],
) -> list[CarryOverEntity]:
    if not changes:
        return list(prev_chunk_entities)

    changed_uuids = {change.uuid for change in changes if change.uuid}
    changed_new_names = {
        normalize_entity_name(change.name)
        for change in changes
        if not change.uuid
    }
    classified_uuids = {item.uuid for item in classified}
    carry_through = [
        entity
        for entity in prev_chunk_entities
        if entity.uuid not in changed_uuids
           and normalize_entity_name(entity.name) not in changed_new_names
           and entity.uuid not in classified_uuids
    ]

    classified_records: list[CarryOverEntity] = []
    for item in classified:
        if item.action == "insert":
            classified_records.append(
                CarryOverEntity(
                    uuid=item.uuid,
                    name=item.name,
                    summary=item.summary,
                    entity_type=item.entity_type,
                ),
            )
            continue

        if item.action == "update":
            classified_records.append(
                CarryOverEntity(
                    uuid=item.uuid,
                    name=item.name,
                    summary=item.summary,
                    entity_type=item.entity_type,
                ),
            )
            continue

        matched = matched_entities[item.uuid]
        classified_records.append(
            CarryOverEntity(
                uuid=item.uuid,
                name=matched.name,
                summary=matched.summary,
                entity_type=matched.entity_type,
            ),
        )

    return carry_through + classified_records

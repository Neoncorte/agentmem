from agentmem.models.extraction import (
    CarryOverEntity,
    EntitySummaryChange,
)


def apply_summary_changes_to_target_entities(
        target_entities: list[CarryOverEntity],
        changes: list[EntitySummaryChange],
) -> list[CarryOverEntity]:
    changes_by_uuid = {change.uuid: change for change in changes}
    updated: list[CarryOverEntity] = []
    for entity in target_entities:
        change = changes_by_uuid.get(entity.uuid)
        if change is None or change.action == "unchanged":
            updated.append(entity)
            continue
        if change.action == "update" and change.summary is not None:
            updated.append(entity.model_copy(update={"summary": change.summary}))
            continue
        updated.append(entity)
    return updated

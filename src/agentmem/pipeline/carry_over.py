from agentmem.models.extraction import (
    CarryOverEntity,
    EntityExtractChange,
)
from agentmem.pipeline.normalize import normalize_entity_name


def build_next_carry_over(
        prev: list[CarryOverEntity],
        changes: list[EntityExtractChange],
        persisted_entities: list[CarryOverEntity],
) -> list[CarryOverEntity]:
    changed_uuids = {change.uuid for change in changes if change.uuid}
    changed_new_names = {
        normalize_entity_name(change.name)
        for change in changes
        if not change.uuid
    }
    unchanged = [
        entity
        for entity in prev
        if entity.uuid not in changed_uuids
           and normalize_entity_name(entity.name) not in changed_new_names
    ]
    return unchanged + persisted_entities

import json

from agentmem.models.extraction import CarryOverEntity
from agentmem.pipeline.short_id import CarryOverIdMapper


def format_entity_list_section(
        title: str,
        entities: list[CarryOverEntity],
        id_mapper: CarryOverIdMapper,
        *,
        include_entity_type: bool = False,
) -> str:
    if not entities:
        return ""
    payload: list[dict[str, str]] = []
    for entity in entities:
        item: dict[str, str] = {
            "id": id_mapper.to_prompt_id(entity.uuid),
            "name": entity.name,
            "qualifier": entity.qualifier,
        }
        if include_entity_type and entity.entity_type is not None:
            item["entity_type"] = entity.entity_type
        payload.append(item)
    return f"{title}\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n\n"

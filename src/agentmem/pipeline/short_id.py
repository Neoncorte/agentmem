from agentmem.models.extraction import (
    CarryOverEntity,
    CarryOverFact,
    EntityClassifyCandidate,
    EntityExtractChange,
    FactClassifyCandidate,
    FactExtractChange,
)
from dataclasses import dataclass


def sequential_prompt_id(index: int) -> str:
    return f"e{index}"


@dataclass(frozen=True)
class CarryOverIdMapper:
    id_to_uuid: dict[str, str]
    uuid_to_id: dict[str, str]

    def to_prompt_id(self, uuid: str) -> str:
        return self.uuid_to_id[uuid]

    def resolve_id(self, prompt_id: str) -> str | None:
        return self.id_to_uuid.get(prompt_id)


def _build_sequential_id_mapper(uuids: list[str]) -> CarryOverIdMapper:
    id_to_uuid: dict[str, str] = {}
    uuid_to_id: dict[str, str] = {}
    next_index = 1
    for uuid in uuids:
        if uuid in uuid_to_id:
            continue
        prompt_id = sequential_prompt_id(next_index)
        next_index += 1
        id_to_uuid[prompt_id] = uuid
        uuid_to_id[uuid] = prompt_id
    return CarryOverIdMapper(id_to_uuid=id_to_uuid, uuid_to_id=uuid_to_id)


def build_carry_over_id_mapper(
        entities: list[CarryOverEntity],
) -> CarryOverIdMapper:
    return _build_sequential_id_mapper([entity.uuid for entity in entities])


def build_entity_id_mapper(
        target_entities: list[CarryOverEntity],
) -> CarryOverIdMapper:
    return build_carry_over_id_mapper(target_entities)


def build_fact_carry_over_id_mapper(
        facts: list[CarryOverFact],
) -> CarryOverIdMapper:
    return _build_sequential_id_mapper([fact.uuid for fact in facts])


def build_classify_id_mapper(
        candidates: list[EntityClassifyCandidate],
        changes: list[EntityExtractChange],
) -> CarryOverIdMapper:
    uuids: list[str] = [candidate.uuid for candidate in candidates]
    for change in changes:
        if change.uuid is not None:
            uuids.append(change.uuid)
    return _build_sequential_id_mapper(uuids)


def build_fact_classify_id_mapper(
        candidates: list[FactClassifyCandidate],
        carry_over: list[CarryOverFact],
        changes: list[FactExtractChange],
) -> CarryOverIdMapper:
    uuids: list[str] = [candidate.uuid for candidate in candidates]
    uuids.extend(fact.uuid for fact in carry_over)
    for change in changes:
        if change.uuid is not None:
            uuids.append(change.uuid)
    return _build_sequential_id_mapper(uuids)

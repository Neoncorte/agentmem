from agentmem.models.errors import AgentMemValidationError
from agentmem.models.extraction import (
    CarryOverEntity,
    EntityClassifyCandidate,
    EntityExtractChange,
)
from dataclasses import dataclass


def prompt_id_from_uuid(uuid: str) -> str:
    return uuid.split("-", 1)[0]


@dataclass(frozen=True)
class CarryOverIdMapper:
    id_to_uuid: dict[str, str]
    uuid_to_id: dict[str, str]

    def to_prompt_id(self, uuid: str) -> str:
        return self.uuid_to_id[uuid]

    def resolve_id(self, prompt_id: str) -> str | None:
        return self.id_to_uuid.get(prompt_id)


def build_carry_over_id_mapper(
        entities: list[CarryOverEntity],
) -> CarryOverIdMapper:
    id_to_uuid: dict[str, str] = {}
    uuid_to_id: dict[str, str] = {}
    for entity in entities:
        prompt_id = prompt_id_from_uuid(entity.uuid)
        existing = id_to_uuid.get(prompt_id)
        if existing is not None and existing != entity.uuid:
            raise AgentMemValidationError(
                f"Carry-over id collision for prompt id {prompt_id!r}: "
                f"{existing!r} and {entity.uuid!r}",
            )
        id_to_uuid[prompt_id] = entity.uuid
        uuid_to_id[entity.uuid] = prompt_id
    return CarryOverIdMapper(id_to_uuid=id_to_uuid, uuid_to_id=uuid_to_id)


def build_classify_id_mapper(
        candidates: list[EntityClassifyCandidate],
        carry_over: list[CarryOverEntity],
        changes: list[EntityExtractChange],
) -> CarryOverIdMapper:
    id_to_uuid: dict[str, str] = {}
    uuid_to_id: dict[str, str] = {}

    def _register(uuid: str) -> None:
        prompt_id = prompt_id_from_uuid(uuid)
        existing = id_to_uuid.get(prompt_id)
        if existing is not None and existing != uuid:
            raise AgentMemValidationError(
                f"Classify id collision for prompt id {prompt_id!r}: "
                f"{existing!r} and {uuid!r}",
            )
        id_to_uuid[prompt_id] = uuid
        uuid_to_id[uuid] = prompt_id

    for candidate in candidates:
        _register(candidate.uuid)
    for entity in carry_over:
        _register(entity.uuid)
    for change in changes:
        if change.uuid is not None:
            _register(change.uuid)

    return CarryOverIdMapper(id_to_uuid=id_to_uuid, uuid_to_id=uuid_to_id)

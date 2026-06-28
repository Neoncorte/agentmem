from agentmem.config import MIN_FACT_LENGTH
from agentmem.models.extraction import (
    CarryOverEntity,
    FactExtractChange,
    FactExtractLLMItem,
)
from agentmem.pipeline.normalize import normalize_entity_name
from agentmem.pipeline.short_id import CarryOverIdMapper
from dataclasses import dataclass


@dataclass(frozen=True)
class _RemappedFactExtractItem:
    fact: str
    source_ref: str
    target_ref: str
    llm_id: str | None
    carry_over_uuid: str | None
    source_uuid: str | None
    target_uuid: str | None


def resolve_entity_endpoint(
        ref: str,
        *,
        entity_id_mapper: CarryOverIdMapper,
        target_entities: list[CarryOverEntity],
) -> str | None:
    stripped = ref.strip()
    resolved = entity_id_mapper.resolve_id(stripped)
    if resolved is not None:
        return resolved

    normalized = normalize_entity_name(stripped)
    matches = [
        entity
        for entity in target_entities
        if normalize_entity_name(entity.name) == normalized
    ]
    if len(matches) == 1:
        return matches[0].uuid
    return None


def remap_fact_llm_ids(
        items: list[FactExtractLLMItem],
        *,
        fact_id_mapper: CarryOverIdMapper,
        entity_id_mapper: CarryOverIdMapper,
        target_entities: list[CarryOverEntity],
) -> list[_RemappedFactExtractItem]:
    remapped: list[_RemappedFactExtractItem] = []
    for item in items:
        carry_over_uuid = (
            fact_id_mapper.resolve_id(item.id)
            if item.id is not None
            else None
        )
        remapped.append(
            _RemappedFactExtractItem(
                fact=item.fact,
                source_ref=item.source,
                target_ref=item.target,
                llm_id=item.id,
                carry_over_uuid=carry_over_uuid,
                source_uuid=resolve_entity_endpoint(
                    item.source,
                    entity_id_mapper=entity_id_mapper,
                    target_entities=target_entities,
                ),
                target_uuid=resolve_entity_endpoint(
                    item.target,
                    entity_id_mapper=entity_id_mapper,
                    target_entities=target_entities,
                ),
            ),
        )
    return remapped


def validate_fact_extract_batch(
        items: list[_RemappedFactExtractItem],
) -> tuple[list[FactExtractChange], list[str]]:
    changes: list[FactExtractChange] = []
    warnings: list[str] = []
    seen_keys: set[tuple[str, str, str]] = set()

    for item in items:
        fact_text = item.fact.strip()
        display_fact = item.fact if item.fact.strip() else item.fact

        if not fact_text:
            warnings.append(f"Fact rejected: empty fact text ({display_fact!r})")
            continue

        if len(fact_text) < MIN_FACT_LENGTH:
            warnings.append(
                f"Fact rejected: fact text too short (min {MIN_FACT_LENGTH} chars): "
                f"{display_fact!r}",
            )
            continue

        if item.llm_id is not None and item.carry_over_uuid is None:
            warnings.append(
                f"Fact rejected: unresolved carry-over fact id {item.llm_id!r}",
            )
            continue

        if item.source_uuid is None:
            warnings.append(
                f"Fact rejected: unresolved source {item.source_ref!r} "
                f"for fact {display_fact!r}",
            )
            continue

        if item.target_uuid is None:
            warnings.append(
                f"Fact rejected: unresolved target {item.target_ref!r} "
                f"for fact {display_fact!r}",
            )
            continue

        duplicate_key = (
            item.source_uuid,
            item.target_uuid,
            normalize_entity_name(fact_text),
        )
        if duplicate_key in seen_keys:
            warnings.append(
                f"Fact rejected: duplicate fact in batch for {display_fact!r}",
            )
            continue

        seen_keys.add(duplicate_key)
        changes.append(
            FactExtractChange(
                fact=fact_text,
                source_uuid=item.source_uuid,
                target_uuid=item.target_uuid,
                uuid=item.carry_over_uuid,
            ),
        )

    return changes, warnings

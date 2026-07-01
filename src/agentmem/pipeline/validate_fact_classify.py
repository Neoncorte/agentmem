import uuid

from agentmem.config import MIN_FACT_LENGTH
from agentmem.models.extraction import (
    CarryOverFact,
    ClassifiedFactChange,
    FactClassifyCandidate,
    FactClassifyLLMItem,
    FactExtractChange,
)
from agentmem.pipeline.normalize import compute_fact_hash
from agentmem.pipeline.short_id import CarryOverIdMapper
from agentmem.pipeline.validate import (
    endpoints_in_same_group,
    is_screaming_snake_case,
)
from dataclasses import dataclass

_VALID_ACTIONS = frozenset({"insert", "update", "unchanged"})


@dataclass(frozen=True)
class _RemappedFactClassifyItem:
    action: str
    fact: str
    predicate: str
    llm_id: str | None
    resolved_uuid: str | None


def remap_classify_llm_ids(
        items: list[FactClassifyLLMItem],
        id_mapper: CarryOverIdMapper,
) -> list[_RemappedFactClassifyItem]:
    remapped: list[_RemappedFactClassifyItem] = []
    for item in items:
        resolved_uuid = id_mapper.resolve_id(item.id) if item.id is not None else None
        remapped.append(
            _RemappedFactClassifyItem(
                action=item.action,
                fact=item.fact,
                predicate=item.predicate,
                llm_id=item.id,
                resolved_uuid=resolved_uuid,
            ),
        )
    return remapped


def validate_fact_classify_batch(
        items: list[_RemappedFactClassifyItem],
        *,
        changes: list[FactExtractChange],
        id_mapper: CarryOverIdMapper,
        matched_facts: dict[str, CarryOverFact | FactClassifyCandidate],
        known_hashes_in_group: dict[tuple[str, str, str], str],
        target_entity_uuids: set[str],
) -> tuple[list[ClassifiedFactChange], list[str]]:
    del id_mapper

    classified: list[ClassifiedFactChange] = []
    warnings: list[str] = []
    seen_hashes: set[tuple[str, str, str]] = set()

    for item, change in zip(items, changes):
        fact_text = item.fact.strip()
        display_fact = item.fact if item.fact.strip() else item.fact
        action = item.action
        predicate = item.predicate.strip().upper()

        if action not in _VALID_ACTIONS:
            warnings.append(
                f"Fact {display_fact!r} rejected: invalid action {action!r}",
            )
            continue

        if not fact_text:
            warnings.append(f"Fact {display_fact!r} rejected: empty fact text")
            continue

        if len(fact_text) < MIN_FACT_LENGTH:
            warnings.append(
                f"Fact {display_fact!r} rejected: fact text too short "
                f"(min {MIN_FACT_LENGTH} chars)",
            )
            continue

        if not is_screaming_snake_case(predicate):
            warnings.append(
                f"Fact {display_fact!r} rejected: invalid predicate {item.predicate!r}",
            )
            continue

        if change.source_uuid not in target_entity_uuids:
            warnings.append(
                f"Fact {display_fact!r} rejected: invalid source endpoint "
                f"{change.source_uuid!r}",
            )
            continue

        if change.target_uuid not in target_entity_uuids:
            warnings.append(
                f"Fact {display_fact!r} rejected: invalid target endpoint "
                f"{change.target_uuid!r}",
            )
            continue

        if action == "insert":
            if item.llm_id is not None:
                warnings.append(
                    f"Fact {display_fact!r} rejected: insert action must not include id",
                )
                continue
            fact_hash = compute_fact_hash(fact_text)
            duplicate_key = (change.source_uuid, change.target_uuid, fact_hash)
            inverted_key = (change.target_uuid, change.source_uuid, fact_hash)
            if (
                    duplicate_key in known_hashes_in_group
                    or inverted_key in known_hashes_in_group
            ):
                warnings.append(
                    f"Fact {display_fact!r} rejected: duplicate fact hash in "
                    f"({change.source_uuid!r}, {change.target_uuid!r}) group",
                )
                continue
            if duplicate_key in seen_hashes or inverted_key in seen_hashes:
                warnings.append(
                    f"Fact {display_fact!r} rejected: duplicate insert in batch for "
                    f"({change.source_uuid!r}, {change.target_uuid!r}) group",
                )
                continue
            seen_hashes.add(duplicate_key)
            if change.source_uuid != change.target_uuid:
                seen_hashes.add(inverted_key)
            classified.append(
                ClassifiedFactChange(
                    action="insert",
                    uuid=str(uuid.uuid4()),
                    fact=fact_text,
                    predicate=predicate,
                    source_uuid=change.source_uuid,
                    target_uuid=change.target_uuid,
                ),
            )
            continue

        if item.resolved_uuid is None:
            warnings.append(
                f"Fact {display_fact!r} rejected: unresolved id {item.llm_id!r}",
            )
            continue

        matched = matched_facts.get(item.resolved_uuid)
        if matched is None:
            warnings.append(
                f"Fact {display_fact!r} rejected: unresolved id {item.llm_id!r}",
            )
            continue

        if not endpoints_in_same_group(
                matched.source_uuid,
                matched.target_uuid,
                change.source_uuid,
                change.target_uuid,
        ):
            warnings.append(
                f"Fact {display_fact!r} rejected: id {item.llm_id!r} "
                f"does not match change endpoints",
            )
            continue

        classified.append(
            ClassifiedFactChange(
                action=action,
                uuid=item.resolved_uuid,
                fact=fact_text,
                predicate=predicate,
                source_uuid=change.source_uuid,
                target_uuid=change.target_uuid,
            ),
        )

    return classified, warnings

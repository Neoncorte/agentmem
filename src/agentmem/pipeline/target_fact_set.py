from agentmem.models.extraction import (
    CarryOverFact,
    ClassifiedFactChange,
    FactClassifyCandidate,
    FactExtractChange,
)


def build_chunk_target_fact_set(
        prev_chunk_facts: list[CarryOverFact],
        changes: list[FactExtractChange],
        classified: list[ClassifiedFactChange],
        *,
        matched_facts: dict[str, CarryOverFact | FactClassifyCandidate],
) -> list[CarryOverFact]:
    if not changes:
        return list(prev_chunk_facts)

    changed_uuids = {change.uuid for change in changes if change.uuid}
    classified_uuids = {item.uuid for item in classified}
    carry_through = [
        fact
        for fact in prev_chunk_facts
        if fact.uuid not in changed_uuids
           and fact.uuid not in classified_uuids
    ]

    classified_records: list[CarryOverFact] = []
    for item in classified:
        if item.action == "insert":
            classified_records.append(
                CarryOverFact(
                    uuid=item.uuid,
                    fact=item.fact,
                    predicate=item.predicate,
                    source_uuid=item.source_uuid,
                    target_uuid=item.target_uuid,
                ),
            )
            continue

        if item.action == "update":
            classified_records.append(
                CarryOverFact(
                    uuid=item.uuid,
                    fact=item.fact,
                    predicate=item.predicate,
                    source_uuid=item.source_uuid,
                    target_uuid=item.target_uuid,
                ),
            )
            continue

        matched = matched_facts[item.uuid]
        classified_records.append(
            CarryOverFact(
                uuid=item.uuid,
                fact=matched.fact,
                predicate=matched.predicate,
                source_uuid=matched.source_uuid,
                target_uuid=matched.target_uuid,
            ),
        )

    return carry_through + classified_records

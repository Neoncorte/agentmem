from agentmem.models.extraction import (
    CarryOverEntity,
    ClassifiedEntityChange,
    EntityClassifyCandidate,
    EntityExtractChange,
)
from agentmem.pipeline.target_entity_set import build_chunk_target_entity_set


def _carry_over(
        uuid: str,
        name: str,
        summary: str = "Summary.",
        entity_type: str | None = None,
) -> CarryOverEntity:
    return CarryOverEntity(
        uuid=uuid,
        name=name,
        summary=summary,
        entity_type=entity_type,
    )


def test_empty_changes_returns_prev_chunk_entities():
    prev = [_carry_over("00000001-0000-4000-8000-000000000001", "Acme Corp")]
    result = build_chunk_target_entity_set(prev, [], [], matched_entities={})
    assert result == prev


def test_carry_through_plus_insert():
    prev = [_carry_over("00000001-0000-4000-8000-000000000001", "Acme Corp")]
    changes = [EntityExtractChange(name="New Entity", summary="New summary.")]
    classified = [
        ClassifiedEntityChange(
            action="insert",
            uuid="00000002-0000-4000-8000-000000000002",
            name="New Entity",
            summary="New summary.",
            entity_type="organization",
        ),
    ]
    result = build_chunk_target_entity_set(prev, changes, classified, matched_entities={})
    assert len(result) == 2
    assert result[0].uuid == prev[0].uuid
    assert result[1].uuid == classified[0].uuid
    assert result[1].entity_type == "organization"


def test_update_patches_classified_entity():
    entity_uuid = "00000001-0000-4000-8000-000000000001"
    prev = [_carry_over(entity_uuid, "Acme Corp", "Old summary.")]
    changes = [
        EntityExtractChange(
            name="Acme Corp",
            summary="Updated summary.",
            uuid=entity_uuid,
        ),
    ]
    classified = [
        ClassifiedEntityChange(
            action="update",
            uuid=entity_uuid,
            name="Acme Corp",
            summary="Updated summary.",
            entity_type="company",
        ),
    ]
    result = build_chunk_target_entity_set(prev, changes, classified, matched_entities={})
    assert len(result) == 1
    assert result[0].summary == "Updated summary."
    assert result[0].entity_type == "company"


def test_unchanged_uses_matched_entity_fields():
    entity_uuid = "00000001-0000-4000-8000-000000000001"
    matched = EntityClassifyCandidate(
        uuid=entity_uuid,
        name="Acme Corp",
        summary="Graph summary.",
        entity_type="company",
    )
    changes = [EntityExtractChange(name="Acme Corp", summary="Extract summary.")]
    classified = [
        ClassifiedEntityChange(
            action="unchanged",
            uuid=entity_uuid,
            name="Acme Corp",
            summary="Extract summary.",
            entity_type="company",
        ),
    ]
    result = build_chunk_target_entity_set(
        [],
        changes,
        classified,
        matched_entities={entity_uuid: matched},
    )
    assert len(result) == 1
    assert result[0].summary == "Graph summary."
    assert result[0].entity_type == "company"


def test_uuid_less_rename_update_does_not_duplicate_carry_through():
    entity_uuid = "00000001-0000-4000-8000-000000000001"
    prev = [_carry_over(entity_uuid, "Acme Corp", "Old summary.")]
    changes = [
        EntityExtractChange(
            name="ACME Corporation",
            summary="Updated summary.",
        ),
    ]
    classified = [
        ClassifiedEntityChange(
            action="update",
            uuid=entity_uuid,
            name="ACME Corporation",
            summary="Updated summary.",
            entity_type="company",
        ),
    ]
    result = build_chunk_target_entity_set(prev, changes, classified, matched_entities={})
    assert len(result) == 1
    assert result[0].uuid == entity_uuid
    assert result[0].name == "ACME Corporation"
    assert result[0].summary == "Updated summary."


def test_all_rejected_classify_returns_carry_through_only():
    entity_a = "00000001-0000-4000-8000-000000000001"
    entity_b = "00000002-0000-4000-8000-000000000002"
    prev = [
        _carry_over(entity_a, "Acme Corp"),
        _carry_over(entity_b, "Other Entity"),
    ]
    changes = [EntityExtractChange(name="New Entity", summary="New summary.")]
    result = build_chunk_target_entity_set(prev, changes, [], matched_entities={})
    assert result == prev

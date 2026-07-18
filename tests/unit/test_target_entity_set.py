from agentmem.models.extraction import (
    CarryOverEntity,
    ClassifiedEntityChange,
    EntityClassifyCandidate,
)
from agentmem.pipeline.target_entity_set import build_chunk_target_entity_set


def _carry_over(
        uuid: str,
        name: str,
        qualifier: str = "Qualifier.",
        summary: str = "Summary.",
        entity_type: str | None = None,
) -> CarryOverEntity:
    return CarryOverEntity(
        uuid=uuid,
        name=name,
        qualifier=qualifier,
        summary=summary,
        entity_type=entity_type,
    )


def test_empty_returns_empty_list():
    target_entities, warnings = build_chunk_target_entity_set([], [], matched_entities={})
    assert target_entities == []
    assert warnings == []


def test_resolved_extract_plus_classified_insert():
    resolved = [_carry_over("00000001-0000-4000-8000-000000000001", "Acme Corp")]
    classified = [
        ClassifiedEntityChange(
            action="insert",
            uuid="00000002-0000-4000-8000-000000000002",
            name="European Expansion",
            qualifier="European business domain.",
            entity_type="organization",
        ),
    ]
    target_entities, warnings = build_chunk_target_entity_set(
        resolved,
        classified,
        matched_entities={},
    )
    assert warnings == []
    assert len(target_entities) == 2
    assert target_entities[0].uuid == resolved[0].uuid
    assert target_entities[1].uuid == classified[0].uuid
    assert target_entities[1].entity_type == "organization"


def test_chunk_scoped_union_drops_unmentioned_prev_entities():
    """Only resolved_extract + classified_inserts; no document-level carry-through."""
    resolved = [_carry_over("00000001-0000-4000-8000-000000000001", "Acme Corp")]
    classified = [
        ClassifiedEntityChange(
            action="insert",
            uuid="00000003-0000-4000-8000-000000000003",
            name="European Expansion",
            qualifier="New domain.",
            entity_type="organization",
        ),
    ]
    target_entities, _ = build_chunk_target_entity_set(
        resolved,
        classified,
        matched_entities={},
    )
    names = {entity.name for entity in target_entities}
    assert names == {"Acme Corp", "European Expansion"}
    assert "North America Operations" not in names


def test_classified_unchanged_uses_matched_entity_fields():
    entity_uuid = "00000001-0000-4000-8000-000000000001"
    matched = EntityClassifyCandidate(
        uuid=entity_uuid,
        name="Acme Corp",
        qualifier="Graph qualifier.",
        summary="Graph summary.",
        entity_type="company",
    )
    classified = [
        ClassifiedEntityChange(
            action="unchanged",
            uuid=entity_uuid,
            name="Acme Corp",
            qualifier="Extract qualifier.",
            entity_type="company",
        ),
    ]
    target_entities, warnings = build_chunk_target_entity_set(
        [],
        classified,
        matched_entities={entity_uuid: matched},
    )
    assert warnings == []
    assert len(target_entities) == 1
    assert target_entities[0].qualifier == "Graph qualifier."
    assert target_entities[0].summary == "Graph summary."
    assert target_entities[0].entity_type == "company"


def test_classified_unchanged_missing_matched_skips_with_warning():
    entity_uuid = "00000001-0000-4000-8000-000000000001"
    classified = [
        ClassifiedEntityChange(
            action="unchanged",
            uuid=entity_uuid,
            name="Acme Corp",
            qualifier="Extract qualifier.",
            entity_type="company",
        ),
    ]
    target_entities, warnings = build_chunk_target_entity_set(
        [],
        classified,
        matched_entities={},
    )
    assert target_entities == []
    assert len(warnings) == 1
    assert entity_uuid in warnings[0]
    assert "unchanged skipped" in warnings[0]


def test_classify_overwrite_emits_warning():
    entity_uuid = "00000001-0000-4000-8000-000000000001"
    resolved = [
        CarryOverEntity(
            uuid=entity_uuid,
            name="Acme Corp",
            qualifier="Extract qualifier.",
            summary="Extract summary.",
        ),
    ]
    classified = [
        ClassifiedEntityChange(
            action="update",
            uuid=entity_uuid,
            name="Acme Corp",
            qualifier="Classify qualifier.",
            entity_type="company",
        ),
    ]
    target_entities, warnings = build_chunk_target_entity_set(
        resolved,
        classified,
        matched_entities={},
    )
    assert len(target_entities) == 1
    assert target_entities[0].qualifier == "Classify qualifier."
    assert target_entities[0].summary == "Extract summary."
    assert len(warnings) == 1
    assert entity_uuid in warnings[0]
    assert "overwrites extract entry" in warnings[0]


def test_classified_update_missing_matched_and_resolved_skips_with_warning():
    entity_uuid = "00000001-0000-4000-8000-000000000001"
    classified = [
        ClassifiedEntityChange(
            action="update",
            uuid=entity_uuid,
            name="Acme Corp",
            qualifier="Classify qualifier.",
            entity_type="company",
        ),
    ]
    target_entities, warnings = build_chunk_target_entity_set(
        [],
        classified,
        matched_entities={},
    )
    assert target_entities == []
    assert len(warnings) == 1
    assert entity_uuid in warnings[0]
    assert "update skipped" in warnings[0]

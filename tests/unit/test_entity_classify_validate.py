from agentmem.models.extraction import (
    CarryOverEntity,
    EntityClassifyCandidate,
    EntityClassifyLLMItem,
    EntityExtractChange,
)
from agentmem.pipeline.short_id import build_classify_id_mapper
from agentmem.pipeline.validate_entity_classify import (
    remap_classify_llm_ids,
    validate_entity_classify_batch,
)


def _validate(
        items: list[EntityClassifyLLMItem],
        *,
        carry_over: list[CarryOverEntity] | None = None,
        candidates: list[EntityClassifyCandidate] | None = None,
        changes: list[EntityExtractChange] | None = None,
):
    carry_over = carry_over or []
    candidates = list(candidates or [])
    changes = changes or []
    id_mapper = build_classify_id_mapper(candidates, changes)
    matched: dict[str, CarryOverEntity | EntityClassifyCandidate] = {}
    for entity in carry_over:
        matched[entity.uuid] = entity
    for candidate in candidates:
        matched[candidate.uuid] = candidate
    remapped = remap_classify_llm_ids(items, id_mapper)
    return validate_entity_classify_batch(
        remapped,
        id_mapper=id_mapper,
        matched_entities=matched,
    )


def test_accepts_insert_without_id():
    classified, warnings = _validate([
        EntityClassifyLLMItem(
            action="insert",
            id=None,
            name="New Entity",
            qualifier="Summary.",
            entity_type="organization",
        ),
    ])
    assert not warnings
    assert len(classified) == 1
    assert classified[0].action == "insert"
    assert classified[0].entity_type == "organization"


def test_rejects_insert_with_id():
    classified, warnings = _validate([
        EntityClassifyLLMItem(
            action="insert",
            id="00000001",
            name="New Entity",
            qualifier="Summary.",
            entity_type=None,
        ),
    ])
    assert not classified
    assert any("insert action must not include id" in warning for warning in warnings)


def test_null_string_id_treated_as_insert():
    classified, warnings = _validate([
        EntityClassifyLLMItem(
            action="insert",
            id="null",
            name="New Entity",
            qualifier="Summary.",
            entity_type="null",
        ),
    ])
    assert not warnings
    assert len(classified) == 1
    assert classified[0].action == "insert"
    assert classified[0].entity_type is None


def test_rejects_orphan_id():
    classified, warnings = _validate([
        EntityClassifyLLMItem(
            action="update",
            id="deadbeef",
            name="Acme Corp",
            qualifier="Summary.",
            entity_type=None,
        ),
    ])
    assert not classified
    assert any("unresolved id" in warning for warning in warnings)


def test_accepts_update_with_resolved_id():
    entity_uuid = "00000001-0000-4000-8000-000000000001"
    candidates = [
        EntityClassifyCandidate(
            uuid=entity_uuid,
            name="Acme Corp",
            qualifier="Old.",
            summary="In-memory summary.",
        ),
    ]
    classified, warnings = _validate(
        [
            EntityClassifyLLMItem(
                action="update",
                id="00000001",
                name="Acme Corp",
                qualifier="Updated.",
                entity_type="company",
            ),
        ],
        candidates=candidates,
    )
    assert not warnings
    assert len(classified) == 1
    assert classified[0].uuid == entity_uuid
    assert classified[0].action == "update"


def test_rejects_empty_name():
    classified, warnings = _validate([
        EntityClassifyLLMItem(
            action="insert",
            id=None,
            name="  ",
            qualifier="Summary.",
            entity_type=None,
        ),
    ])
    assert not classified
    assert any("empty name" in warning for warning in warnings)


def test_rejects_invalid_action():
    classified, warnings = _validate([
        EntityClassifyLLMItem.model_construct(
            action="merge",
            id=None,
            name="Acme Corp",
            qualifier="Summary.",
            entity_type=None,
        ),
    ])
    assert not classified
    assert any("invalid action" in warning for warning in warnings)


def test_accepts_unchanged_with_resolved_id():
    entity_uuid = "00000001-0000-4000-8000-000000000001"
    candidates = [
        EntityClassifyCandidate(
            uuid=entity_uuid,
            name="Acme Corp",
            qualifier="Graph qualifier.",
            summary="Graph summary.",
        ),
    ]
    classified, warnings = _validate(
        [
            EntityClassifyLLMItem(
                action="unchanged",
                id="00000001",
                name="Acme Corp",
                qualifier="Extract qualifier.",
                entity_type="company",
            ),
        ],
        candidates=candidates,
    )
    assert not warnings
    assert len(classified) == 1
    assert classified[0].uuid == entity_uuid
    assert classified[0].action == "unchanged"


def test_rejects_empty_qualifier():
    classified, warnings = _validate([
        EntityClassifyLLMItem(
            action="insert",
            id=None,
            name="Acme Corp",
            qualifier="   ",
            entity_type=None,
        ),
    ])
    assert not classified
    assert any("empty qualifier" in warning for warning in warnings)

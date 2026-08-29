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
        insert_changes=changes,
        id_mapper=id_mapper,
        matched_entities=matched,
    )


def test_accepts_insert_without_id():
    classified, warnings = _validate(
        [
            EntityClassifyLLMItem(
                action="insert",
                id=None,
                name="New Entity",
                qualifier="Summary.",
                entity_type="organization",
            ),
        ],
        changes=[
            EntityExtractChange(action="insert", name="New Entity", qualifier="Summary."),
        ],
    )
    assert not warnings
    assert len(classified) == 1
    assert classified[0].action == "insert"
    assert classified[0].entity_type == "organization"


def test_insert_empty_qualifier_filled_from_change_by_name():
    classified, warnings = _validate(
        [
            EntityClassifyLLMItem(
                action="insert",
                id=None,
                name="New Entity",
                qualifier=None,
                entity_type="organization",
            ),
        ],
        changes=[
            EntityExtractChange(action="insert", name="New Entity", qualifier="From change."),
        ],
    )
    assert not warnings
    assert classified[0].qualifier == "From change."


def test_rejects_insert_with_id():
    classified, warnings = _validate(
        [
            EntityClassifyLLMItem(
                action="insert",
                id="00000001",
                name="New Entity",
                qualifier="Summary.",
                entity_type="Company",
            ),
        ]
    )
    assert not classified
    assert any("insert action must not include id" in warning for warning in warnings)


def test_rejects_insert_without_entity_type():
    classified, warnings = _validate(
        [
            EntityClassifyLLMItem.model_construct(
                action="insert",
                id=None,
                name="New Entity",
                qualifier="Summary.",
                entity_type="  ",
            ),
        ]
    )
    assert not classified
    assert any("empty entity_type" in warning for warning in warnings)


def test_rejects_orphan_merge_id():
    classified, warnings = _validate(
        [
            EntityClassifyLLMItem(
                action="merge",
                id="deadbeef",
                name="Acme Corp",
                qualifier=None,
                entity_type="Company",
            ),
        ]
    )
    assert not classified
    assert any("unresolved id" in warning for warning in warnings)


def test_merge_with_field_changes_resolves_to_update():
    entity_uuid = "00000001-0000-4000-8000-000000000001"
    candidates = [
        EntityClassifyCandidate(
            uuid=entity_uuid,
            name="Acme Corp",
            qualifier="Old.",
            summary="In-memory summary.",
            entity_type="company",
        ),
    ]
    classified, warnings = _validate(
        [
            EntityClassifyLLMItem(
                action="merge",
                id="e1",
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
    assert classified[0].qualifier == "Updated."


def test_rejects_empty_name():
    classified, warnings = _validate(
        [
            EntityClassifyLLMItem(
                action="insert",
                id=None,
                name="  ",
                qualifier="Summary.",
                entity_type="Company",
            ),
        ]
    )
    assert not classified
    assert any("empty name" in warning for warning in warnings)


def test_rejects_invalid_action():
    classified, warnings = _validate(
        [
            EntityClassifyLLMItem.model_construct(
                action="update",
                id=None,
                name="Acme Corp",
                qualifier="Summary.",
                entity_type="Company",
            ),
        ]
    )
    assert not classified
    assert any("invalid action" in warning for warning in warnings)


def test_merge_with_matching_fields_resolves_to_unchanged():
    entity_uuid = "00000001-0000-4000-8000-000000000001"
    candidates = [
        EntityClassifyCandidate(
            uuid=entity_uuid,
            name="Acme Corp",
            qualifier="Graph qualifier.",
            summary="Graph summary.",
            entity_type="company",
        ),
    ]
    classified, warnings = _validate(
        [
            EntityClassifyLLMItem(
                action="merge",
                id="e1",
                name="Acme Corp",
                qualifier=None,
                entity_type="company",
            ),
        ],
        candidates=candidates,
    )
    assert not warnings
    assert len(classified) == 1
    assert classified[0].uuid == entity_uuid
    assert classified[0].action == "unchanged"
    assert classified[0].qualifier == "Graph qualifier."


def test_merge_assigns_entity_type_when_candidate_has_none_resolves_to_update():
    entity_uuid = "00000001-0000-4000-8000-000000000001"
    candidates = [
        EntityClassifyCandidate(
            uuid=entity_uuid,
            name="Acme Corp",
            qualifier="Graph qualifier.",
            summary="Graph summary.",
            entity_type=None,
        ),
    ]
    classified, warnings = _validate(
        [
            EntityClassifyLLMItem(
                action="merge",
                id="e1",
                name="Acme Corp",
                qualifier=None,
                entity_type="company",
            ),
        ],
        candidates=candidates,
    )
    assert not warnings
    assert classified[0].action == "update"
    assert classified[0].entity_type == "company"


def test_rejects_insert_without_matching_change_for_qualifier():
    classified, warnings = _validate(
        [
            EntityClassifyLLMItem(
                action="insert",
                id=None,
                name="Unknown Entity",
                qualifier=None,
                entity_type="Company",
            ),
        ]
    )
    assert not classified
    assert any("no matching insert change by name" in warning for warning in warnings)


def test_merge_empty_fields_fall_back_to_matched_and_resolve_to_unchanged():
    entity_uuid = "00000001-0000-4000-8000-000000000001"
    candidates = [
        EntityClassifyCandidate(
            uuid=entity_uuid,
            name="Acme Corp",
            qualifier="Graph qualifier.",
            summary="Graph summary.",
            entity_type="company",
        ),
    ]
    classified, warnings = _validate(
        [
            EntityClassifyLLMItem(
                action="merge",
                id="e1",
                name="Acme Corp",
                qualifier=None,
                entity_type="company",
            ),
        ],
        candidates=candidates,
    )
    assert not warnings
    assert classified[0].action == "unchanged"
    assert classified[0].qualifier == "Graph qualifier."


def test_merge_empty_name_keeps_matched_name_on_update():
    entity_uuid = "00000001-0000-4000-8000-000000000001"
    candidates = [
        EntityClassifyCandidate(
            uuid=entity_uuid,
            name="Nikolai Russkikh",
            qualifier="Old.",
            summary="Summary.",
            entity_type="Person",
        ),
    ]
    classified, warnings = _validate(
        [
            EntityClassifyLLMItem(
                action="merge",
                id="e1",
                name="Nikolay Russkikh",
                qualifier="Updated qualifier.",
                entity_type="Person",
            ),
        ],
        candidates=candidates,
    )
    assert not warnings
    assert classified[0].action == "update"
    assert classified[0].name == "Nikolay Russkikh"
    assert classified[0].qualifier == "Updated qualifier."

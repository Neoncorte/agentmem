from agentmem.config import MAX_ENTITY_SUMMARY_LENGTH
from agentmem.models.extraction import (
    CarryOverEntity,
    EntityExtractLLMItem,
)
from agentmem.pipeline.short_id import build_carry_over_id_mapper
from agentmem.pipeline.validate_entity_extract import (
    remap_llm_ids,
    validate_entity_extract_batch,
)


def _validate(
        items: list[EntityExtractLLMItem],
        carry_over: list[CarryOverEntity] | None = None,
):
    carry_over = carry_over or []
    id_mapper = build_carry_over_id_mapper(carry_over)
    remapped = remap_llm_ids(items, id_mapper)
    return validate_entity_extract_batch(
        remapped,
        id_mapper=id_mapper,
        carry_over=carry_over,
    )


def test_rejects_empty_name():
    changes, warnings = _validate([EntityExtractLLMItem(name="  ", summary="Valid.")])
    assert not changes
    assert any("empty name" in warning for warning in warnings)


def test_rejects_empty_summary():
    changes, warnings = _validate([EntityExtractLLMItem(name="Acme Corp", summary="   ")])
    assert not changes
    assert any("empty summary" in warning for warning in warnings)


def test_rejects_summary_over_max_length():
    over_limit = MAX_ENTITY_SUMMARY_LENGTH + 1
    changes, warnings = _validate([
        EntityExtractLLMItem(name="Acme Corp", summary="x" * over_limit),
    ])
    assert not changes
    assert any(str(over_limit) in warning for warning in warnings)


def test_rejects_id_without_action_as_invalid_action():
    changes, warnings = _validate([
        EntityExtractLLMItem(name="X", summary="Summary.", id="deadbeef"),
    ])
    assert not changes
    assert any("invalid action" in warning for warning in warnings)


def test_rejects_unchanged_with_empty_name_field():
    carry_over = [
        CarryOverEntity(
            uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            name="Acme Corp",
            summary="Old summary.",
        ),
    ]
    id_mapper = build_carry_over_id_mapper(carry_over)
    remapped = remap_llm_ids(
        [EntityExtractLLMItem(id="a1b2c3d4", action="unchanged", name="")],
        id_mapper,
    )
    changes, warnings = validate_entity_extract_batch(
        remapped,
        id_mapper=id_mapper,
        carry_over=carry_over,
    )
    assert not changes
    assert any("unexpected fields on unchanged" in warning for warning in warnings)


def test_rejects_unchanged_without_id_as_orphan_action():
    changes, warnings = _validate([
        EntityExtractLLMItem(action="unchanged"),
    ])
    assert not changes
    assert any("orphan action without id" in warning for warning in warnings)


def test_rejects_duplicate_normalized_name_in_batch():
    changes, warnings = _validate([
        EntityExtractLLMItem(name="Acme Corp", summary="First."),
        EntityExtractLLMItem(name="acme corp", summary="Second."),
    ])
    assert len(changes) == 1
    assert any("duplicate normalized name" in warning for warning in warnings)


def test_name_without_id_treated_as_insert_not_carry_over_bind():
    carry_over = [
        CarryOverEntity(
            uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            name="Acme Corp",
            summary="Old summary.",
        ),
    ]
    changes, warnings = _validate(
        [EntityExtractLLMItem(name="Acme Corp", summary="Updated summary.")],
        carry_over=carry_over,
    )
    assert not warnings
    assert len(changes) == 1
    assert changes[0].action == "insert"
    assert changes[0].uuid is None


def test_resolves_carry_over_id_from_mapper():
    carry_over = [
        CarryOverEntity(
            uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            name="Acme Corp",
            summary="Old summary.",
        ),
    ]
    changes, warnings = _validate(
        [
            EntityExtractLLMItem(
                id="a1b2c3d4",
                action="update",
                summary="Updated.",
            ),
        ],
        carry_over=carry_over,
    )
    assert not warnings
    assert changes[0].uuid == carry_over[0].uuid
    assert changes[0].action == "update"


def test_accepts_empty_batch_without_warnings():
    changes, warnings = _validate([])
    assert changes == []
    assert warnings == []


def test_accepts_new_entity_without_uuid():
    carry_over = [
        CarryOverEntity(
            uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            name="Acme Corp",
            summary="Old summary.",
        ),
    ]
    changes, warnings = _validate(
        [EntityExtractLLMItem(name="Beta Labs", summary="New lab mentioned in chunk.")],
        carry_over=carry_over,
    )
    assert not warnings
    assert len(changes) == 1
    assert changes[0].name == "Beta Labs"
    assert changes[0].uuid is None


def test_accepts_summary_at_max_length():
    summary = "x" * MAX_ENTITY_SUMMARY_LENGTH
    changes, warnings = _validate([EntityExtractLLMItem(name="Acme Corp", summary=summary)])
    assert not warnings
    assert len(changes) == 1
    assert changes[0].summary == summary


def test_unchanged_with_hint_id():
    carry_over = [
        CarryOverEntity(
            uuid="ccc-3333-0000-4000-8000-000000000003",
            name="NVIDIA Inception",
            summary="Graph summary from search hint.",
        ),
    ]
    id_mapper = build_carry_over_id_mapper(carry_over)
    remapped = remap_llm_ids(
        [EntityExtractLLMItem(id="ccc", action="unchanged")],
        id_mapper,
    )
    changes, warnings = validate_entity_extract_batch(
        remapped,
        id_mapper=id_mapper,
        carry_over=carry_over,
    )
    assert not warnings
    assert len(changes) == 1
    assert changes[0].uuid == carry_over[0].uuid
    assert changes[0].action == "unchanged"


def test_accepts_update_name_without_summary():
    carry_over = [
        CarryOverEntity(
            uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            name="ACME",
            summary="Old summary.",
        ),
    ]
    changes, warnings = _validate(
        [
            EntityExtractLLMItem(
                id="a1b2c3d4",
                action="update",
                name="Acme Corporation",
            ),
        ],
        carry_over=carry_over,
    )
    assert not warnings
    assert len(changes) == 1
    assert changes[0].action == "update"
    assert changes[0].name == "Acme Corporation"
    assert changes[0].summary is None


def test_rejects_update_without_name_or_summary():
    carry_over = [
        CarryOverEntity(
            uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            name="Acme Corp",
            summary="Old summary.",
        ),
    ]
    changes, warnings = _validate(
        [EntityExtractLLMItem(id="a1b2c3d4", action="update")],
        carry_over=carry_over,
    )
    assert not changes
    assert any("update requires name or summary" in warning for warning in warnings)


def test_duplicate_normalized_names_in_carry_over_do_not_block_insert():
    carry_over = [
        CarryOverEntity(
            uuid="aaaa1111-0000-4000-8000-000000000001",
            name="Acme Corp",
            summary="First duplicate name.",
        ),
        CarryOverEntity(
            uuid="bbbb2222-0000-4000-8000-000000000002",
            name="acme corp",
            summary="Second duplicate name.",
        ),
    ]
    changes, warnings = _validate(
        [EntityExtractLLMItem(name="Acme Corp", summary="Updated summary.")],
        carry_over=carry_over,
    )
    assert len(changes) == 1
    assert changes[0].action == "insert"
    assert not warnings

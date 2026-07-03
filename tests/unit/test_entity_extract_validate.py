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


def test_rejects_summary_over_300_chars():
    changes, warnings = _validate([
        EntityExtractLLMItem(name="Acme Corp", summary="x" * 301),
    ])
    assert not changes
    assert any("301" in warning for warning in warnings)


def test_rejects_orphan_carry_over_id():
    changes, warnings = _validate([
        EntityExtractLLMItem(name="X", summary="Summary.", id="deadbeef"),
    ])
    assert not changes
    assert any("unresolved carry-over id" in warning for warning in warnings)


def test_rejects_duplicate_normalized_name_in_batch():
    changes, warnings = _validate([
        EntityExtractLLMItem(name="Acme Corp", summary="First."),
        EntityExtractLLMItem(name="acme corp", summary="Second."),
    ])
    assert len(changes) == 1
    assert any("duplicate normalized name" in warning for warning in warnings)


def test_binds_carry_over_update_by_name_without_id():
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
    assert changes[0].uuid == carry_over[0].uuid
    assert changes[0].summary == "Updated summary."


def test_resolves_carry_over_id_from_mapper():
    carry_over = [
        CarryOverEntity(
            uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            name="Acme Corp",
            summary="Old summary.",
        ),
    ]
    changes, warnings = _validate(
        [EntityExtractLLMItem(name="Acme Corp", summary="Updated.", id="a1b2c3d4")],
        carry_over=carry_over,
    )
    assert not warnings
    assert changes[0].uuid == carry_over[0].uuid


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


def test_accepts_summary_at_max_length_300():
    summary = "x" * 300
    changes, warnings = _validate([EntityExtractLLMItem(name="Acme Corp", summary=summary)])
    assert not warnings
    assert len(changes) == 1
    assert changes[0].summary == summary


def test_validation_binds_search_hint_entity_by_name():
    carry_over = [
        CarryOverEntity(
            uuid="ccc-3333-0000-4000-8000-000000000003",
            name="NVIDIA Inception",
            summary="Graph summary from search hint.",
        ),
    ]
    changes, warnings = _validate(
        [EntityExtractLLMItem(name="NVIDIA Inception", summary="Chunk delta summary.")],
        carry_over=carry_over,
    )
    assert not warnings
    assert len(changes) == 1
    assert changes[0].uuid == carry_over[0].uuid


def test_rejects_ambiguous_carry_over_name_match():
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
    assert not changes
    assert any("ambiguous carry-over name match" in warning for warning in warnings)

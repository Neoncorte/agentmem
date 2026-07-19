from agentmem.models.extraction import CarryOverEntity
from agentmem.pipeline.short_id import (
    build_carry_over_id_mapper,
    prompt_id_from_uuid,
    sequential_prompt_id,
)


def test_prompt_id_from_uuid():
    assert prompt_id_from_uuid("a1b2c3d4-e5f6-7890-abcd-ef1234567890") == "a1b2c3d4"


def test_sequential_prompt_id():
    assert sequential_prompt_id(1) == "e1"
    assert sequential_prompt_id(12) == "e12"


def test_carry_over_id_mapper_resolve():
    entities = [
        CarryOverEntity(
            uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            name="Acme Corp",
            qualifier="Technology company.",
            summary="Old summary.",
        ),
    ]
    mapper = build_carry_over_id_mapper(entities)
    assert mapper.to_prompt_id(entities[0].uuid) == "e1"
    assert mapper.resolve_id("e1") == entities[0].uuid
    assert mapper.resolve_id("missing") is None


def test_carry_over_id_mapper_assigns_sequential_ids_in_order():
    entities = [
        CarryOverEntity(
            uuid="aaaa1111-0000-4000-8000-000000000001",
            name="A",
            qualifier="q1",
            summary="s1",
        ),
        CarryOverEntity(
            uuid="bbbb2222-0000-4000-8000-000000000002",
            name="B",
            qualifier="q2",
            summary="s2",
        ),
    ]
    mapper = build_carry_over_id_mapper(entities)
    assert mapper.to_prompt_id(entities[0].uuid) == "e1"
    assert mapper.to_prompt_id(entities[1].uuid) == "e2"

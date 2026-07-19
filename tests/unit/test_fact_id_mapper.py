from agentmem.models.extraction import (
    CarryOverEntity,
    CarryOverFact,
)
from agentmem.pipeline.short_id import (
    build_entity_id_mapper,
    build_fact_carry_over_id_mapper,
    prompt_id_from_uuid,
)


def test_entity_id_mapper_alias():
    entities = [
        CarryOverEntity(
            uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            name="Acme Corp",
            qualifier="Technology company.",
            summary="Summary.",
        ),
    ]
    mapper = build_entity_id_mapper(entities)
    assert mapper.to_prompt_id(entities[0].uuid) == "e1"
    assert mapper.resolve_id("e1") == entities[0].uuid


def test_fact_carry_over_id_mapper_resolve():
    facts = [
        CarryOverFact(
            uuid="f1a2b3c4-e5f6-7890-abcd-ef1234567890",
            fact="Alice works at Acme Corp.",
            predicate="WORKS_AT",
            source_uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            target_uuid="e5f6g7h8-e5f6-7890-abcd-ef1234567890",
        ),
    ]
    mapper = build_fact_carry_over_id_mapper(facts)
    assert mapper.to_prompt_id(facts[0].uuid) == prompt_id_from_uuid(facts[0].uuid)
    assert mapper.resolve_id("f1a2b3c4") == facts[0].uuid
    assert mapper.resolve_id("missing") is None

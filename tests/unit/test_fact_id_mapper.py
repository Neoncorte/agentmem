import pytest

from agentmem.models.errors import AgentMemValidationError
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
    assert mapper.to_prompt_id(entities[0].uuid) == "a1b2c3d4"
    assert mapper.resolve_id("a1b2c3d4") == entities[0].uuid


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


def test_entity_id_mapper_collision_raises():
    entities = [
        CarryOverEntity(
            uuid="aaaa1111-0000-4000-8000-000000000001",
            name="A",
            qualifier="First.",
            summary="First.",
        ),
        CarryOverEntity(
            uuid="aaaa1111-0000-4000-8000-000000000002",
            name="B",
            qualifier="Second.",
            summary="Second.",
        ),
    ]
    with pytest.raises(AgentMemValidationError, match="collision"):
        build_entity_id_mapper(entities)


def test_fact_carry_over_id_mapper_collision_raises():
    facts = [
        CarryOverFact(
            uuid="aaaa1111-0000-4000-8000-000000000001",
            fact="First fact.",
            predicate="WORKS_AT",
            source_uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            target_uuid="e5f6g7h8-e5f6-7890-abcd-ef1234567890",
        ),
        CarryOverFact(
            uuid="aaaa1111-0000-4000-8000-000000000002",
            fact="Second fact.",
            predicate="WORKS_AT",
            source_uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
            target_uuid="e5f6g7h8-e5f6-7890-abcd-ef1234567890",
        ),
    ]
    with pytest.raises(AgentMemValidationError, match="fact id collision"):
        build_fact_carry_over_id_mapper(facts)

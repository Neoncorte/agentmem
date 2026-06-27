import pytest

from agentmem.models.errors import AgentMemValidationError
from agentmem.models.extraction import (
    CarryOverEntity,
    EntityClassifyCandidate,
    EntityExtractChange,
)
from agentmem.pipeline.short_id import build_classify_id_mapper


def test_classify_id_mapper_unions_candidates_carry_over_and_changes():
    candidate_uuid = "aaaa1111-0000-4000-8000-000000000001"
    carry_over_uuid = "bbbb2222-0000-4000-8000-000000000002"
    change_uuid = "cccc3333-0000-4000-8000-000000000003"

    mapper = build_classify_id_mapper(
        [
            EntityClassifyCandidate(
                uuid=candidate_uuid,
                name="Candidate",
                summary="Summary.",
            ),
        ],
        [
            CarryOverEntity(
                uuid=carry_over_uuid,
                name="Carry Over",
                summary="Summary.",
            ),
        ],
        [
            EntityExtractChange(
                name="Change",
                summary="Summary.",
                uuid=change_uuid,
            ),
        ],
    )

    assert mapper.resolve_id("aaaa1111") == candidate_uuid
    assert mapper.resolve_id("bbbb2222") == carry_over_uuid
    assert mapper.resolve_id("cccc3333") == change_uuid


def test_classify_id_mapper_collision_raises():
    with pytest.raises(AgentMemValidationError, match="collision"):
        build_classify_id_mapper(
            [
                EntityClassifyCandidate(
                    uuid="aaaa1111-0000-4000-8000-000000000001",
                    name="A",
                    summary="s1",
                ),
                EntityClassifyCandidate(
                    uuid="aaaa1111-0000-4000-8000-000000000002",
                    name="B",
                    summary="s2",
                ),
            ],
            [],
            [],
        )

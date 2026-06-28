import pytest

from agentmem.models.errors import AgentMemValidationError
from agentmem.models.extraction import (
    CarryOverFact,
    FactClassifyCandidate,
    FactExtractChange,
)
from agentmem.pipeline.short_id import build_fact_classify_id_mapper


def test_fact_classify_id_mapper_unions_candidates_carry_over_and_changes():
    candidate_uuid = "aaaa1111-0000-4000-8000-000000000001"
    carry_over_uuid = "bbbb2222-0000-4000-8000-000000000002"
    change_uuid = "cccc3333-0000-4000-8000-000000000003"

    mapper = build_fact_classify_id_mapper(
        [
            FactClassifyCandidate(
                uuid=candidate_uuid,
                fact="Graph candidate fact.",
                predicate="WORKS_AT",
                source_uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
                target_uuid="e5f6g7h8-e5f6-7890-abcd-ef1234567890",
            ),
        ],
        [
            CarryOverFact(
                uuid=carry_over_uuid,
                fact="Carry-over fact text.",
                predicate="OPERATES_IN",
                source_uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
                target_uuid="e5f6g7h8-e5f6-7890-abcd-ef1234567890",
            ),
        ],
        [
            FactExtractChange(
                fact="Updated carry-over fact.",
                source_uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
                target_uuid="e5f6g7h8-e5f6-7890-abcd-ef1234567890",
                uuid=change_uuid,
            ),
        ],
    )

    assert mapper.resolve_id("aaaa1111") == candidate_uuid
    assert mapper.resolve_id("bbbb2222") == carry_over_uuid
    assert mapper.resolve_id("cccc3333") == change_uuid


def test_fact_classify_id_mapper_collision_raises():
    with pytest.raises(AgentMemValidationError, match="collision"):
        build_fact_classify_id_mapper(
            [
                FactClassifyCandidate(
                    uuid="aaaa1111-0000-4000-8000-000000000001",
                    fact="First candidate.",
                    predicate="WORKS_AT",
                    source_uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
                    target_uuid="e5f6g7h8-e5f6-7890-abcd-ef1234567890",
                ),
                FactClassifyCandidate(
                    uuid="aaaa1111-0000-4000-8000-000000000002",
                    fact="Second candidate.",
                    predicate="WORKS_AT",
                    source_uuid="a1b2c3d4-e5f6-7890-abcd-ef1234567890",
                    target_uuid="e5f6g7h8-e5f6-7890-abcd-ef1234567890",
                ),
            ],
            [],
            [],
        )

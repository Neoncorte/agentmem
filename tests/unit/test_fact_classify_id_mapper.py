from agentmem.models.extraction import (
    CarryOverFact,
    FactClassifyCandidate,
    FactExtractChange,
)
from agentmem.pipeline.short_id import build_fact_classify_id_mapper


def test_fact_classify_id_mapper_sequential_for_candidates_carry_over_and_changes():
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

    assert mapper.to_prompt_id(candidate_uuid) == "e1"
    assert mapper.to_prompt_id(carry_over_uuid) == "e2"
    assert mapper.to_prompt_id(change_uuid) == "e3"
    assert mapper.resolve_id("e1") == candidate_uuid
    assert mapper.resolve_id("e2") == carry_over_uuid
    assert mapper.resolve_id("e3") == change_uuid


def test_fact_classify_id_mapper_assigns_distinct_sequential_ids_for_uuid_prefix_collisions():
    mapper = build_fact_classify_id_mapper(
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
    assert mapper.resolve_id("e1") == "aaaa1111-0000-4000-8000-000000000001"
    assert mapper.resolve_id("e2") == "aaaa1111-0000-4000-8000-000000000002"

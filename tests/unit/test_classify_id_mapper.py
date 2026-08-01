from agentmem.models.extraction import (
    EntityClassifyCandidate,
    EntityExtractChange,
)
from agentmem.pipeline.short_id import build_classify_id_mapper


def test_classify_id_mapper_sequential_for_candidates_and_changes():
    candidate_uuid = "aaaa1111-0000-4000-8000-000000000001"
    change_uuid = "cccc3333-0000-4000-8000-000000000003"

    mapper = build_classify_id_mapper(
        [
            EntityClassifyCandidate(
                uuid=candidate_uuid,
                name="Candidate",
                qualifier="Qualifier.",
                summary="Summary.",
            ),
        ],
        [
            EntityExtractChange(
                action="update",
                uuid=change_uuid,
                name="Change",
                qualifier="Qualifier.",
            ),
        ],
    )

    assert mapper.to_prompt_id(candidate_uuid) == "e1"
    assert mapper.to_prompt_id(change_uuid) == "e2"
    assert mapper.resolve_id("e1") == candidate_uuid
    assert mapper.resolve_id("e2") == change_uuid


def test_classify_id_mapper_ignores_insert_changes_without_uuid():
    mapper = build_classify_id_mapper(
        [],
        [
            EntityExtractChange(
                action="insert",
                name="New Entity",
                qualifier="Qualifier.",
            ),
        ],
    )
    assert mapper.id_to_uuid == {}


def test_classify_id_mapper_assigns_distinct_sequential_ids_for_uuid_prefix_collisions():
    mapper = build_classify_id_mapper(
        [
            EntityClassifyCandidate(
                uuid="aaaa1111-0000-4000-8000-000000000001",
                name="A",
                qualifier="q1",
                summary="s1",
            ),
            EntityClassifyCandidate(
                uuid="aaaa1111-0000-4000-8000-000000000002",
                name="B",
                qualifier="q2",
                summary="s2",
            ),
        ],
        [],
    )
    assert mapper.resolve_id("e1") == "aaaa1111-0000-4000-8000-000000000001"
    assert mapper.resolve_id("e2") == "aaaa1111-0000-4000-8000-000000000002"

import pytest

from agentmem.models.errors import AgentMemValidationError
from agentmem.models.extraction import (
    EntityClassifyCandidate,
    EntityExtractChange,
)
from agentmem.pipeline.short_id import build_classify_id_mapper


def test_classify_id_mapper_registers_candidates_and_change_uuids():
    candidate_uuid = "aaaa1111-0000-4000-8000-000000000001"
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
            EntityExtractChange(
                action="update",
                uuid=change_uuid,
                name="Change",
                summary="Summary.",
            ),
        ],
    )

    assert mapper.resolve_id("aaaa1111") == candidate_uuid
    assert mapper.resolve_id("cccc3333") == change_uuid


def test_classify_id_mapper_ignores_insert_changes_without_uuid():
    mapper = build_classify_id_mapper(
        [],
        [
            EntityExtractChange(
                action="insert",
                name="New Entity",
                summary="Summary.",
            ),
        ],
    )
    assert mapper.id_to_uuid == {}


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
        )

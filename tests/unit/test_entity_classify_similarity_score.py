import pytest

from agentmem.models.search import (
    EntityHit,
    EntitySummary,
)
from agentmem.pipeline.classify_entities import _entity_hit_to_classify_candidate


def _entity_hit(*, uuid: str, rrf_score: float, vector_score: float | None) -> EntityHit:
    return EntityHit(
        entity=EntitySummary(uuid=uuid, canonical_name=f"Entity {uuid}"),
        score=rrf_score,
        matched_via=["vector"],
        vector_score=vector_score,
    )


def test_entity_hit_to_classify_candidate_uses_vector_score_not_rrf():
    hit = _entity_hit(
        uuid="00000001-0000-4000-8000-000000000001", rrf_score=0.0328, vector_score=0.91
    )
    candidate = _entity_hit_to_classify_candidate(hit)
    assert candidate.similarity_score == 0.91


def test_entity_hit_to_classify_candidate_requires_vector_score():
    hit = _entity_hit(
        uuid="00000001-0000-4000-8000-000000000001", rrf_score=0.0328, vector_score=None
    )
    with pytest.raises(ValueError, match="missing vector_score"):
        _entity_hit_to_classify_candidate(hit)

import pytest

from agentmem.models.search import (
    EntitySummary,
    FactHit,
)
from agentmem.pipeline.classify_facts import _fact_hit_to_classify_candidate


def _fact_hit(*, rrf_score: float, vector_score: float | None) -> FactHit:
    entity = EntitySummary(uuid="entity-1", canonical_name="Entity")
    return FactHit(
        fact_uuid="00000001-0000-4000-8000-000000000001",
        fact="Alice works at Acme.",
        predicate="WORKS_AT",
        source_entity=entity,
        target_entity=entity,
        score=rrf_score,
        matched_via=["vector"],
        vector_score=vector_score,
    )


def test_fact_hit_to_classify_candidate_uses_vector_score_not_rrf():
    hit = _fact_hit(rrf_score=0.0328, vector_score=0.88)
    candidate = _fact_hit_to_classify_candidate(hit)
    assert candidate.similarity_score == 0.88


def test_fact_hit_to_classify_candidate_requires_vector_score():
    hit = _fact_hit(rrf_score=0.0328, vector_score=None)
    with pytest.raises(ValueError, match="missing vector_score"):
        _fact_hit_to_classify_candidate(hit)

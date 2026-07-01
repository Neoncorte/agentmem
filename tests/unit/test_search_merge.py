import pytest
from agentmem.models.search import (
    ChunkHit,
    DateRange,
    SourceCitation,
)
from agentmem.search.merge import (
    merge_chunk_hits,
    merge_hybrid_hits,
    pick_best_provenance_chunk,
)
from dataclasses import dataclass


@dataclass
class _Hit:
    key: str
    fts_score: float = 0.0
    vector_score: float = 0.0


def test_merge_hybrid_hits_deduplicates_and_sums_scores():
    fts = [_Hit("a", fts_score=2.0), _Hit("b", fts_score=1.0)]
    vector = [_Hit("a", vector_score=3.0), _Hit("c", vector_score=0.5)]

    merged = merge_hybrid_hits(
        fts,
        vector,
        key_fn=lambda hit: hit.key,
        fts_score_fn=lambda hit: hit.fts_score,
        vector_score_fn=lambda hit: hit.vector_score,
        limit=10,
    )

    by_key = {hit.key: (score, matched_via) for hit, score, matched_via in merged}
    assert by_key["a"] == (5.0, ["fulltext", "vector"])
    assert by_key["b"] == (1.0, ["fulltext"])
    assert by_key["c"] == (0.5, ["vector"])
    assert [hit.key for hit, _, _ in merged] == ["a", "b", "c"]


def test_merge_hybrid_hits_respects_limit():
    fts = [_Hit("a", fts_score=3.0), _Hit("b", fts_score=2.0)]
    vector = [_Hit("c", vector_score=1.0)]

    merged = merge_hybrid_hits(
        fts,
        vector,
        key_fn=lambda hit: hit.key,
        fts_score_fn=lambda hit: hit.fts_score,
        vector_score_fn=lambda hit: hit.vector_score,
        limit=2,
    )

    assert len(merged) == 2
    assert merged[0][0].key == "a"
    assert merged[1][0].key == "b"


def test_merge_chunk_hits_unions_matched_via_without_rescoring():
    citation = SourceCitation(
        document_uuid="doc-1",
        document_title="Title",
        source_type="file",
        source_actor=None,
        chunk_uuid="chunk-1",
        chunk_index=0,
        chunk_total=1,
        label="chunk-1",
    )
    direct = ChunkHit(
        chunk_uuid="chunk-1",
        content="direct content",
        snippet="direct",
        score=1.5,
        matched_via=["fulltext"],
        citation=citation,
    )
    materialized = ChunkHit(
        chunk_uuid="chunk-1",
        content="direct content",
        snippet="direct",
        score=0.0,
        matched_via=["entity_provenance"],
        citation=citation,
    )

    merged = merge_chunk_hits([direct], [materialized])
    assert len(merged) == 1
    assert merged[0].score == 1.5
    assert merged[0].matched_via == ["fulltext", "entity_provenance"]


def test_pick_best_provenance_chunk_prefers_highest_fts_score():
    scores = {"chunk-a": 0.2, "chunk-b": 0.9, "chunk-c": 0.5}
    assert pick_best_provenance_chunk(scores, ["chunk-a", "chunk-b", "chunk-c"]) == "chunk-b"


def test_pick_best_provenance_chunk_tie_breaks_to_first_input():
    scores = {"chunk-a": 0.5, "chunk-b": 0.5}
    assert pick_best_provenance_chunk(scores, ["chunk-a", "chunk-b"]) == "chunk-a"


def test_pick_best_provenance_chunk_rejects_empty_input():
    with pytest.raises(ValueError, match="chunk_uuids must not be empty"):
        pick_best_provenance_chunk({}, [])


def test_date_range_requires_at_least_one_bound():
    with pytest.raises(ValueError, match="at least one"):
        DateRange()

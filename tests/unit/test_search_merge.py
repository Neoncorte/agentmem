from dataclasses import dataclass

import pytest

from agentmem.config import RRF_K
from agentmem.models.search import (
    ChunkHit,
    DateRange,
    SourceCitation,
)
from agentmem.search.fuzzy import best_chunk_uuid_by_fuzzy
from agentmem.search.merge import (
    apply_list_cutoff,
    cross_scope_rrf_chunks,
    filter_vector_channel,
    fuse_rrf_lists,
    merge_chunk_hits,
    merge_hybrid_hits,
    rrf_contribution,
)


@dataclass
class _Hit:
    key: str
    fts_score: float = 0.0
    vector_score: float = 0.0


def test_rrf_contribution_uses_one_based_rank():
    assert rrf_contribution(1, k=60) == pytest.approx(1 / 61)
    assert rrf_contribution(2, k=60) == pytest.approx(1 / 62)


def test_fuse_rrf_lists_sums_contributions_for_shared_keys():
    scores = fuse_rrf_lists([["a", "b"], ["a", "c"]], k=60)
    assert scores["a"] == pytest.approx(2 / 61)
    assert scores["b"] == pytest.approx(1 / 62)
    assert scores["c"] == pytest.approx(1 / 62)


def test_merge_hybrid_hits_deduplicates_and_fuses_rrf_scores():
    fts = [_Hit("a", fts_score=2.0), _Hit("b", fts_score=1.0)]
    vector = [_Hit("a", vector_score=3.0), _Hit("c", vector_score=0.5)]

    merged, _ = merge_hybrid_hits(
        fts,
        vector,
        key_fn=lambda hit: hit.key,
        fts_score_fn=lambda hit: hit.fts_score,
        vector_score_fn=lambda hit: hit.vector_score,
        min_vector_score=None,
    )

    by_key = {hit.key: (score, matched_via) for hit, score, matched_via in merged}
    assert by_key["a"] == (pytest.approx(2 / 61), ["fulltext", "vector"])
    assert by_key["b"] == (pytest.approx(1 / 62), ["fulltext"])
    assert by_key["c"] == (pytest.approx(1 / 62), ["vector"])
    assert [hit.key for hit, _, _ in merged] == ["a", "b", "c"]


def test_merge_hybrid_hits_rrf_order_differs_from_raw_score_sum():
    fts = [_Hit("strong_fts", fts_score=10.0)]
    vector = [_Hit("strong_vector", vector_score=10.0), _Hit("dual", vector_score=9.0)]
    fts.append(_Hit("dual", fts_score=1.0))

    merged, _ = merge_hybrid_hits(
        fts,
        vector,
        key_fn=lambda hit: hit.key,
        fts_score_fn=lambda hit: hit.fts_score,
        vector_score_fn=lambda hit: hit.vector_score,
        min_vector_score=None,
    )

    by_key = {hit.key: score for hit, score, _ in merged}
    assert by_key["dual"] > by_key["strong_fts"]
    assert by_key["dual"] > by_key["strong_vector"]


def test_filter_vector_channel_drops_below_threshold():
    hits = [_Hit("a", vector_score=0.72), _Hit("b", vector_score=0.52)]
    kept = filter_vector_channel(
        hits,
        score_fn=lambda hit: hit.vector_score,
        min_score=0.55,
    )
    assert [hit.key for hit in kept] == ["a"]


def test_merge_hybrid_hits_applies_vector_gate_before_rrf():
    fts = [_Hit("fts_only", fts_score=2.0)]
    vector = [_Hit("strong", vector_score=0.72), _Hit("weak", vector_score=0.52)]

    merged, filtered_vector = merge_hybrid_hits(
        fts,
        vector,
        key_fn=lambda hit: hit.key,
        fts_score_fn=lambda hit: hit.fts_score,
        vector_score_fn=lambda hit: hit.vector_score,
    )

    assert [hit.key for hit in filtered_vector] == ["strong"]
    assert {hit.key for hit, _, _ in merged} == {"fts_only", "strong"}


def test_apply_list_cutoff_absolute_and_relative():
    hits = [_Hit("top", fts_score=0.1), _Hit("mid", fts_score=0.05), _Hit("tail", fts_score=0.001)]
    kept = apply_list_cutoff(
        hits,
        score_fn=lambda hit: hit.fts_score,
        min_rrf_score=0.01,
        relative_cutoff=0.35,
        apply_absolute_floor=True,
    )
    assert [hit.key for hit in kept] == ["top", "mid"]


def test_apply_list_cutoff_chunks_only_skips_absolute_floor():
    hits = [_Hit("top", fts_score=0.1), _Hit("tail", fts_score=0.001)]
    kept = apply_list_cutoff(
        hits,
        score_fn=lambda hit: hit.fts_score,
        min_rrf_score=0.01,
        relative_cutoff=0.35,
        apply_absolute_floor=False,
    )
    assert [hit.key for hit in kept] == ["top"]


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
    hit = merged["chunk-1"]
    assert hit.score == 1.5
    assert hit.matched_via == ["fulltext", "entity_provenance"]


def test_cross_scope_rrf_chunks_fuses_multiple_lists():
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
    shared = ChunkHit(
        chunk_uuid="shared",
        content="shared",
        snippet="shared",
        score=5.0,
        matched_via=["fulltext", "entity_provenance"],
        citation=citation.model_copy(update={"chunk_uuid": "shared", "label": "shared"}),
    )
    fts_only = ChunkHit(
        chunk_uuid="fts-only",
        content="fts",
        snippet="fts",
        score=3.0,
        matched_via=["fulltext"],
        citation=citation.model_copy(update={"chunk_uuid": "fts-only", "label": "fts-only"}),
    )
    entity_only = ChunkHit(
        chunk_uuid="entity-only",
        content="entity",
        snippet="entity",
        score=0.02,
        matched_via=["entity_provenance"],
        citation=citation.model_copy(update={"chunk_uuid": "entity-only", "label": "entity-only"}),
    )
    merged_by_uuid = merge_chunk_hits([fts_only, shared], [entity_only, shared])
    ranked = cross_scope_rrf_chunks(
        chunk_fts=[fts_only, shared],
        entity_chunks=[(shared, 1), (entity_only, 2)],
        fact_chunks=[],
        graph_chunks=[],
        merged_by_uuid=merged_by_uuid,
        k=RRF_K,
    )
    scores = {hit.chunk_uuid: hit.score for hit in ranked}
    assert scores["shared"] > scores["fts-only"]
    assert scores["shared"] > scores["entity-only"]


def test_cross_scope_rrf_chunks_passthrough_single_list():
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
        content="direct",
        snippet="direct",
        score=2.5,
        matched_via=["fulltext"],
        citation=citation,
    )
    ranked = cross_scope_rrf_chunks(
        chunk_fts=[direct],
        entity_chunks=[],
        fact_chunks=[],
        graph_chunks=[],
        merged_by_uuid={"chunk-1": direct},
    )
    assert len(ranked) == 1
    assert ranked[0].score == 2.5


def test_best_chunk_uuid_by_fuzzy_prefers_highest_score():
    contents = {"chunk-a": "weak match", "chunk-b": "strong red car match"}
    assert (
        best_chunk_uuid_by_fuzzy(
            "red car",
            contents,
            fallback_order=["chunk-a", "chunk-b"],
        )
        == "chunk-b"
    )


def test_best_chunk_uuid_by_fuzzy_tie_breaks_to_first_input():
    contents = {"chunk-a": "hello", "chunk-b": "hello"}
    assert (
        best_chunk_uuid_by_fuzzy(
            "hello",
            contents,
            fallback_order=["chunk-a", "chunk-b"],
        )
        == "chunk-a"
    )


def test_best_chunk_uuid_by_fuzzy_rejects_empty_input():
    with pytest.raises(ValueError, match="fallback_order must not be empty"):
        best_chunk_uuid_by_fuzzy("q", {}, fallback_order=[])


def test_date_range_requires_at_least_one_bound():
    with pytest.raises(ValueError, match="at least one"):
        DateRange()

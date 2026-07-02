import pytest
from agentmem.config import CLASSIFY_CANDIDATE_FETCH_MULTIPLIER
from agentmem.pipeline.classify_candidates import (
    EXACT_MATCH_SIMILARITY_SCORE,
    classify_candidate_fetch_limit,
    select_classify_candidates,
)
from dataclasses import dataclass


@dataclass
class _Candidate:
    key: str
    score: float


def test_exact_match_similarity_score_constant():
    assert EXACT_MATCH_SIMILARITY_SCORE == 1.0


def test_classify_candidate_fetch_limit_uses_multiplier():
    k = 5
    assert classify_candidate_fetch_limit(k) == k * CLASSIFY_CANDIDATE_FETCH_MULTIPLIER


def test_classify_candidate_fetch_limit_never_below_k():
    assert classify_candidate_fetch_limit(1) == CLASSIFY_CANDIDATE_FETCH_MULTIPLIER


def test_classify_candidate_fetch_limit_zero():
    assert classify_candidate_fetch_limit(0) == 0


def test_select_classify_candidates_empty_input():
    assert select_classify_candidates([], score_fn=lambda hit: hit.score, k=3) == []


def test_select_classify_candidates_applies_cutoff_and_cap():
    hits = [
        _Candidate("top", 0.1),
        _Candidate("mid", 0.05),
        _Candidate("tail", 0.001),
        _Candidate("extra", 0.08),
    ]
    selected = select_classify_candidates(
        hits,
        score_fn=lambda hit: hit.score,
        k=2,
        min_score=0.01,
        relative_cutoff=0.35,
    )
    assert [hit.key for hit in selected] == ["top", "extra"]


def test_select_classify_candidates_sorts_by_score_before_cutoff():
    hits = [
        _Candidate("low", 0.04),
        _Candidate("high", 0.09),
        _Candidate("mid", 0.06),
    ]
    selected = select_classify_candidates(
        hits,
        score_fn=lambda hit: hit.score,
        k=3,
        min_score=0.01,
        relative_cutoff=0.35,
    )
    assert [hit.key for hit in selected] == ["high", "mid", "low"]

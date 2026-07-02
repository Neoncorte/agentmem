from agentmem.config import (
    CLASSIFY_CANDIDATE_FETCH_MULTIPLIER,
    MIN_RRF_SCORE,
    RELATIVE_CUTOFF,
)
from agentmem.search.merge import (
    apply_list_cutoff,
    cap_list,
)
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")

EXACT_MATCH_SIMILARITY_SCORE = 1.0


def classify_candidate_fetch_limit(k: int) -> int:
    return max(k * CLASSIFY_CANDIDATE_FETCH_MULTIPLIER, k)


def select_classify_candidates(
        hits: list[T],
        *,
        score_fn: Callable[[T], float],
        k: int,
        min_score: float = MIN_RRF_SCORE,
        relative_cutoff: float = RELATIVE_CUTOFF,
) -> list[T]:
    if not hits:
        return []
    ranked = sorted(hits, key=score_fn, reverse=True)
    filtered = apply_list_cutoff(
        ranked,
        score_fn=score_fn,
        min_rrf_score=min_score,
        relative_cutoff=relative_cutoff,
        apply_absolute_floor=True,
    )
    return cap_list(filtered, k)

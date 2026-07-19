from agentmem.config import (
    MIN_VECTOR_SCORE,
    RRF_K,
)
from agentmem.models.search import ChunkHit
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")


def rrf_contribution(rank: int, *, k: int = RRF_K) -> float:
    """1-based rank to RRF contribution: 1 / (k + rank)."""
    return 1.0 / (k + rank)


def fuse_rrf_lists(
        rank_lists: list[list[str]],
        *,
        k: int = RRF_K,
) -> dict[str, float]:
    scores: dict[str, float] = {}
    for rank_list in rank_lists:
        for rank, key in enumerate(rank_list, start=1):
            scores[key] = scores.get(key, 0.0) + rrf_contribution(rank, k=k)
    return scores


def _dedupe_rank_keys(
        hits: list[T],
        *,
        key_fn: Callable[[T], str],
        score_fn: Callable[[T], float],
) -> list[str]:
    seen: set[str] = set()
    keys: list[str] = []
    for hit in sorted(hits, key=score_fn, reverse=True):
        key = key_fn(hit)
        if key not in seen:
            seen.add(key)
            keys.append(key)
    return keys


def merge_hybrid_hits(
        fts: list[T],
        vector: list[T],
        *,
        key_fn: Callable[[T], str],
        fts_score_fn: Callable[[T], float],
        vector_score_fn: Callable[[T], float],
        k: int = RRF_K,
        min_vector_score: float | None = MIN_VECTOR_SCORE,
) -> tuple[list[tuple[T, float, list[str]]], list[T]]:
    if min_vector_score is not None:
        vector = filter_vector_channel(
            vector,
            score_fn=vector_score_fn,
            min_score=min_vector_score,
        )
    representatives: dict[str, tuple[T, set[str]]] = {}

    for hit in fts:
        key = key_fn(hit)
        if key in representatives:
            representatives[key][1].add("fulltext")
        else:
            representatives[key] = (hit, {"fulltext"})

    for hit in vector:
        key = key_fn(hit)
        if key in representatives:
            representatives[key][1].add("vector")
        else:
            representatives[key] = (hit, {"vector"})

    fts_keys = _dedupe_rank_keys(fts, key_fn=key_fn, score_fn=fts_score_fn)
    vector_keys = _dedupe_rank_keys(vector, key_fn=key_fn, score_fn=vector_score_fn)
    rrf_scores = fuse_rrf_lists([fts_keys, vector_keys], k=k)

    results: list[tuple[T, float, list[str]]] = []
    for key, (hit, channels) in representatives.items():
        results.append((hit, rrf_scores.get(key, 0.0), sorted(channels)))
    results.sort(key=lambda item: item[1], reverse=True)
    return results, vector


def filter_vector_channel(
        hits: list[T],
        *,
        score_fn: Callable[[T], float],
        min_score: float,
) -> list[T]:
    return [hit for hit in hits if score_fn(hit) >= min_score]


def apply_list_cutoff(
        hits: list[T],
        *,
        score_fn: Callable[[T], float],
        min_rrf_score: float,
        relative_cutoff: float,
        apply_absolute_floor: bool,
) -> list[T]:
    if not hits:
        return []
    top1_score = score_fn(hits[0])
    relative_threshold = top1_score * relative_cutoff
    kept: list[T] = []
    for hit in hits:
        score = score_fn(hit)
        if apply_absolute_floor and score < min_rrf_score:
            continue
        if score < relative_threshold:
            continue
        kept.append(hit)
    return kept


def cap_list(hits: list[T], limit: int) -> list[T]:
    return hits[:limit]


def merge_chunk_hits(
        direct: list[ChunkHit],
        materialized: list[ChunkHit],
) -> dict[str, ChunkHit]:
    by_uuid: dict[str, ChunkHit] = {}
    for hit in direct:
        by_uuid[hit.chunk_uuid] = hit
    for hit in materialized:
        if hit.chunk_uuid in by_uuid:
            existing = by_uuid[hit.chunk_uuid]
            merged_via = list(dict.fromkeys(existing.matched_via + hit.matched_via))
            by_uuid[hit.chunk_uuid] = existing.model_copy(update={"matched_via": merged_via})
        else:
            by_uuid[hit.chunk_uuid] = hit
    return by_uuid


def cross_scope_rrf_chunks(
        *,
        chunk_fts: list[ChunkHit],
        entity_chunks: list[tuple[ChunkHit, int]],
        fact_chunks: list[tuple[ChunkHit, int]],
        graph_chunks: list[tuple[ChunkHit, int]],
        merged_by_uuid: dict[str, ChunkHit],
        k: int = RRF_K,
) -> list[ChunkHit]:
    rank_lists: list[list[str]] = []
    if chunk_fts:
        rank_lists.append([hit.chunk_uuid for hit in chunk_fts])
    if entity_chunks:
        rank_lists.append([hit.chunk_uuid for hit, _ in entity_chunks])
    if fact_chunks:
        rank_lists.append([hit.chunk_uuid for hit, _ in fact_chunks])
    if graph_chunks:
        rank_lists.append([hit.chunk_uuid for hit, _ in graph_chunks])

    if len(rank_lists) <= 1:
        if chunk_fts:
            return list(chunk_fts)
        if entity_chunks:
            return [hit for hit, _ in entity_chunks]
        if fact_chunks:
            return [hit for hit, _ in fact_chunks]
        if graph_chunks:
            return [hit for hit, _ in graph_chunks]
        return []

    rrf_scores = fuse_rrf_lists(rank_lists, k=k)
    ranked = [
        hit.model_copy(update={"score": rrf_scores[uuid]})
        for uuid, hit in merged_by_uuid.items()
        if uuid in rrf_scores
    ]
    ranked.sort(key=lambda hit: hit.score, reverse=True)
    return ranked


def pick_best_provenance_chunk(
        fts_scores: dict[str, float],
        chunk_uuids: list[str],
) -> str:
    if not chunk_uuids:
        raise ValueError("chunk_uuids must not be empty")
    best_uuid = chunk_uuids[0]
    best_score = fts_scores.get(best_uuid, float("-inf"))
    for chunk_uuid in chunk_uuids[1:]:
        score = fts_scores.get(chunk_uuid, float("-inf"))
        if score > best_score:
            best_score = score
            best_uuid = chunk_uuid
    return best_uuid

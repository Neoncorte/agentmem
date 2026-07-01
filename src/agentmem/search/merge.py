from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")


def merge_hybrid_hits(
        fts: list[T],
        vector: list[T],
        *,
        key_fn: Callable[[T], str],
        fts_score_fn: Callable[[T], float],
        vector_score_fn: Callable[[T], float],
        limit: int,
) -> list[tuple[T, float, list[str]]]:
    merged: dict[str, tuple[T, float, set[str]]] = {}

    for hit in fts:
        key = key_fn(hit)
        score = fts_score_fn(hit)
        if key in merged:
            existing, existing_score, channels = merged[key]
            merged[key] = (existing, existing_score + score, channels | {"fulltext"})
        else:
            merged[key] = (hit, score, {"fulltext"})

    for hit in vector:
        key = key_fn(hit)
        score = vector_score_fn(hit)
        if key in merged:
            existing, existing_score, channels = merged[key]
            merged[key] = (existing, existing_score + score, channels | {"vector"})
        else:
            merged[key] = (hit, score, {"vector"})

    results = [
        (hit, score, sorted(channels))
        for hit, score, channels in merged.values()
    ]
    results.sort(key=lambda item: item[1], reverse=True)
    return results[:limit]


def merge_chunk_hits(
        direct: list,
        materialized: list,
) -> list:
    by_uuid: dict[str, object] = {}
    for hit in direct:
        by_uuid[hit.chunk_uuid] = hit
    for hit in materialized:
        if hit.chunk_uuid in by_uuid:
            existing = by_uuid[hit.chunk_uuid]
            merged_via = list(dict.fromkeys(existing.matched_via + hit.matched_via))
            by_uuid[hit.chunk_uuid] = existing.model_copy(update={"matched_via": merged_via})
        else:
            by_uuid[hit.chunk_uuid] = hit
    return list(by_uuid.values())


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

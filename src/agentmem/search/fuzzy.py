from collections.abc import Callable
from rapidfuzz import fuzz
from typing import TypeVar

T = TypeVar("T")

FUZZY_TOKEN_MATCH_THRESHOLD = 85


def fuzzy_gate_score(query: str, text: str) -> float:
    """Permissive FTS channel gate (recall-oriented)."""
    if not query.strip() or not text.strip():
        return 0.0
    return fuzz.partial_token_set_ratio(query, text) / 100.0


def fuzzy_token_set_score(query: str, text: str) -> float:
    """FTS / chunk fuzzy score in [0, 1] (same as gate score)."""
    return fuzzy_gate_score(query, text)


def fuzzy_token_matches(query_token: str, text_token: str) -> bool:
    if query_token == text_token:
        return True
    if len(query_token) < 3 or len(text_token) < 3:
        return False
    return fuzz.ratio(query_token, text_token) >= FUZZY_TOKEN_MATCH_THRESHOLD


def entity_text_for_fuzzy(
        *,
        canonical_name: str,
        aliases: list[str],
        qualifier: str,
        summary: str,
) -> str:
    parts: list[str] = []
    if canonical_name.strip():
        parts.append(canonical_name.strip())
    alias_joined = " ".join(alias.strip() for alias in aliases if alias.strip())
    if alias_joined:
        parts.append(alias_joined)
    if qualifier.strip():
        parts.append(qualifier.strip())
    if summary.strip():
        parts.append(summary.strip())
    return " ".join(parts)


def gate_fts_by_fuzzy(
        hits: list[T],
        *,
        query: str,
        text_fn: Callable[[T], str],
        min_fuzzy_score: float,
) -> list[T]:
    """Drop FTS hits below the fuzzy gate; preserve Lucene/BM25 order and scores."""
    return [
        hit
        for hit in hits
        if fuzzy_gate_score(query, text_fn(hit)) >= min_fuzzy_score
    ]


def gate_and_sort_fts_by_fuzzy(
        hits: list[T],
        *,
        query: str,
        text_fn: Callable[[T], str],
        min_fuzzy_score: float,
        score_fn: Callable[[T, float], T],
) -> list[T]:
    """Gate FTS hits and replace channel score with fuzzy (chunks path)."""
    gated: list[T] = []
    for hit in hits:
        fuzzy_score = fuzzy_gate_score(query, text_fn(hit))
        if fuzzy_score < min_fuzzy_score:
            continue
        gated.append(score_fn(hit, fuzzy_score))
    gated.sort(key=lambda item: item.score, reverse=True)  # type: ignore[attr-defined]
    return gated


def build_alignment_snippet(
        content: str,
        query: str,
        snippet_max_chars: int,
) -> str | None:
    if snippet_max_chars <= 0 or len(content) <= snippet_max_chars:
        return None
    alignment = fuzz.partial_ratio_alignment(query, content)
    match_start = alignment.dest_start
    match_end = alignment.dest_end
    if len(content) - match_start >= snippet_max_chars:
        start = match_start
        end = start + snippet_max_chars
    else:
        end = len(content)
        start = max(match_start, end - snippet_max_chars)
    snippet = content[start:end]
    if start > 0:
        snippet = "..." + snippet
    if end < len(content):
        snippet = snippet + "..."
    return snippet


def best_chunk_uuid_by_fuzzy(
        query: str,
        chunk_contents: dict[str, str],
        *,
        fallback_order: list[str],
) -> str:
    if not fallback_order:
        raise ValueError("fallback_order must not be empty")
    best_uuid = fallback_order[0]
    best_score = fuzzy_token_set_score(query, chunk_contents.get(best_uuid, ""))
    for chunk_uuid in fallback_order[1:]:
        score = fuzzy_token_set_score(query, chunk_contents.get(chunk_uuid, ""))
        if score > best_score:
            best_score = score
            best_uuid = chunk_uuid
    return best_uuid

import re
from agentmem.graph.utils import node_to_dict
from agentmem.models.chunk import Chunk
from agentmem.models.document import Document
from agentmem.models.search import ChunkHit
from agentmem.search.citation import format_source_citation
from agentmem.search.lucene import escape_lucene_query
from neo4j import AsyncSession

_SNIPPET_STOPWORDS = frozenset({
    "a", "an", "and", "at", "for", "in", "of", "on", "or", "the", "to", "with",
    "team", "bio",
})
_TOKEN_SPLIT_RE = re.compile(r"\W+")
_WORD_BOUNDARY_CACHE: dict[str, re.Pattern[str]] = {}


def _word_boundary_pattern(token: str) -> re.Pattern[str]:
    cached = _WORD_BOUNDARY_CACHE.get(token)
    if cached is None:
        cached = re.compile(r"(?<!\w)" + re.escape(token) + r"(?!\w)")
        _WORD_BOUNDARY_CACHE[token] = cached
    return cached


def _word_boundary_positions(lowered_content: str, token: str) -> list[int]:
    return [match.start() for match in _word_boundary_pattern(token).finditer(lowered_content)]


def _query_tokens(query: str) -> list[str]:
    return [token for token in _TOKEN_SPLIT_RE.split(query.lower()) if token]


def _token_anchor_score(token: str, occurrence_count: int) -> float:
    if token in _SNIPPET_STOPWORDS:
        return -1.0
    return len(token) * 10.0 + 100.0 / max(occurrence_count, 1)


def _pick_anchor_position(
        lowered_content: str,
        tokens: list[str],
        *,
        snippet_max_chars: int,
) -> int:
    token_matches: dict[str, list[int]] = {}
    for token in tokens:
        if token in _SNIPPET_STOPWORDS:
            continue
        positions = _word_boundary_positions(lowered_content, token)
        if positions:
            token_matches[token] = positions

    if not token_matches:
        return 0

    half = snippet_max_chars // 2
    candidates = {positions[0] for positions in token_matches.values()}
    best_position = 0
    best_cluster_score = -1.0

    for anchor in candidates:
        window_start = max(0, anchor - half)
        window_end = anchor + half
        cluster_score = 0.0
        for token, positions in token_matches.items():
            if any(window_start <= position < window_end for position in positions):
                cluster_score += _token_anchor_score(token, len(positions))
        if cluster_score > best_cluster_score:
            best_cluster_score = cluster_score
            best_position = anchor

    return best_position


def _paragraph_aligned_start(content: str, anchor: int, snippet_max_chars: int) -> int:
    lookback = min(snippet_max_chars // 2, anchor)
    region_start = anchor - lookback
    paragraph_break = content.rfind("\n\n", region_start, anchor)
    if paragraph_break >= 0:
        return paragraph_break + 2
    return max(0, anchor - lookback // 4)


def _build_snippet(content: str, query: str, snippet_max_chars: int) -> str | None:
    if snippet_max_chars <= 0 or len(content) <= snippet_max_chars:
        return None
    lowered_content = content.lower()
    tokens = _query_tokens(query)
    anchor = _pick_anchor_position(
        lowered_content,
        tokens,
        snippet_max_chars=snippet_max_chars,
    )
    start = _paragraph_aligned_start(content, anchor, snippet_max_chars)
    end = min(len(content), start + snippet_max_chars)
    snippet = content[start:end]
    if start > 0:
        snippet = "..." + snippet
    if end < len(content):
        snippet = snippet + "..."
    return snippet


async def search_chunks(
        session: AsyncSession,
        *,
        tenant_id: str,
        query: str,
        limit: int,
        snippet_max_chars: int,
        allowed_chunk_uuids: frozenset[str] | None = None,
) -> list[ChunkHit]:
    params: dict[str, object] = {
        "search_query": escape_lucene_query(query),
        "tenant_id": tenant_id,
        "limit": limit,
    }
    allowed_clause = ""
    if allowed_chunk_uuids is not None:
        params["allowed_chunk_uuids"] = list(allowed_chunk_uuids)
        allowed_clause = "AND c.uuid IN $allowed_chunk_uuids"

    result = await session.run(
        f"""
        CALL db.index.fulltext.queryNodes('chunk_content', $search_query)
        YIELD node AS c, score
        WHERE c.tenant_id = $tenant_id
        {allowed_clause}
        MATCH (d:Document {{tenant_id: $tenant_id}})-[:HAS_CHUNK]->(c)
        RETURN c, d, score
        ORDER BY score DESC
        LIMIT $limit
        """,
        params,
    )
    records = await result.data()
    hits: list[ChunkHit] = []
    for record in records:
        chunk = Chunk.model_validate(node_to_dict(record["c"]))
        document = Document.model_validate(node_to_dict(record["d"]))
        content = chunk.content
        snippet = _build_snippet(content, query, snippet_max_chars)
        hits.append(
            ChunkHit(
                chunk_uuid=chunk.uuid,
                content=content if snippet_max_chars == 0 or snippet is None else content,
                snippet=snippet,
                score=float(record["score"]),
                matched_via=["fulltext"],
                citation=format_source_citation(document, chunk),
            ),
        )
    return hits


async def fts_scores_for_chunks(
        session: AsyncSession,
        *,
        tenant_id: str,
        query: str,
        chunk_uuids: list[str],
) -> dict[str, float]:
    if not chunk_uuids:
        return {}
    result = await session.run(
        """
        CALL db.index.fulltext.queryNodes('chunk_content', $search_query)
        YIELD node AS c, score
        WHERE c.tenant_id = $tenant_id
          AND c.uuid IN $chunk_uuids
        RETURN c.uuid AS chunk_uuid, score
        """,
        search_query=query,
        tenant_id=tenant_id,
        chunk_uuids=chunk_uuids,
    )
    records = await result.data()
    return {record["chunk_uuid"]: float(record["score"]) for record in records}

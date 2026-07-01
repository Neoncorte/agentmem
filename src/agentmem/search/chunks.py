import re
from agentmem.graph.utils import node_to_dict
from agentmem.models.chunk import Chunk
from agentmem.models.document import Document
from agentmem.models.search import ChunkHit
from agentmem.search.citation import format_source_citation
from neo4j import AsyncSession


def _build_snippet(content: str, query: str, snippet_max_chars: int) -> str | None:
    if snippet_max_chars <= 0 or len(content) <= snippet_max_chars:
        return None
    lowered_content = content.lower()
    tokens = [token for token in re.split(r"\W+", query.lower()) if token]
    position = 0
    for token in tokens:
        idx = lowered_content.find(token)
        if idx >= 0:
            position = idx
            break
    half = snippet_max_chars // 2
    start = max(0, position - half)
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
        "search_query": query,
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

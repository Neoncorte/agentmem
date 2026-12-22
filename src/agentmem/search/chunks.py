from neo4j import AsyncSession

from agentmem.graph.schema import CHUNK_SEARCH_FIELD_COUNT
from agentmem.graph.utils import node_to_dict
from agentmem.models.chunk import Chunk
from agentmem.models.document import Document
from agentmem.models.search import ChunkHit
from agentmem.search.citation import format_source_citation
from agentmem.search.fuzzy import (
    build_alignment_snippet,
    fuzzy_token_set_score,
)
from agentmem.search.lucene import build_fulltext_query


async def search_chunks(
    session: AsyncSession,
    *,
    tenant_id: str,
    query: str,
    limit: int,
    snippet_max_chars: int,
    min_fuzzy_score: float,
    allowed_chunk_uuids: frozenset[str] | None = None,
) -> list[ChunkHit]:
    params: dict[str, object] = {
        "search_query": build_fulltext_query(query, field_count=CHUNK_SEARCH_FIELD_COUNT),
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
        fuzzy_score = fuzzy_token_set_score(query, content)
        if fuzzy_score < min_fuzzy_score:
            continue
        snippet = build_alignment_snippet(content, query, snippet_max_chars)
        hits.append(
            ChunkHit(
                chunk_uuid=chunk.uuid,
                content=content,
                snippet=snippet,
                score=fuzzy_score,
                matched_via=["fulltext"],
                citation=format_source_citation(document, chunk),
            ),
        )
    hits.sort(key=lambda hit: hit.score, reverse=True)
    return hits

from agentmem.config import MIN_VECTOR_SCORE
from agentmem.graph.utils import node_to_dict
from agentmem.models.search import (
    EntityHit,
    EntitySummary,
)
from agentmem.search.lucene import escape_lucene_query
from agentmem.search.merge import (
    cap_list,
    filter_vector_channel,
    merge_hybrid_hits,
)
from dataclasses import dataclass
from neo4j import AsyncSession


@dataclass(frozen=True)
class _EntityChannelHit:
    uuid: str
    canonical_name: str
    qualifier: str
    summary: str
    entity_type: str | None
    score: float


def _entity_allowed_clause(allowed_chunk_uuids: frozenset[str] | None) -> str:
    if allowed_chunk_uuids is None:
        return ""
    return """
        AND (
            EXISTS {
                MATCH (c:Chunk {tenant_id: $tenant_id})-[:MENTIONS]->(e)
                WHERE c.uuid IN $allowed_chunk_uuids
            }
            OR EXISTS {
                MATCH (e)-[r:RELATES_TO {tenant_id: $tenant_id}]-(:Entity)
                WHERE ANY(chunk_uuid IN r.source_chunk_uuids
                          WHERE chunk_uuid IN $allowed_chunk_uuids)
            }
        )
    """


async def _entity_fts_hits(
        session: AsyncSession,
        *,
        tenant_id: str,
        query: str,
        limit: int,
        allowed_chunk_uuids: frozenset[str] | None,
) -> list[_EntityChannelHit]:
    params: dict[str, object] = {
        "search_query": escape_lucene_query(query),
        "tenant_id": tenant_id,
        "limit": limit,
    }
    if allowed_chunk_uuids is not None:
        params["allowed_chunk_uuids"] = list(allowed_chunk_uuids)

    result = await session.run(
        f"""
        CALL db.index.fulltext.queryNodes('entity_search', $search_query)
        YIELD node AS e, score
        WHERE e.tenant_id = $tenant_id
        {_entity_allowed_clause(allowed_chunk_uuids)}
        RETURN e, score
        ORDER BY score DESC
        LIMIT $limit
        """,
        params,
    )
    records = await result.data()
    hits: list[_EntityChannelHit] = []
    for record in records:
        data = node_to_dict(record["e"])
        hits.append(
            _EntityChannelHit(
                uuid=data["uuid"],
                canonical_name=data["canonical_name"],
                qualifier=data.get("qualifier") or "",
                summary=data.get("summary") or "",
                entity_type=data.get("entity_type"),
                score=float(record["score"]),
            ),
        )
    return hits


async def _entity_vector_hits(
        session: AsyncSession,
        *,
        tenant_id: str,
        query_embedding: list[float],
        limit: int,
        allowed_chunk_uuids: frozenset[str] | None,
) -> list[_EntityChannelHit]:
    params: dict[str, object] = {
        "limit": limit,
        "query_embedding": query_embedding,
        "tenant_id": tenant_id,
    }
    if allowed_chunk_uuids is not None:
        params["allowed_chunk_uuids"] = list(allowed_chunk_uuids)

    result = await session.run(
        f"""
        CALL db.index.vector.queryNodes('entity_name_embedding', $limit, $query_embedding)
        YIELD node AS e, score
        WHERE e.tenant_id = $tenant_id
        {_entity_allowed_clause(allowed_chunk_uuids)}
        RETURN e, score
        ORDER BY score DESC
        """,
        params,
    )
    records = await result.data()
    hits: list[_EntityChannelHit] = []
    for record in records:
        data = node_to_dict(record["e"])
        hits.append(
            _EntityChannelHit(
                uuid=data["uuid"],
                canonical_name=data["canonical_name"],
                qualifier=data.get("qualifier") or "",
                summary=data.get("summary") or "",
                entity_type=data.get("entity_type"),
                score=float(record["score"]),
            ),
        )
    return hits


def _entity_hit_from_channel(
        hit: _EntityChannelHit,
        score: float,
        matched_via: list[str],
        *,
        vector_score: float | None = None,
) -> EntityHit:
    return EntityHit(
        entity=EntitySummary(
            uuid=hit.uuid,
            canonical_name=hit.canonical_name,
            qualifier=hit.qualifier,
            summary=hit.summary,
            entity_type=hit.entity_type,
        ),
        score=score,
        matched_via=matched_via,
        vector_score=vector_score,
    )


async def search_entities_hybrid(
        session: AsyncSession,
        *,
        tenant_id: str,
        query: str,
        query_embedding: list[float],
        limit: int,
        allowed_chunk_uuids: frozenset[str] | None = None,
) -> list[EntityHit]:
    fts_hits = await _entity_fts_hits(
        session,
        tenant_id=tenant_id,
        query=query,
        limit=limit,
        allowed_chunk_uuids=allowed_chunk_uuids,
    )
    vector_hits = await _entity_vector_hits(
        session,
        tenant_id=tenant_id,
        query_embedding=query_embedding,
        limit=limit,
        allowed_chunk_uuids=allowed_chunk_uuids,
    )
    merged, filtered_vector_hits = merge_hybrid_hits(
        fts_hits,
        vector_hits,
        key_fn=lambda hit: hit.uuid,
        fts_score_fn=lambda hit: hit.score,
        vector_score_fn=lambda hit: hit.score,
    )
    vector_scores = {hit.uuid: hit.score for hit in filtered_vector_hits}

    return cap_list(
        [
            _entity_hit_from_channel(
                hit,
                score,
                matched_via,
                vector_score=vector_scores.get(hit.uuid),
            )
            for hit, score, matched_via in merged
        ],
        limit,
    )


async def search_entities(
        session: AsyncSession,
        *,
        tenant_id: str,
        query_embedding: list[float],
        limit: int,
) -> list[EntityHit]:
    """Vector-only entity search (legacy); prefer search_entities_hybrid."""
    vector_hits = await _entity_vector_hits(
        session,
        tenant_id=tenant_id,
        query_embedding=query_embedding,
        limit=limit,
    )
    vector_hits = filter_vector_channel(
        vector_hits,
        score_fn=lambda hit: hit.score,
        min_score=MIN_VECTOR_SCORE,
    )
    return [
        _entity_hit_from_channel(hit, hit.score, ["vector"], vector_score=hit.score)
        for hit in vector_hits
    ]

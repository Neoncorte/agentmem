from dataclasses import dataclass

from neo4j import AsyncSession

from agentmem.graph.schema import ENTITY_SEARCH_FIELD_COUNT
from agentmem.graph.utils import node_to_dict
from agentmem.models.search import (
    EntityHit,
    EntitySummary,
)
from agentmem.search.fuzzy import entity_text_for_fuzzy
from agentmem.search.hybrid_rank import (
    HybridCandidate,
    HybridRankConfig,
    rank_hybrid_candidates,
    union_channel_candidates,
)
from agentmem.search.lucene import build_fulltext_query


@dataclass(frozen=True)
class _EntityChannelHit:
    uuid: str
    canonical_name: str
    aliases: tuple[str, ...]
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


def _channel_hit_from_node(data: dict[str, object], lucene_score: float) -> _EntityChannelHit:
    aliases_raw = data.get("aliases")
    aliases = tuple(aliases_raw) if isinstance(aliases_raw, list) else ()
    return _EntityChannelHit(
        uuid=str(data["uuid"]),
        canonical_name=str(data["canonical_name"]),
        aliases=aliases,
        qualifier=str(data.get("qualifier") or ""),
        summary=str(data.get("summary") or ""),
        entity_type=data.get("entity_type") if isinstance(data.get("entity_type"), str) else None,
        score=lucene_score,
    )


async def _entity_fts_hits(
    session: AsyncSession,
    *,
    tenant_id: str,
    query: str,
    limit: int,
    allowed_chunk_uuids: frozenset[str] | None,
) -> list[_EntityChannelHit]:
    params: dict[str, object] = {
        "search_query": build_fulltext_query(query, field_count=ENTITY_SEARCH_FIELD_COUNT),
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
    return [
        _channel_hit_from_node(node_to_dict(record["e"]), float(record["score"]))
        for record in records
    ]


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
    return [
        _channel_hit_from_node(node_to_dict(record["e"]), float(record["score"]))
        for record in records
    ]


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
    fts_by_uuid = {hit.uuid: hit for hit in fts_hits}
    vector_by_uuid = {hit.uuid: hit for hit in vector_hits}
    candidates = union_channel_candidates(
        fts=[
            HybridCandidate(
                key=hit.uuid,
                text=entity_text_for_fuzzy(
                    canonical_name=hit.canonical_name,
                    aliases=list(hit.aliases),
                    qualifier=hit.qualifier,
                    summary=hit.summary,
                ),
                bm25_score=hit.score,
            )
            for hit in fts_hits
        ],
        vector=[
            HybridCandidate(
                key=hit.uuid,
                text=entity_text_for_fuzzy(
                    canonical_name=hit.canonical_name,
                    aliases=list(hit.aliases),
                    qualifier=hit.qualifier,
                    summary=hit.summary,
                ),
                vector_score=hit.score,
            )
            for hit in vector_hits
        ],
    )
    ranked = rank_hybrid_candidates(
        query,
        candidates,
        HybridRankConfig(limit=limit),
    )

    results: list[EntityHit] = []
    for uuid, score, matched_via in ranked:
        channel_hit = fts_by_uuid.get(uuid) or vector_by_uuid[uuid]
        vector_hit = vector_by_uuid.get(uuid)
        results.append(
            _entity_hit_from_channel(
                channel_hit,
                score,
                matched_via,
                vector_score=vector_hit.score if vector_hit is not None else None,
            ),
        )
    return results

from agentmem.graph.utils import node_to_dict
from agentmem.models.search import (
    EntityHit,
    EntitySummary,
)
from agentmem.search.fuzzy import (
    entity_text_for_fuzzy,
    gate_and_sort_fts_by_fuzzy,
)
from agentmem.search.lucene import escape_lucene_query
from agentmem.search.merge import (
    cap_list,
    merge_hybrid_hits,
)
from dataclasses import (
    dataclass,
    replace,
)
from neo4j import AsyncSession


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
        min_fuzzy_score: float,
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
    hits = [
        _channel_hit_from_node(node_to_dict(record["e"]), float(record["score"]))
        for record in records
    ]
    return gate_and_sort_fts_by_fuzzy(
        hits,
        query=query,
        text_fn=lambda hit: entity_text_for_fuzzy(
            canonical_name=hit.canonical_name,
            aliases=list(hit.aliases),
            qualifier=hit.qualifier,
            summary=hit.summary,
        ),
        min_fuzzy_score=min_fuzzy_score,
        score_fn=lambda hit, fs: replace(hit, score=fs),
    )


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
        min_fuzzy_score: float,
) -> list[EntityHit]:
    fts_hits = await _entity_fts_hits(
        session,
        tenant_id=tenant_id,
        query=query,
        limit=limit,
        allowed_chunk_uuids=allowed_chunk_uuids,
        min_fuzzy_score=min_fuzzy_score,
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

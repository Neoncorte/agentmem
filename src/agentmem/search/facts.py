from agentmem.graph.utils import (
    node_to_dict,
    relationship_to_dict,
)
from agentmem.models.chunk import Chunk
from agentmem.models.document import Document
from agentmem.models.search import (
    EntitySummary,
    FactHit,
    SourceCitation,
)
from agentmem.search.citation import format_source_citation
from agentmem.search.hybrid_rank import (
    HybridCandidate,
    HybridRankConfig,
    rank_hybrid_candidates,
    union_channel_candidates,
)
from agentmem.search.lucene import escape_lucene_query
from dataclasses import dataclass
from neo4j import AsyncSession


@dataclass(frozen=True)
class _FactChannelHit:
    fact_uuid: str
    fact: str
    score: float


async def _citation_for_chunk(
        session: AsyncSession,
        tenant_id: str,
        chunk_uuid: str,
) -> SourceCitation | None:
    result = await session.run(
        """
        MATCH (c:Chunk {uuid: $chunk_uuid, tenant_id: $tenant_id})
        MATCH (d:Document {uuid: c.document_uuid, tenant_id: $tenant_id})
        RETURN c, d
        """,
        chunk_uuid=chunk_uuid,
        tenant_id=tenant_id,
    )
    record = await result.single()
    if record is None:
        return None
    chunk = Chunk.model_validate(node_to_dict(record["c"]))
    document = Document.model_validate(node_to_dict(record["d"]))
    return format_source_citation(document, chunk)


def _fact_allowed_clause(allowed_chunk_uuids: frozenset[str] | None) -> str:
    if allowed_chunk_uuids is None:
        return ""
    return """
          AND ANY(chunk_uuid IN rel.source_chunk_uuids
                  WHERE chunk_uuid IN $allowed_chunk_uuids)
    """


async def _fact_fts_hits(
        session: AsyncSession,
        *,
        tenant_id: str,
        query: str,
        limit: int,
        allowed_chunk_uuids: frozenset[str] | None,
) -> list[_FactChannelHit]:
    params: dict[str, object] = {
        "search_query": escape_lucene_query(query),
        "tenant_id": tenant_id,
        "limit": limit,
    }
    if allowed_chunk_uuids is not None:
        params["allowed_chunk_uuids"] = list(allowed_chunk_uuids)

    result = await session.run(
        f"""
        CALL db.index.fulltext.queryRelationships('fact_search', $search_query)
        YIELD relationship AS rel, score
        WHERE rel.tenant_id = $tenant_id
        {_fact_allowed_clause(allowed_chunk_uuids)}
        RETURN rel.uuid AS fact_uuid, rel.fact AS fact, score
        ORDER BY score DESC
        LIMIT $limit
        """,
        params,
    )
    records = await result.data()
    return [
        _FactChannelHit(
            fact_uuid=record["fact_uuid"],
            fact=record["fact"],
            score=float(record["score"]),
        )
        for record in records
    ]


async def _fact_vector_hits(
        session: AsyncSession,
        *,
        tenant_id: str,
        query_embedding: list[float],
        limit: int,
        allowed_chunk_uuids: frozenset[str] | None,
) -> list[_FactChannelHit]:
    params: dict[str, object] = {
        "limit": limit,
        "query_embedding": query_embedding,
        "tenant_id": tenant_id,
    }
    if allowed_chunk_uuids is not None:
        params["allowed_chunk_uuids"] = list(allowed_chunk_uuids)

    result = await session.run(
        f"""
        CALL db.index.vector.queryRelationships('fact_embedding', $limit, $query_embedding)
        YIELD relationship AS rel, score
        WHERE rel.tenant_id = $tenant_id
        {_fact_allowed_clause(allowed_chunk_uuids)}
        RETURN rel.uuid AS fact_uuid, rel.fact AS fact, score
        ORDER BY score DESC
        """,
        params,
    )
    records = await result.data()
    return [
        _FactChannelHit(
            fact_uuid=record["fact_uuid"],
            fact=record["fact"],
            score=float(record["score"]),
        )
        for record in records
    ]


async def hydrate_fact_hit(
        session: AsyncSession,
        *,
        tenant_id: str,
        fact_uuid: str,
        score: float,
        matched_via: list[str],
        vector_score: float | None = None,
) -> FactHit | None:
    return await _hydrate_fact_hit(
        session,
        tenant_id=tenant_id,
        fact_uuid=fact_uuid,
        score=score,
        matched_via=matched_via,
        vector_score=vector_score,
    )


async def _hydrate_fact_hit(
        session: AsyncSession,
        *,
        tenant_id: str,
        fact_uuid: str,
        score: float,
        matched_via: list[str],
        vector_score: float | None = None,
) -> FactHit | None:
    fact_result = await session.run(
        """
        MATCH (a:Entity {tenant_id: $tenant_id})
              -[r:RELATES_TO {uuid: $fact_uuid, tenant_id: $tenant_id}]
              ->(b:Entity {tenant_id: $tenant_id})
        RETURN r, a, b
        """,
        tenant_id=tenant_id,
        fact_uuid=fact_uuid,
    )
    record = await fact_result.single()
    if record is None:
        return None
    rel = relationship_to_dict(record["r"])
    source_data = node_to_dict(record["a"])
    target_data = node_to_dict(record["b"])
    source_chunks = rel.get("source_chunk_uuids") or []
    citation: SourceCitation
    if source_chunks:
        found = await _citation_for_chunk(session, tenant_id, source_chunks[0])
        citation = found or SourceCitation(
            document_uuid="",
            document_title=None,
            source_type="file",
            source_actor=None,
            chunk_uuid=source_chunks[0],
            chunk_index=0,
            chunk_total=1,
            label=source_chunks[0],
        )
    else:
        citation = SourceCitation(
            document_uuid="",
            document_title=None,
            source_type="file",
            source_actor=None,
            chunk_uuid="",
            chunk_index=0,
            chunk_total=1,
            label="",
        )
    return FactHit(
        fact_uuid=rel["uuid"],
        fact=rel["fact"],
        predicate=rel["predicate"],
        source_entity=EntitySummary(
            uuid=source_data["uuid"],
            canonical_name=source_data["canonical_name"],
            qualifier=source_data.get("qualifier") or "",
            summary=source_data.get("summary") or "",
            entity_type=source_data.get("entity_type"),
        ),
        target_entity=EntitySummary(
            uuid=target_data["uuid"],
            canonical_name=target_data["canonical_name"],
            qualifier=target_data.get("qualifier") or "",
            summary=target_data.get("summary") or "",
            entity_type=target_data.get("entity_type"),
        ),
        score=score,
        matched_via=matched_via,
        vector_score=vector_score,
        source=citation,
        source_chunk=None,
    )


async def search_facts_hybrid(
        session: AsyncSession,
        *,
        tenant_id: str,
        query: str,
        query_embedding: list[float],
        limit: int,
        allowed_chunk_uuids: frozenset[str] | None = None,
) -> list[FactHit]:
    fetch_limit = limit
    fts_hits = await _fact_fts_hits(
        session,
        tenant_id=tenant_id,
        query=query,
        limit=fetch_limit,
        allowed_chunk_uuids=allowed_chunk_uuids,
    )
    vector_hits = await _fact_vector_hits(
        session,
        tenant_id=tenant_id,
        query_embedding=query_embedding,
        limit=fetch_limit,
        allowed_chunk_uuids=allowed_chunk_uuids,
    )
    candidates = union_channel_candidates(
        fts=[
            HybridCandidate(
                key=hit.fact_uuid,
                text=hit.fact,
                bm25_score=hit.score,
            )
            for hit in fts_hits
        ],
        vector=[
            HybridCandidate(
                key=hit.fact_uuid,
                text=hit.fact,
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
    vector_scores = {
        uid: c.vector_score
        for uid, c in candidates.items()
        if c.vector_score is not None
    }

    hits: list[FactHit] = []
    for fact_uuid, score, matched_via in ranked:
        hydrated = await _hydrate_fact_hit(
            session,
            tenant_id=tenant_id,
            fact_uuid=fact_uuid,
            score=score,
            matched_via=matched_via,
            vector_score=vector_scores.get(fact_uuid),
        )
        if hydrated is not None:
            hits.append(hydrated)
    return hits

from agentmem.graph.utils import node_to_dict
from agentmem.models.chunk import Chunk
from agentmem.models.document import Document
from agentmem.models.search import (
    ChunkHit,
    EntityHit,
    FactHit,
)
from agentmem.search.citation import format_source_citation
from agentmem.search.fuzzy import (
    best_chunk_uuid_by_fuzzy,
    build_alignment_snippet,
    fuzzy_token_set_score,
)
from neo4j import AsyncSession


async def load_chunk_contents(
        session: AsyncSession,
        *,
        tenant_id: str,
        chunk_uuids: list[str],
) -> dict[str, str]:
    if not chunk_uuids:
        return {}
    result = await session.run(
        """
        UNWIND $chunk_uuids AS chunk_uuid
        MATCH (c:Chunk {uuid: chunk_uuid, tenant_id: $tenant_id})
        RETURN c.uuid AS chunk_uuid, c.content AS content
        """,
        chunk_uuids=chunk_uuids,
        tenant_id=tenant_id,
    )
    records = await result.data()
    return {record["chunk_uuid"]: record["content"] for record in records}


async def _entity_provenance_chunk_uuids(
        session: AsyncSession,
        *,
        tenant_id: str,
        entity_uuid: str,
) -> list[str]:
    mention_result = await session.run(
        """
        MATCH (c:Chunk {tenant_id: $tenant_id})-[:MENTIONS]->(e:Entity {uuid: $entity_uuid, tenant_id: $tenant_id})
        RETURN collect(DISTINCT c.uuid) AS chunk_uuids
        """,
        entity_uuid=entity_uuid,
        tenant_id=tenant_id,
    )
    mention_record = await mention_result.single()
    mention_uuids = mention_record["chunk_uuids"] if mention_record else []

    fact_result = await session.run(
        """
        MATCH (e:Entity {uuid: $entity_uuid, tenant_id: $tenant_id})
              -[r:RELATES_TO {tenant_id: $tenant_id}]-(:Entity)
        RETURN r.source_chunk_uuids AS source_chunk_uuids
        """,
        entity_uuid=entity_uuid,
        tenant_id=tenant_id,
    )
    fact_records = await fact_result.data()
    fact_uuids: list[str] = []
    for record in fact_records:
        fact_uuids.extend(record.get("source_chunk_uuids") or [])

    combined: list[str] = []
    seen: set[str] = set()
    for chunk_uuid in mention_uuids + fact_uuids:
        if chunk_uuid and chunk_uuid not in seen:
            seen.add(chunk_uuid)
            combined.append(chunk_uuid)
    return combined


async def _fact_source_chunk_uuids(
        session: AsyncSession,
        *,
        tenant_id: str,
        fact_uuid: str,
        fallback_chunk_uuid: str = "",
) -> list[str]:
    fact_result = await session.run(
        """
        MATCH ()-[r:RELATES_TO {uuid: $fact_uuid, tenant_id: $tenant_id}]->()
        RETURN r.source_chunk_uuids AS source_chunk_uuids
        """,
        fact_uuid=fact_uuid,
        tenant_id=tenant_id,
    )
    record = await fact_result.single()
    source_chunks = record["source_chunk_uuids"] or [] if record else []
    if not source_chunks and fallback_chunk_uuid:
        source_chunks = [fallback_chunk_uuid]
    return source_chunks


async def _build_source_chunk_hit(
        session: AsyncSession,
        *,
        tenant_id: str,
        chunk_uuid: str,
        query: str,
        snippet_max_chars: int,
        score: float,
        matched_via: list[str],
) -> ChunkHit | None:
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
    content = chunk.content
    snippet = build_alignment_snippet(content, query, snippet_max_chars)
    return ChunkHit(
        chunk_uuid=chunk.uuid,
        content=content if snippet_max_chars == 0 or snippet is None else content,
        snippet=snippet,
        score=score,
        matched_via=matched_via,
        citation=format_source_citation(document, chunk),
    )


async def materialize_entity_hits(
        session: AsyncSession,
        *,
        tenant_id: str,
        query: str,
        entity_hits: list[EntityHit],
        snippet_max_chars: int,
) -> list[tuple[ChunkHit, int]]:
    materialized: list[tuple[ChunkHit, int]] = []
    for rank, hit in enumerate(entity_hits, start=1):
        provenance = await _entity_provenance_chunk_uuids(
            session,
            tenant_id=tenant_id,
            entity_uuid=hit.entity.uuid,
        )
        if not provenance:
            continue
        contents = await load_chunk_contents(
            session,
            tenant_id=tenant_id,
            chunk_uuids=provenance,
        )
        best_uuid = best_chunk_uuid_by_fuzzy(
            query,
            contents,
            fallback_order=provenance,
        )
        matched_via = list(dict.fromkeys(hit.matched_via + ["entity_provenance"]))
        chunk_hit = await _build_source_chunk_hit(
            session,
            tenant_id=tenant_id,
            chunk_uuid=best_uuid,
            query=query,
            snippet_max_chars=snippet_max_chars,
            score=hit.score,
            matched_via=matched_via,
        )
        if chunk_hit is not None:
            materialized.append((chunk_hit, rank))
    return materialized


async def materialize_fact_hits(
        session: AsyncSession,
        *,
        tenant_id: str,
        query: str,
        fact_hits: list[FactHit],
        snippet_max_chars: int,
) -> list[tuple[ChunkHit, int]]:
    materialized: list[tuple[ChunkHit, int]] = []
    for rank, hit in enumerate(fact_hits, start=1):
        source_chunks = await _fact_source_chunk_uuids(
            session,
            tenant_id=tenant_id,
            fact_uuid=hit.fact_uuid,
            fallback_chunk_uuid=hit.source.chunk_uuid,
        )
        if not source_chunks:
            continue
        contents = await load_chunk_contents(
            session,
            tenant_id=tenant_id,
            chunk_uuids=source_chunks,
        )
        best_uuid = best_chunk_uuid_by_fuzzy(
            query,
            contents,
            fallback_order=source_chunks,
        )
        matched_via = list(dict.fromkeys(hit.matched_via + ["fact_provenance"]))
        chunk_hit = await _build_source_chunk_hit(
            session,
            tenant_id=tenant_id,
            chunk_uuid=best_uuid,
            query=query,
            snippet_max_chars=snippet_max_chars,
            score=hit.score,
            matched_via=matched_via,
        )
        if chunk_hit is not None:
            materialized.append((chunk_hit, rank))
    return materialized


async def populate_fact_source_chunks(
        session: AsyncSession,
        *,
        tenant_id: str,
        query: str,
        fact_hits: list[FactHit],
        snippet_max_chars: int,
) -> list[FactHit]:
    populated: list[FactHit] = []
    for hit in fact_hits:
        source_chunks = await _fact_source_chunk_uuids(
            session,
            tenant_id=tenant_id,
            fact_uuid=hit.fact_uuid,
            fallback_chunk_uuid=hit.source.chunk_uuid,
        )
        if not source_chunks:
            populated.append(hit)
            continue
        contents = await load_chunk_contents(
            session,
            tenant_id=tenant_id,
            chunk_uuids=source_chunks,
        )
        best_uuid = best_chunk_uuid_by_fuzzy(
            query,
            contents,
            fallback_order=source_chunks,
        )
        chunk_score = fuzzy_token_set_score(query, contents.get(best_uuid, ""))
        matched_via = list(dict.fromkeys(hit.matched_via + ["fact_provenance"]))
        source_chunk = await _build_source_chunk_hit(
            session,
            tenant_id=tenant_id,
            chunk_uuid=best_uuid,
            query=query,
            snippet_max_chars=snippet_max_chars,
            score=chunk_score,
            matched_via=matched_via,
        )
        populated.append(hit.model_copy(update={"source_chunk": source_chunk}))
    return populated

import time
from agentmem.clients.protocols import EmbedderClient
from agentmem.graph.driver import GraphSessionFactory
from agentmem.graph.prefilter import (
    filters_require_pre_filter,
    resolve_allowed_chunk_uuids,
)
from agentmem.models.common import require_tenant_id
from agentmem.models.search import (
    SearchFilters,
    SearchResults,
    SearchScope,
)
from agentmem.search.chunks import search_chunks
from agentmem.search.entities import search_entities_hybrid
from agentmem.search.facts import search_facts_hybrid
from agentmem.search.materialize import (
    materialize_entity_hits,
    materialize_fact_hits,
)
from agentmem.search.merge import merge_chunk_hits
from agentmem.search.scope import resolve_search_scope


async def search(
        graph: GraphSessionFactory,
        embedder_client: EmbedderClient,
        query: str,
        *,
        tenant_id: str,
        limit: int = 20,
        filters: SearchFilters | None = None,
        search_scope: list[SearchScope] | None = None,
        center_entity_uuid: str | None = None,
        expand_adjacent_chunks: bool = False,
        snippet_max_chars: int = 400,
) -> SearchResults:
    del center_entity_uuid, expand_adjacent_chunks

    tenant_id = require_tenant_id(tenant_id)
    scopes = resolve_search_scope(search_scope)
    started = time.perf_counter()

    allowed_chunk_uuids: frozenset[str] | None = None
    if filters is not None and filters_require_pre_filter(filters):
        async with graph.session() as session:
            allowed = await resolve_allowed_chunk_uuids(
                session,
                tenant_id=tenant_id,
                filters=filters,
            )
        if not allowed:
            return SearchResults(
                chunks=[],
                facts=[],
                entities=[],
                total_candidates=0,
                latency_ms=(time.perf_counter() - started) * 1000,
            )
        allowed_chunk_uuids = allowed

    query_embedding: list[float] | None = None
    if "entities" in scopes or "facts" in scopes:
        query_embedding = (await embedder_client.embed([query]))[0]

    chunk_hits = []
    entity_hits = []
    fact_hits = []
    materialized_chunks = []

    async with graph.session() as session:
        if "chunks" in scopes:
            chunk_hits = await search_chunks(
                session,
                tenant_id=tenant_id,
                query=query,
                limit=limit,
                snippet_max_chars=snippet_max_chars,
                allowed_chunk_uuids=allowed_chunk_uuids,
            )
        if "entities" in scopes and query_embedding is not None:
            entity_hits = await search_entities_hybrid(
                session,
                tenant_id=tenant_id,
                query=query,
                query_embedding=query_embedding,
                limit=limit,
                allowed_chunk_uuids=allowed_chunk_uuids,
            )
            materialized_chunks.extend(
                await materialize_entity_hits(
                    session,
                    tenant_id=tenant_id,
                    query=query,
                    entity_hits=entity_hits,
                    snippet_max_chars=snippet_max_chars,
                ),
            )
        if "facts" in scopes and query_embedding is not None:
            fact_hits = await search_facts_hybrid(
                session,
                tenant_id=tenant_id,
                query=query,
                query_embedding=query_embedding,
                limit=limit,
                allowed_chunk_uuids=allowed_chunk_uuids,
            )
            materialized_chunks.extend(
                await materialize_fact_hits(
                    session,
                    tenant_id=tenant_id,
                    query=query,
                    fact_hits=fact_hits,
                    snippet_max_chars=snippet_max_chars,
                ),
            )

    all_chunks = merge_chunk_hits(chunk_hits, materialized_chunks)
    total = len(all_chunks) + len(entity_hits) + len(fact_hits)
    return SearchResults(
        chunks=all_chunks,
        facts=fact_hits,
        entities=entity_hits,
        total_candidates=total,
        latency_ms=(time.perf_counter() - started) * 1000,
    )

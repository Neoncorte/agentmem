import time
from agentmem.clients.protocols import EmbedderClient
from agentmem.graph.driver import GraphSessionFactory
from agentmem.models.common import require_tenant_id
from agentmem.models.search import (
    SearchFilters,
    SearchResults,
    SearchScope,
)
from agentmem.search.chunks import search_chunks
from agentmem.search.entities import search_entities
from agentmem.search.facts import search_facts
from agentmem.search.scope import resolve_search_scope
from datetime import datetime


async def search(
        graph: GraphSessionFactory,
        embedder_client: EmbedderClient,
        query: str,
        *,
        tenant_id: str,
        limit: int = 20,
        filters: SearchFilters | None = None,
        search_scope: list[SearchScope] | None = None,
        as_of: datetime | None = None,
        center_entity_uuid: str | None = None,
        expand_adjacent_chunks: bool = False,
        snippet_max_chars: int = 400,
) -> SearchResults:
    del filters, as_of, center_entity_uuid, expand_adjacent_chunks

    tenant_id = require_tenant_id(tenant_id)
    scopes = resolve_search_scope(search_scope)
    started = time.perf_counter()

    query_embedding: list[float] | None = None
    if "entities" in scopes or "facts" in scopes:
        query_embedding = (await embedder_client.embed([query]))[0]

    chunk_hits = []
    entity_hits = []
    fact_hits = []

    async with graph.session() as session:
        if "chunks" in scopes:
            chunk_hits = await search_chunks(
                session,
                tenant_id=tenant_id,
                query=query,
                limit=limit,
                snippet_max_chars=snippet_max_chars,
            )
        if "entities" in scopes and query_embedding is not None:
            entity_hits = await search_entities(
                session,
                tenant_id=tenant_id,
                query_embedding=query_embedding,
                limit=limit,
            )
        if "facts" in scopes and query_embedding is not None:
            fact_hits = await search_facts(
                session,
                tenant_id=tenant_id,
                query_embedding=query_embedding,
                limit=limit,
            )

    total = len(chunk_hits) + len(entity_hits) + len(fact_hits)
    return SearchResults(
        chunks=chunk_hits,
        facts=fact_hits,
        entities=entity_hits,
        total_candidates=total,
        latency_ms=(time.perf_counter() - started) * 1000,
    )

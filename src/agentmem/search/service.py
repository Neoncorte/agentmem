import time
from agentmem.clients.protocols import EmbedderClient
from agentmem.config import (
    DEFAULT_GRAPH_HOP_SEED_K,
    GRAPH_HOP_MAX_EDGES,
    MIN_FUZZY_SCORE,
    MIN_RRF_SCORE,
    RELATIVE_CUTOFF,
)
from agentmem.graph import facts as graph_facts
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
from agentmem.search.facts import (
    hydrate_fact_hit,
    search_facts_hybrid,
)
from agentmem.search.graph_hop import (
    compute_graph_edge_weights,
    merge_graph_facts,
    select_graph_seeds,
)
from agentmem.search.materialize import (
    materialize_entity_hits,
    materialize_fact_hits,
    populate_fact_source_chunks,
)
from agentmem.search.merge import (
    apply_list_cutoff,
    cap_list,
    cross_scope_rrf_chunks,
    merge_chunk_hits,
)
from agentmem.search.scope import (
    resolve_search_scope,
    validate_search_params,
)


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
        graph_hop_seed_k: int = DEFAULT_GRAPH_HOP_SEED_K,
        min_fuzzy_score: float | None = None,
        materialize_chunk_hits: bool = True,
) -> SearchResults:
    del center_entity_uuid, expand_adjacent_chunks

    tenant_id = require_tenant_id(tenant_id)
    effective_min_fuzzy = MIN_FUZZY_SCORE if min_fuzzy_score is None else min_fuzzy_score
    validate_search_params(
        limit=limit,
        graph_hop_seed_k=graph_hop_seed_k,
        min_fuzzy_score=min_fuzzy_score,
    )
    scopes = resolve_search_scope(search_scope)
    chunks_only = scopes == ["chunks"]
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

    async with graph.session() as session:
        chunk_hits = []
        entity_pool = []
        hybrid_fact_pool = []
        fact_pool = []

        if "chunks" in scopes:
            chunk_hits = await search_chunks(
                session,
                tenant_id=tenant_id,
                query=query,
                limit=limit,
                snippet_max_chars=snippet_max_chars,
                min_fuzzy_score=effective_min_fuzzy,
                allowed_chunk_uuids=allowed_chunk_uuids,
            )

        if "entities" in scopes and query_embedding is not None:
            entity_pool = await search_entities_hybrid(
                session,
                tenant_id=tenant_id,
                query=query,
                query_embedding=query_embedding,
                limit=limit,
                allowed_chunk_uuids=allowed_chunk_uuids,
                min_fuzzy_score=effective_min_fuzzy,
            )

        if "facts" in scopes and query_embedding is not None:
            hybrid_fact_pool = await search_facts_hybrid(
                session,
                tenant_id=tenant_id,
                query=query,
                query_embedding=query_embedding,
                limit=limit,
                allowed_chunk_uuids=allowed_chunk_uuids,
                min_fuzzy_score=effective_min_fuzzy,
            )
            fact_pool = hybrid_fact_pool

        weighted_edges = []
        graph_only_fact_uuids: set[str] = set()

        if (
                materialize_chunk_hits
                and "entities" in scopes
                and graph_hop_seed_k > 0
                and entity_pool
        ):
            seeds = select_graph_seeds(
                entity_pool,
                graph_hop_seed_k=graph_hop_seed_k,
                limit=limit,
            )
            if seeds:
                edges = await graph_facts.expand_incident_facts(
                    session,
                    tenant_id=tenant_id,
                    seed_entity_uuids=seeds,
                    max_edges=GRAPH_HOP_MAX_EDGES,
                    allowed_chunk_uuids=allowed_chunk_uuids,
                )
                fact_scores = {fact.fact_uuid: fact.score for fact in hybrid_fact_pool}
                seed_scores = {hit.entity.uuid: hit.score for hit in entity_pool}
                weighted_edges = compute_graph_edge_weights(
                    edges,
                    fact_scores=fact_scores,
                    seed_scores=seed_scores,
                )[:GRAPH_HOP_MAX_EDGES]

                hybrid_uuids = {fact.fact_uuid for fact in hybrid_fact_pool}
                edge_weights: dict[str, float] = {}
                for edge, weight in weighted_edges:
                    prev = edge_weights.get(edge.fact_uuid)
                    if prev is None or weight > prev:
                        edge_weights[edge.fact_uuid] = weight
                graph_hydrated = []
                seen_graph_uuids: set[str] = set()
                for edge, weight in weighted_edges:
                    if edge.fact_uuid in hybrid_uuids or edge.fact_uuid in seen_graph_uuids:
                        continue
                    seen_graph_uuids.add(edge.fact_uuid)
                    graph_only_fact_uuids.add(edge.fact_uuid)
                    hydrated = await hydrate_fact_hit(
                        session,
                        tenant_id=tenant_id,
                        fact_uuid=edge.fact_uuid,
                        score=weight,
                        matched_via=["graph_hop"],
                    )
                    if hydrated is not None:
                        graph_hydrated.append(hydrated)

                if graph_hydrated:
                    fact_pool = merge_graph_facts(
                        hybrid_fact_pool,
                        graph_hydrated,
                        edge_weights=edge_weights,
                    )

        total_candidates = (
                (len(chunk_hits) if "chunks" in scopes else 0)
                + (len(entity_pool) if "entities" in scopes else 0)
                + (len(fact_pool) if "facts" in scopes else 0)
        )

        if not materialize_chunk_hits:
            entities_out = (
                cap_list(
                    apply_list_cutoff(
                        entity_pool,
                        score_fn=lambda hit: hit.score,
                        min_rrf_score=MIN_RRF_SCORE,
                        relative_cutoff=RELATIVE_CUTOFF,
                        apply_absolute_floor=True,
                    ),
                    limit,
                )
                if "entities" in scopes
                else []
            )
            facts_out = (
                cap_list(
                    apply_list_cutoff(
                        fact_pool,
                        score_fn=lambda hit: hit.score,
                        min_rrf_score=MIN_RRF_SCORE,
                        relative_cutoff=RELATIVE_CUTOFF,
                        apply_absolute_floor=True,
                    ),
                    limit,
                )
                if "facts" in scopes
                else []
            )
            return SearchResults(
                chunks=[],
                facts=facts_out,
                entities=entities_out,
                total_candidates=total_candidates,
                latency_ms=(time.perf_counter() - started) * 1000,
            )

        entity_materialized = []
        hybrid_fact_materialized = []
        graph_materialized = []

        if "entities" in scopes:
            entity_materialized = await materialize_entity_hits(
                session,
                tenant_id=tenant_id,
                query=query,
                entity_hits=entity_pool,
                snippet_max_chars=snippet_max_chars,
            )

        if "facts" in scopes:
            hybrid_fact_materialized = await materialize_fact_hits(
                session,
                tenant_id=tenant_id,
                query=query,
                fact_hits=hybrid_fact_pool,
                snippet_max_chars=snippet_max_chars,
            )

        if graph_only_fact_uuids and weighted_edges:
            graph_fact_by_uuid = {
                fact.fact_uuid: fact
                for fact in fact_pool
                if fact.fact_uuid in graph_only_fact_uuids
            }
            graph_facts_ordered = []
            seen_ordered: set[str] = set()
            for edge, _weight in weighted_edges:
                fact = graph_fact_by_uuid.get(edge.fact_uuid)
                if fact is not None and fact.fact_uuid not in seen_ordered:
                    seen_ordered.add(fact.fact_uuid)
                    graph_facts_ordered.append(fact)
            graph_materialized = await materialize_fact_hits(
                session,
                tenant_id=tenant_id,
                query=query,
                fact_hits=graph_facts_ordered,
                snippet_max_chars=snippet_max_chars,
            )

        all_materialized = [
            chunk_hit
            for chunk_hit, _rank in (
                    entity_materialized + hybrid_fact_materialized + graph_materialized
            )
        ]
        chunk_pool = merge_chunk_hits(chunk_hits, all_materialized)

        chunks_ranked = cross_scope_rrf_chunks(
            chunk_fts=chunk_hits,
            entity_chunks=entity_materialized,
            fact_chunks=hybrid_fact_materialized,
            graph_chunks=graph_materialized,
            merged_by_uuid=chunk_pool,
        )

        entities_out = (
            cap_list(
                apply_list_cutoff(
                    entity_pool,
                    score_fn=lambda hit: hit.score,
                    min_rrf_score=MIN_RRF_SCORE,
                    relative_cutoff=RELATIVE_CUTOFF,
                    apply_absolute_floor=True,
                ),
                limit,
            )
            if "entities" in scopes
            else []
        )

        facts_out = (
            cap_list(
                apply_list_cutoff(
                    fact_pool,
                    score_fn=lambda hit: hit.score,
                    min_rrf_score=MIN_RRF_SCORE,
                    relative_cutoff=RELATIVE_CUTOFF,
                    apply_absolute_floor=True,
                ),
                limit,
            )
            if "facts" in scopes
            else []
        )

        if chunks_only:
            chunks_out = cap_list(
                apply_list_cutoff(
                    chunk_hits,
                    score_fn=lambda hit: hit.score,
                    # min_rrf_score slot reused as absolute min_fuzzy_score floor
                    min_rrf_score=effective_min_fuzzy,
                    relative_cutoff=RELATIVE_CUTOFF,
                    apply_absolute_floor=True,
                ),
                limit,
            )
        else:
            chunks_out = (
                cap_list(
                    apply_list_cutoff(
                        chunks_ranked,
                        score_fn=lambda hit: hit.score,
                        min_rrf_score=MIN_RRF_SCORE,
                        relative_cutoff=RELATIVE_CUTOFF,
                        apply_absolute_floor=True,
                    ),
                    limit,
                )
                if chunks_ranked
                else []
            )

        if "facts" in scopes and facts_out:
            facts_out = await populate_fact_source_chunks(
                session,
                tenant_id=tenant_id,
                query=query,
                fact_hits=facts_out,
                snippet_max_chars=snippet_max_chars,
            )

    return SearchResults(
        chunks=chunks_out,
        facts=facts_out,
        entities=entities_out,
        total_candidates=total_candidates,
        latency_ms=(time.perf_counter() - started) * 1000,
    )

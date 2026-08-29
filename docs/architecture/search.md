# Search

> Read path: scopes, document pre-filter, retrieval, fusion, optional graph hop. No LLM.

## Summary

`KnowledgeBase.search` calls `src/agentmem/search/service.py`. Callers choose scopes (`chunks`, `facts`, `entities`), optional `SearchFilters`, and fusion knobs. Query embedding is requested only when entities or facts are in scope.

## Design decisions

- **Chunks vs structured hits use different rankers.** Chunks: Lucene FTS + fuzzy rescore (+ RRF when fusing provenance). Facts/entities: [hybrid ranker](hybrid-ranker.md).
- **Document filters first.** Provenance/metadata constraints resolve to `allowed_chunk_uuids`. Empty set → empty `SearchResults` without retrieval.
- **Graph hop is opt-in.** Default `graph_hop_seed_k = 0`.
- **Progressive disclosure.** Search hits are compact; `get_*` loads full DTOs.

## How it works

```
validate tenant + params
  → optional pre-filter (allowed_chunk_uuids)
  → embed query if facts/entities in scope
  → per-scope retrieval
  → optional graph-hop from top entity seeds
  → materialize provenance chunks
  → cross-scope RRF on chunk list (unless chunks-only)
  → cutoff + cap
  → populate FactHit.source_chunk
```

### Scopes

`src/agentmem/search/scope.py`. `search_scope=None` → all three. Empty list → `AgentMemValidationError`.

| Scope | Retrieval |
|-------|-----------|
| `chunks` | `src/agentmem/search/chunks.py` — FTS index `chunk_content`, tenant filter, fuzzy token-set rescore, drop below `min_fuzzy_score` |
| `entities` | `src/agentmem/search/entities.py` — FTS + vector → hybrid rank |
| `facts` | `src/agentmem/search/facts.py` — FTS + vector → hybrid rank → hydrate endpoints |

### Pre-filter

`src/agentmem/graph/prefilter.py`. Applied fields: `source_type`, `source_actor`, `document_metadata`, `document_uuids`, `chunk_uuids`, `reference_time_range`. Structured fields `entity_types`, `entity_uuids`, `predicates` on `SearchFilters` are **not applied**.

### Chunk fusion

When scope is not chunks-only, entity/fact (and graph-hop) hits are turned into provenance `ChunkHit`s (`src/agentmem/search/materialize.py`) and merged with direct FTS chunks (`src/agentmem/search/merge.py` — `cross_scope_rrf_chunks`). Cutoff uses `MIN_RRF_SCORE` and `RELATIVE_CUTOFF`.

Chunks-only cutoff reuses `apply_list_cutoff` with the **fuzzy** score and `min_fuzzy_score` as the absolute floor.

### Graph hop

`src/agentmem/search/graph_hop.py`. If entities are in scope and `graph_hop_seed_k > 0`, take the top `min(k, limit)` entity hits, expand incident `RELATES_TO` up to `GRAPH_HOP_MAX_EDGES`, and merge facts not already in the hybrid pool (`matched_via` includes `graph_hop`).

### Citations

`src/agentmem/search/citation.py` builds `SourceCitation.label` from `source_type` / `source_actor` / title.

## Invariants and constraints

1. `limit > 0`, `graph_hop_seed_k >= 0`, `min_fuzzy_score` in `[0, 1]` when set.
2. Search does not take the tenant ingest lock (reads may run during ingest).
3. Every Cypher retrieval filters `tenant_id`.
4. Hybrid fact/entity lists are **not** passed through the chunk RRF cutoff again.

## Configuration

| Constant | Default | Role |
|----------|--------:|------|
| `DEFAULT_SEARCH_LIMIT` | 20 | Per-channel cap |
| `DEFAULT_SNIPPET_MAX_CHARS` | 400 | Snippet length |
| `MIN_FUZZY_SCORE` | 0.65 | Chunk fuzzy floor |
| `MIN_RRF_SCORE` | 0.01 | Cross-scope chunk absolute floor |
| `RELATIVE_CUTOFF` | 0.4 | Chunk RRF relative cutoff |
| `DEFAULT_GRAPH_HOP_SEED_K` | 0 | Hop off by default |
| `GRAPH_HOP_MAX_EDGES` | 5 | Max expanded facts |

Hybrid cutoffs: [hybrid-ranker.md](hybrid-ranker.md), [configuration.md](configuration.md).

## Related

- [Hybrid ranker](hybrid-ranker.md)
- [Provenance](provenance.md)
- [Usage guide](../user/usage-guide.md)
- `tests/integration/test_search.py`
- `tests/integration/test_search_scope.py`
- `tests/integration/test_search_graph_hop.py`
- `tests/integration/test_search_metadata_prefilter.py`

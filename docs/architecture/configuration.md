# Configuration

> Library defaults in `src/agentmem/config.py`. Not a runtime user config file.

## Summary

Numeric and version constants live as module-level names. Callers inject Neo4j driver, LLM, and embedder; they do not pass a settings object into search or ingest (except `embedding_dimensions` and optional `database` on `create_knowledge_base`, and per-call search parameters).

## Design decisions

- **Defaults, not knobs.** Changing fusion weights or prompt versions requires a library change (and usually a `prompt_version` bump + replay fixtures).
- **Prompt versions** are part of LLM fixture fingerprints. Bump the constant when prompt text changes.

## How it works

Runtime DI: `create_knowledge_base(driver, llm_client, embedder_client, embedding_dimensions=..., database=..., domain_vocabulary=...)`. Search overrides: `limit`, `snippet_max_chars`, `graph_hop_seed_k`, `min_fuzzy_score` on `KnowledgeBase.search`.

## Constants

| Constant | Default | Role |
|----------|--------:|------|
| `DEFAULT_EMBEDDING_DIMENSIONS` | 1536 | Vector index + embedder alignment |
| `LLM_MAX_RETRIES` | 3 | OpenAI client retries |
| `MIN_FACT_LENGTH` | 10 | Fact extract validation |
| `MAX_ENTITY_SUMMARY_LENGTH` | 750 | Summary validation (chars) |
| `ENTITY_SUMMARY_SOFT_LIMIT_TOKENS` | 100 | Summary prompt budget |
| `ENTITY_EXTRACT_PROMPT_VERSION` | `v6` | Fixture fingerprint |
| `ENTITY_CLASSIFY_PROMPT_VERSION` | `v4` | Fixture fingerprint |
| `FACT_EXTRACT_PROMPT_VERSION` | `v5` | Fixture fingerprint |
| `FACT_CLASSIFY_PROMPT_VERSION` | `v4` | Fixture fingerprint |
| `ENTITY_SUMMARY_GEN_PROMPT_VERSION` | `v1` | Fixture fingerprint |
| `CHUNK_SPLIT_PROMPT_VERSION` | `v1` | Chunker LLM splitter |
| `ENTITY_CANDIDATE_K` | 3 | Classify candidate count |
| `ENTITY_EXTRACT_HINT_SEARCH_LIMIT` | 10 | Warm-graph entity hint |
| `FACT_CANDIDATE_K` | 3 | Fact classify candidates |
| `CLASSIFY_CANDIDATE_FETCH_MULTIPLIER` | 3 | Extra fetch before cap |
| `CLASSIFY_VOCAB_CAP` | 50 | Tenant vocab in classify prompts |
| `DEFAULT_SEARCH_LIMIT` | 20 | Per-channel hit cap |
| `DEFAULT_SNIPPET_MAX_CHARS` | 400 | Snippet length |
| `DEFAULT_ENTITY_FACTS_LIMIT` | 20 | `get_entity` facts |
| `RRF_K` | 60 | Chunk RRF and hybrid auxiliary RRF |
| `MIN_VECTOR_SCORE` | 0.7 | Vector channel floor |
| `MIN_FUZZY_SCORE` | 0.65 | Chunk fuzzy floor |
| `MIN_RRF_SCORE` | 0.01 | Cross-scope chunk absolute floor |
| `RELATIVE_CUTOFF` | 0.4 | Chunk RRF relative cutoff |
| `HYBRID_RELATIVE_CUTOFF` | 0.58 | Fact/entity relative cutoff |
| `HYBRID_ABSOLUTE_FLOOR` | 0.10 | Fact/entity absolute floor |
| `HYBRID_LEXICAL_RESCUE_THRESHOLD` | 0.45 | Hybrid lexical rescue |
| `GRAPH_HOP_MAX_EDGES` | 5 | Graph-hop expansion cap |
| `DEFAULT_GRAPH_HOP_SEED_K` | 0 | Hop disabled by default |
| `EXTRACTION_MAX_TOKENS` | 4096 | LLM completion cap |
| `MAX_CHUNK_TOKENS` | 1000 | Chunker budget (chars/4 heuristic) |
| `CHUNK_HR_MERGE_MAX_TOKENS` | 500 | Merge small heading regions |
| `CHUNK_H1_SPLIT_THRESHOLD` | 600 | Split on `#` above this |
| `CHUNK_H2_SPLIT_THRESHOLD` | 700 | Split on `##` |
| `CHUNK_H3_SPLIT_THRESHOLD` | 800 | Split on `###` |

Hybrid fusion **weights** are fields on `HybridRankConfig` in `src/agentmem/search/hybrid_rank.py`, not separate `config.py` names.

## Invariants and constraints

1. `embedding_dimensions` must match both the embedder output and Neo4j vector indexes created at factory time.
2. Prompt version bumps invalidate replay fixtures (see [testing](../development/testing.md)).

## Related

- [Hybrid ranker](hybrid-ranker.md)
- [Search](search.md)
- [Ingest pipeline](ingest-pipeline.md)
- `src/agentmem/config.py`

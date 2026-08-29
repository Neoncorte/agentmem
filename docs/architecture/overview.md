# Overview

> Incremental knowledge base on Neo4j: ingest documents, extract entities and facts, search without an LLM.

## Summary

**agentmem** is a domain-agnostic Python library. Callers ingest Markdown or JSON-as-text documents; the library chunks them, extracts entities and facts with an injected LLM, resolves duplicates against the existing tenant graph, and persists to Neo4j. Search uses full-text, embeddings, and algorithmic fusion only.

Every read and write requires `tenant_id`. Public API: `KnowledgeBase` via `create_knowledge_base` (`src/agentmem/__init__.py`).

## Design decisions

- **Chunk-first pipeline.** Extraction, validation, classify/resolve, and persist run **per chunk**, sequentially. There is no document-level batch dedup in memory.
- **No LLM on the read path.** Search is BM25 + vector + fusion + cutoff. Agents materialize details with `get_*` after search.
- **Explicit provenance.** The library does not parse dialogs. The caller sets `source_type` and `source_actor` on each document.
- **In-process ingest lock.** One active `add_document` per `tenant_id` in a process. Not a distributed lock.

## How it works

1. `create_knowledge_base` applies schema and wires LLM, embedder, and graph driver.
2. `add_document` normalizes, chunks, then for each chunk: extract → classify → (summary ∥ facts) → persist.
3. `search` pre-filters by document provenance, retrieves per requested scope, fuses, and materializes hits.
4. `get_entity` / `get_fact` / `get_chunk` / `get_document` load full DTOs by UUID.
5. `delete_document` cascades chunks, trims or deletes facts, and removes orphan entities.

## Invariants and constraints

1. Every `RELATES_TO` has a non-empty `source_chunk_uuids` (`src/agentmem/models/fact.py`, persist in `src/agentmem/graph/ingest_persist.py`).
2. Unary facts are self-loops (`source == target`); binary facts have distinct endpoints (validation in `src/agentmem/pipeline/validate_*.py`).
3. New entities/facts must be grounded in the **current chunk** text; previous-chunk carry-over is for updates only (`src/agentmem/pipeline/prompts/`).
4. All graph reads/writes include `tenant_id` (`src/agentmem/models/common.py` — `require_tenant_id`).
5. One active ingest per tenant (`src/agentmem/api/ingest_lock.py`).

## Non-goals (v0.2.0)

- No alternate graph backends (Neo4j only).
- No multimodal ingestion (text only; Markdown images are stripped at normalize).
- No LLM reranking or agentic retrieval on search.
- No automatic linking or clustering of documents inside the library. Callers that need a thread or session group documents via `metadata` and `index_keys`.
- No dialog turn parser — caller prepares `source_type` + body.
- No fact temporality (validity windows, contradiction invalidation). Documents store `ingested_at` (persist time) and optional `reference_time` passed into `add_document` (defaults to ingest time; used as a search filter). Facts and entities store `created_at` when written.
- In-process ingest lock only (not Redis or a distributed lease).
- `idempotency_key` and `force` appear on `add_document` but are discarded (`del` in `src/agentmem/api/knowledge_base.py`) and are not implemented.

## Related

- [Data model](data-model.md)
- [Ingest pipeline](ingest-pipeline.md)
- [Search](search.md)
- [Usage guide](../user/usage-guide.md)

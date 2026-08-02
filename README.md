# Agentmem

Python library for incremental document ingestion, entity and fact extraction, and hybrid search on Neo4j. Domain-agnostic and multi-tenant: every operation is scoped by `tenant_id`.

## What it does

- **Ingest** Markdown or JSON-as-text documents chunk by chunk — extract entities and facts, resolve duplicates, persist to a property graph.
- **Search** without LLM on the read path: BM25 + vector retrieval, RRF merge, and algorithmic cutoff.
- **Track provenance** — documents carry explicit `source_type` and `source_actor`; facts link back to source chunks.

## Usage

See **[docs/usage.md](docs/usage.md)** for prerequisites, installation, `KnowledgeBase` setup, `add_document`, `search`, result types, and end-to-end samples.

## Development

```bash
uv run pytest -m "not integration"   # unit + replay (no Neo4j)
uv run pytest -m integration         # integration (Neo4j via testcontainers)
```

Integration tests start a session-scoped Neo4j container automatically (`tests/conftest.py`); Docker must be available locally.

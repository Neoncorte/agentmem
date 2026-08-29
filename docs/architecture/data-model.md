# Data model

> Neo4j property graph: documents, chunks, entities, and fact edges.

## Summary

The graph has three node labels (`Document`, `Chunk`, `Entity`) and three relationship types (`HAS_CHUNK`, `NEXT_CHUNK`, `MENTIONS`, plus `RELATES_TO` for facts). Facts are **relationships**, not nodes. Schema bootstrap: `src/agentmem/graph/schema.py`. Pydantic DTOs: `src/agentmem/models/`.

## Design decisions

- Document body is **not** stored on `Document`. Text lives on `Chunk.content` only.
- Facts carry provenance as `source_chunk_uuids` on `RELATES_TO`, not copied document metadata.
- Per-tenant unique `content_hash` on `Document` rejects duplicate ingest of the same normalized body.
- Vector indexes are created at `create_knowledge_base` with the caller’s `embedding_dimensions`.

## How it works

### Nodes

| Label | Role | Model |
|-------|------|-------|
| `Document` | Provenance envelope (title, source, hash, metadata, times). No body. | `src/agentmem/models/document.py` |
| `Chunk` | Ordered slice of normalized text. | `src/agentmem/models/chunk.py` |
| `Entity` | Canonical name, qualifier, summary, type, aliases, name embedding. | `src/agentmem/models/entity.py` |

Key `Document` properties written at persist (`src/agentmem/graph/ingest_persist.py`): `uuid`, `tenant_id`, `title`, `content_type`, `source_type`, `source_actor`, `content_hash`, `ingested_at`, `reference_time`, `metadata`, `chunk_count`, plus optional `metadata_<index_key>` promoted scalars.

Key `Chunk` properties: `uuid`, `tenant_id`, `document_uuid`, `index`, `chunk_total`, `content`, `metadata`.

Key `Entity` properties: `uuid`, `tenant_id`, `canonical_name`, `qualifier`, `summary`, `name_embedding`, `entity_type`, `aliases`, `created_at`, `updated_at`.

### Relationships

| Type | Direction | Role |
|------|-----------|------|
| `HAS_CHUNK` | `Document` → `Chunk` | Membership |
| `NEXT_CHUNK` | `Chunk` → `Chunk` | Order within a document (`index` on the rel = target chunk index) |
| `MENTIONS` | `Chunk` → `Entity` | Entities in the chunk’s target set |
| `RELATES_TO` | `Entity` → `Entity` | Fact edge (self-loop allowed for unary facts) |

`RELATES_TO` properties written at ingest: `uuid`, `tenant_id`, `predicate`, `fact`, `source_chunk_uuids`, `fact_embedding`, `fact_hash`, `created_at`. There is no fact validity window; see [overview](overview.md) non-goals.

### Indexes and constraints

Purpose only (do not copy Cypher from `src/agentmem/graph/schema.py`):

| Name | Kind | Purpose |
|------|------|---------|
| `document_content_hash` | Unique constraint on `(tenant_id, content_hash)` | Duplicate-content rejection |
| `chunk_by_document` | Index `(tenant_id, document_uuid, index)` | Ordered chunk lookup |
| `document_source_type` | Index `(tenant_id, source_type)` | Search pre-filter |
| `document_source_actor` | Index `(tenant_id, source_actor)` | Search pre-filter |
| `entity_aliases` | Index `(tenant_id, aliases)` | Alias lookup |
| `fact_hash` | Index on `RELATES_TO` `(tenant_id, fact_hash)` | Fact merge key |
| `entity_name_embedding` | Vector index on `Entity.name_embedding` | Entity vector search (cosine) |
| `fact_embedding` | Vector index on `RELATES_TO.fact_embedding` | Fact vector search (cosine) |
| `chunk_content` | Full-text on `Chunk.content` | Chunk FTS |
| `entity_search` | Full-text on `canonical_name`, `aliases`, `summary` | Entity FTS |
| `fact_search` | Full-text on `RELATES_TO.fact` | Fact FTS |

There is no uniqueness constraint on `uuid` alone; lookups always include `tenant_id`.

## Invariants and constraints

1. `content_hash` is SHA-256 of **normalized** text (`src/agentmem/pipeline/normalize.py`).
2. `source_chunk_uuids` on every persisted `RELATES_TO` is non-empty.
3. Promoted metadata for search must use safe Cypher property names (`validate_index_keys`).
4. Document times are `ingested_at` (persist time) and `reference_time` (optional caller value, default ingest time). Facts record `created_at` only.

## Configuration

Vector index dimensions come from `create_knowledge_base(..., embedding_dimensions=...)`, default `DEFAULT_EMBEDDING_DIMENSIONS` in `src/agentmem/config.py`.

## Related

- [Overview](overview.md)
- [Ingest pipeline](ingest-pipeline.md)
- [Provenance](provenance.md)
- `tests/integration/test_schema.py`
- `tests/integration/test_content_hash_unique.py`

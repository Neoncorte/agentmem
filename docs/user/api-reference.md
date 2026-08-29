# API reference

> Compact public surface. Field-level shapes live on Pydantic models, not here.

Public exports: `src/agentmem/__init__.py`.

`GraphStore` (`src/agentmem/api/graph_store.py`) is **internal** — tests and tooling only, not part of the agent-facing API.

## Factory

| Function | Returns | Source |
|----------|---------|--------|
| `create_knowledge_base` | `KnowledgeBase` | `src/agentmem/api/factory.py` |

Applies schema via `src/agentmem/graph/schema.py`, aligns embedder dimensions when the client supports `apply_embedding_dimensions`, and wires an in-process `TenantIngestLock`.

## `KnowledgeBase`

Source: `src/agentmem/api/knowledge_base.py`.

| Method | Models | Implementation |
|--------|--------|----------------|
| `add_document` | `IngestReport` (`src/agentmem/models/ingest.py`); `ContentType`, `SourceType` (`src/agentmem/models/enums.py`); `DomainVocabulary` (`src/agentmem/models/domain_vocabulary.py`) | `src/agentmem/pipeline/ingest.py` |
| `search` | `SearchResults`, `SearchFilters`, `DateRange` (`src/agentmem/models/search.py`) | `src/agentmem/search/service.py` |
| `get_entity` | `EntityWithFacts` (`src/agentmem/models/read.py`) | `src/agentmem/read/service.py` |
| `get_fact` | `FactWithProvenance` | `src/agentmem/read/service.py` |
| `get_chunk` | `ChunkDetail` | `src/agentmem/read/service.py` |
| `get_document` | `DocumentWithContent` | `src/agentmem/read/service.py` |
| `delete_document` | — | `src/agentmem/graph/documents.py` (`delete_document`) |

## Errors

Exported from `src/agentmem/models/errors.py`:

| Exception | Typical callers |
|-----------|-----------------|
| `AgentMemError` | Base type |
| `AgentMemValidationError` | Empty `tenant_id`, missing `source_actor`, bad `index_keys`, empty content, duplicate `content_hash`, invalid search params |
| `TenantIngestBusyError` | Concurrent `add_document` for the same tenant |
| `NotFoundError` | Read/delete of a missing UUID (or wrong tenant) |

## Clients

Protocols: `src/agentmem/clients/protocols.py` (`LLMClient`, `EmbedderClient`).

Built-in OpenAI-compatible implementations: `src/agentmem/clients/openai_llm.py`, `src/agentmem/clients/openai_embedder.py`. See [extending](../development/extending.md).

## Related

- [Usage guide](usage-guide.md)
- [Quickstart](quickstart.md)
- [Ingest pipeline](../architecture/ingest-pipeline.md)
- [Search](../architecture/search.md)

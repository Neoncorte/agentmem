# Usage guide

> Public `KnowledgeBase` surface: ingest, search, read-by-UUID, delete.

**agentmem** is a Python library for incremental document ingestion, entity/fact extraction, and hybrid search on Neo4j. Every read and write is scoped by a mandatory `tenant_id`.

The public API is intentionally small. Low-level graph CRUD lives in internal `GraphStore` (`src/agentmem/api/graph_store.py`) — tests and tooling only.

For a first ingest, see [quickstart](quickstart.md). Method → model map: [API reference](api-reference.md).

---

## Initializing KnowledgeBase

`create_knowledge_base` (`src/agentmem/api/factory.py`) applies Neo4j schema and returns a ready instance.

```python
from agentmem import DomainVocabulary, create_knowledge_base
from agentmem.clients.openai_embedder import OpenAIEmbedderClient
from agentmem.clients.openai_llm import OpenAIJsonObjectClient

llm_client = OpenAIJsonObjectClient(
    api_key="...",
    base_url="https://openrouter.ai/api/v1",  # optional; omit for OpenAI
    model="your-extraction-model",
    small_llm_model="your-chunking-model",  # text chunker, not extraction
)
embedding_dimensions = 1536  # must match model output and Neo4j vector index
embedder_client = OpenAIEmbedderClient(
    api_key="...",
    embedding_model="your-embedding-model",
    embedding_dimensions=embedding_dimensions,
)
kb = await create_knowledge_base(
    driver=driver,
    llm_client=llm_client,
    embedder_client=embedder_client,
    embedding_dimensions=embedding_dimensions,
    domain_vocabulary=DomainVocabulary(
        recommended_entity_types=["Person", "Company"],
        recommended_predicates=["WORKS_AT", "LOCATED_IN"],
    ),
)
```

### `create_knowledge_base` parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `driver` | `AsyncDriver` | required | Connected Neo4j async driver. |
| `llm_client` | `LLMClient` | required | Ingest LLM. Must implement `complete_json` and `complete_text`. |
| `embedder_client` | `EmbedderClient` | required | Ingest and search embeddings. Must implement `embed(texts)`. |
| `embedding_dimensions` | `int` | `1536` | Vector index dimensionality. Applied to `OpenAIEmbedderClient` via `apply_embedding_dimensions` so the API `dimensions` parameter stays aligned. |
| `database` | `str \| None` | `None` | Neo4j database name; `None` uses the server default. |
| `domain_vocabulary` | `DomainVocabulary \| None` | `None` | Optional ingest prompt hints. Empty or omitted vocabulary is ignored. |

Protocols: `src/agentmem/clients/protocols.py`. Vocabulary: `src/agentmem/models/domain_vocabulary.py`. Direct `KnowledgeBase(...)` construction is possible if you apply schema yourself (`src/agentmem/graph/schema.py`); see [setup](../development/setup.md).

**Tenant ingest lock:** only one `add_document` may run per `tenant_id` at a time (in-process). A concurrent ingest raises `TenantIngestBusyError`. See [multi-tenancy](../architecture/multi-tenancy.md).

---

## Ingesting documents

`KnowledgeBase.add_document` chunks the document, extracts entities and facts, resolves duplicates against the tenant graph, and persists in one Neo4j transaction per chunk.

```python
from agentmem.models.enums import ContentType, SourceType

report = await kb.add_document(
    content="# Acme Corp\n\nAcme was founded in 2010.",
    tenant_id="my-tenant",
    content_type=ContentType.MARKDOWN,
    source_type=SourceType.FILE,
    title="Acme overview",
    metadata={"industry": "manufacturing"},
    index_keys=["industry"],
)
print(report.document_uuid, report.entities_created, report.facts_created)
```

### `add_document` parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `content` | `str` | required | Raw document body. Processed according to `content_type`. |
| `tenant_id` | `str` | required | Tenant scope. Non-empty after strip. |
| `content_type` | `ContentType \| str` | `"markdown"` | `markdown` or `json`. |
| `source_type` | `SourceType \| str` | `"file"` | Provenance: `file`, `user_message`, `agent_message`, `agent_document`. |
| `source_actor` | `str \| None` | `None` | Required when `source_type` is `user_message`, `agent_message`, or `agent_document`. Optional for `file`. |
| `title` | `str \| None` | `None` | Stored on the `Document` node. |
| `metadata` | `dict \| None` | `None` | Arbitrary document metadata on the `Document` node. |
| `index_keys` | `list[str] \| None` | `None` | Keys from `metadata` promoted to indexed properties (`metadata_<key>`) for search filters. Each key must match `^[a-zA-Z_][a-zA-Z0-9_]*$`. |
| `reference_time` | `datetime \| None` | ingest time | Optional UTC timestamp stored on the `Document` and usable as a search filter. Naive datetimes are treated as UTC. Defaults to ingest time when omitted. |

Enums: `src/agentmem/models/enums.py`. Actor validation: `src/agentmem/models/common.py`.

Duplicate **normalized** content for the same tenant is rejected (`content_hash` unique constraint). Pipeline stages: [ingest pipeline](../architecture/ingest-pipeline.md).

Return type `IngestReport`: `src/agentmem/models/ingest.py`. `facts_rejected` is present on the model; the current ingest path reports `0` (validation drops go to `warnings`).

---

## Search

`KnowledgeBase.search` retrieves across chunks, entities, and facts. **No LLM on the read path.** Chunks use full-text + fuzzy rescore; entities and facts use the [hybrid ranker](../architecture/hybrid-ranker.md). When more than the chunk channel is in scope, provenance chunks are fused with direct chunk hits via RRF.

```python
from agentmem.models.search import DateRange, SearchFilters

results = await kb.search(
    "Who founded Acme?",
    tenant_id="my-tenant",
    limit=10,
    search_scope=["chunks", "facts", "entities"],
    filters=SearchFilters(
        source_type=["file"],
        reference_time_range=DateRange(start=datetime(2020, 1, 1, tzinfo=UTC)),
    ),
)
```

### `search` parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `query` | `str` | required | Natural-language search query. |
| `tenant_id` | `str` | required | Tenant scope. |
| `limit` | `int` | `20` | Maximum hits **per channel**. Must be positive. |
| `filters` | `SearchFilters \| None` | `None` | Document provenance pre-filter (see below). |
| `search_scope` | `list \| None` | all three | `"chunks"`, `"facts"`, `"entities"`. `None` searches all. Must not be empty. |
| `snippet_max_chars` | `int` | `400` | Max length of query-highlighted snippets on chunk hits. |
| `graph_hop_seed_k` | `int` | `0` | Top entity hits used as graph-hop seeds. `0` disables hop. Must be ≥ 0. |
| `min_fuzzy_score` | `float \| None` | `0.65` | Minimum fuzzy score for the chunk FTS channel. Range `[0.0, 1.0]`; `None` uses `MIN_FUZZY_SCORE`. |

### `SearchFilters` (applied)

Document-level pre-filter in `src/agentmem/graph/prefilter.py`. Multiple fields combine with AND. An empty allowed-chunk set returns empty results.

| Field | Type | Description |
|-------|------|-------------|
| `source_type` | `list[str] \| None` | Documents with any of these `source_type` values. |
| `source_actor` | `str \| None` | Documents from this actor. |
| `document_metadata` | `dict[str, scalar] \| None` | Match promoted metadata properties. Keys must be valid index keys. |
| `document_uuids` | `list[str] \| None` | Chunks from these documents. |
| `chunk_uuids` | `list[str] \| None` | Restrict to these chunk UUIDs. |
| `reference_time_range` | `DateRange \| None` | Inclusive document `reference_time` bounds. At least one of `start` / `end`. |

`entity_types`, `entity_uuids`, and `predicates` exist on `SearchFilters` (`src/agentmem/models/search.py`) but are **not applied** on the search path in v0.2.0.

### Behavior notes

- **Chunks-only** (`search_scope=["chunks"]`): FTS + fuzzy; no entity/fact channels, no provenance materialization.
- **Entity/fact scopes**: hybrid BM25 + vector fusion and cutoff ([hybrid ranker](../architecture/hybrid-ranker.md)).
- **Cross-scope chunks**: entity/fact hits are materialized into provenance `ChunkHit` rows and merged with direct chunk hits via RRF.
- **Graph hop**: when entities are in scope and `graph_hop_seed_k > 0`, incident facts of top entity seeds may appear with `matched_via: ["graph_hop"]`.
- **Fact provenance**: when `"facts"` is in scope, each `FactHit` may include `source_chunk` for display.

Full flow: [search architecture](../architecture/search.md).

Hit types (`SearchResults`, `ChunkHit`, `EntityHit`, `FactHit`, `SourceCitation`): `src/agentmem/models/search.py`. Integration coverage: `tests/integration/test_search.py`, `tests/integration/test_read_api.py`.

---

## Read API (materialize by UUID)

`search` returns compact hits. Use read methods to load full details — progressive disclosure for agent tools.

```text
search(query) → pick UUIDs
  → get_entity / get_fact / get_chunk / get_document
```

All require `tenant_id` and raise `NotFoundError` when the UUID is missing or belongs to another tenant. DTOs: `src/agentmem/models/read.py`.

```python
entity = await kb.get_entity("my-tenant", entity_uuid, facts_limit=20)
fact = await kb.get_fact("my-tenant", fact_uuid)
chunk = await kb.get_chunk("my-tenant", chunk_uuid)
doc = await kb.get_document("my-tenant", document_uuid)
```

- `get_entity` — identity, aliases, up to `facts_limit` incident facts (newest first). `facts_limit` must be positive. Embeddings are not included on the DTO.
- `get_fact` — statement, predicate, endpoints, `created_at`, `source_citations`.
- `get_chunk` — full chunk text plus parent `DocumentReference`.
- `get_document` — metadata plus full body (`chunk` texts joined with `\n\n` by index). `content_hash` is not exposed.

---

## Deleting documents

```python
await kb.delete_document("my-tenant", document_uuid)
```

Hard-deletes the document and its chunks. Facts that cite only those chunks are removed; multi-provenance facts have the deleted UUIDs trimmed from `source_chunk_uuids`. Orphan entities (no remaining `MENTIONS` or incident facts) are removed. Raises `NotFoundError` when the document is missing in the tenant. Implementation: `src/agentmem/graph/documents.py`. Tests: `tests/integration/test_delete_document_cascade.py`.

---

## Errors

| Exception | When |
|-----------|------|
| `AgentMemValidationError` | Invalid parameters (empty `tenant_id`, missing `source_actor`, bad `index_keys`, `facts_limit <= 0`, empty `search_scope`, duplicate `content_hash`, empty content, …). |
| `TenantIngestBusyError` | Another `add_document` is already running for the same `tenant_id`. |
| `NotFoundError` | Read or `delete_document` target missing UUID or wrong tenant. |

Definitions: `src/agentmem/models/errors.py`.

# agentmem Usage Guide

**agentmem** is a Python library for incremental document ingestion, entity/fact extraction, and hybrid search on Neo4j. Every read and write is scoped by a mandatory `tenant_id`.

This guide covers:

1. Initializing a `KnowledgeBase`
2. Ingesting documents with `add_document`
3. Searching with `search` and interpreting results
4. Materializing details with `get_entity`, `get_fact`, `get_chunk`, and `get_document`
5. Deleting documents with `delete_document`

The public `KnowledgeBase` API is intentionally small: **ingest**, **search**, **read-by-UUID**, and **delete document**. Low-level graph CRUD (`create_entity`, `create_chunk`, …) lives in the internal `GraphStore` class used by tests and tooling — not part of the agent-facing surface.

---

## Prerequisites

- **Python** ≥ 3.12
- **Neo4j** 5.x with Bolt access (local dev: `docker-compose.agentmem-test.yml` in the repo root)
- **LLM and embedding providers** — any OpenAI-compatible HTTP API (OpenAI, OpenRouter, etc.)

Install the library from the repository root:

```bash
uv sync
```

---

## Initializing KnowledgeBase

The recommended entry point is `create_knowledge_base`. It applies the Neo4j schema (indexes, constraints, vector index) and returns a ready-to-use `KnowledgeBase` instance.

```python
import asyncio
from neo4j import AsyncGraphDatabase

from agentmem import DomainVocabulary, create_knowledge_base
from agentmem.clients.openai_embedder import OpenAIEmbedderClient
from agentmem.clients.openai_llm import OpenAIJsonObjectClient

async def main() -> None:
    llm_client = OpenAIJsonObjectClient(
        api_key="...",
        base_url="https://openrouter.ai/api/v1",  # optional; omit for OpenAI
        model="your-extraction-model",
        small_llm_model="your-chunking-model",      # used by the text chunker
    )
    embedding_dimensions = 1536  # must match model output and Neo4j vector index

    embedder_client = OpenAIEmbedderClient(
        api_key="...",
        base_url="https://openrouter.ai/api/v1",
        embedding_model="your-embedding-model",
        embedding_dimensions=embedding_dimensions,
    )

    driver = AsyncGraphDatabase.driver(
        "bolt://localhost:7687",
        auth=("neo4j", "password"),
    )

    kb = await create_knowledge_base(
        driver=driver,
        llm_client=llm_client,
        embedder_client=embedder_client,
        embedding_dimensions=embedding_dimensions,
        domain_vocabulary=DomainVocabulary(
            recommended_entity_types=["Person", "Company", "Location"],
            recommended_predicates=["WORKS_AT", "LOCATED_IN"],
        ),
    )

    # ... use kb ...

    await driver.close()

asyncio.run(main())
```

### `create_knowledge_base` parameters

| Parameter | Type | Default | Description |
|---|---|---|---|
| `driver` | `AsyncDriver` | *(required)* | Connected Neo4j async driver. |
| `llm_client` | `LLMClient` | *(required)* | Client for extraction, classification, and chunking LLM calls during ingest. Must implement `complete_json` and `complete_text`. |
| `embedder_client` | `EmbedderClient` | *(required)* | Client for embedding text during ingest and search. Must implement `embed(texts) -> list[list[float]]`. |
| `embedding_dimensions` | `int` | `1536` | Vector index dimensionality. Must match the output size of your embedding model. When using `OpenAIEmbedderClient`, this value is also passed as the API `dimensions` parameter (required for MRL models such as Qwen3 Embedding). |
| `database` | `str \| None` | `None` | Neo4j database name. `None` uses the server default. |
| `domain_vocabulary` | `DomainVocabulary \| None` | `None` | Optional hints for entity types and predicates passed to LLM prompts during ingest. Empty or omitted vocabulary is ignored. |

### Built-in clients

| Client | Purpose |
|---|---|
| `OpenAIJsonObjectClient` | OpenAI-compatible chat completions with JSON object responses for structured extraction. |
| `OpenAIEmbedderClient` | OpenAI-compatible embeddings API. Accepts optional `embedding_dimensions` to request a specific vector size from MRL models. |

Both accept an optional `base_url` for proxies and third-party providers.

`create_knowledge_base` applies `embedding_dimensions` to an `OpenAIEmbedderClient` automatically, so the Neo4j vector index and the embeddings API stay aligned even if you omit `embedding_dimensions` on the client constructor.

### Direct construction (advanced)

You can construct `KnowledgeBase` directly if you manage schema setup yourself:

```python
from agentmem import KnowledgeBase
from agentmem.api.ingest_lock import TenantIngestLock
from agentmem.graph.driver import GraphSessionFactory
from agentmem.graph.schema import apply_schema

graph = GraphSessionFactory(driver, database=None)
async with graph.session() as session:
    await apply_schema(session, embedding_dimensions=1536)

kb = KnowledgeBase(
    graph=graph,
    llm_client=llm_client,
    embedder_client=embedder_client,
    ingest_lock=TenantIngestLock(),  # optional; default is in-process per-tenant lock
    domain_vocabulary=None,
)
```

### Tenant ingest lock

Only one `add_document` call may run per `tenant_id` at a time (in-process lock). A concurrent ingest raises `TenantIngestBusyError`.

---

## Ingesting documents

Use `KnowledgeBase.add_document` to chunk a document, extract entities and facts, resolve duplicates, and persist everything to Neo4j.

```python
from datetime import UTC, datetime

from agentmem.models.enums import ContentType, SourceType

report = await kb.add_document(
    content="# Acme Corp\n\nAcme was founded in 2010.",
    tenant_id="my-tenant",
    content_type=ContentType.MARKDOWN,
    source_type=SourceType.FILE,
    title="Acme overview",
    metadata={"industry": "manufacturing"},
    index_keys=["industry"],
    reference_time=datetime(2024, 6, 1, tzinfo=UTC),
)

print(report.document_uuid)
print(report.entities_created, report.facts_created)
```

### `add_document` parameters

| Parameter | Type | Default | Description |
|---|---|---|---|
| `content` | `str` | *(required)* | Raw document body. Processed according to `content_type`. |
| `tenant_id` | `str` | *(required)* | Tenant scope. Must be non-empty after stripping whitespace. All created nodes belong to this tenant. |
| `content_type` | `ContentType \| str` | `"markdown"` | Input format. Values: `markdown`, `json`. |
| `source_type` | `SourceType \| str` | `"file"` | Provenance category. Values: `file`, `user_message`, `agent_message`, `agent_document`. |
| `source_actor` | `str \| None` | `None` | Identity of the message sender or document author. **Required** when `source_type` is `user_message`, `agent_message`, or `agent_document`. Optional for `file`. |
| `title` | `str \| None` | `None` | Human-readable document title stored on the `Document` node. |
| `metadata` | `dict[str, Any] \| None` | `None` | Arbitrary document metadata stored on the `Document` node. |
| `index_keys` | `list[str] \| None` | `None` | Keys from `metadata` to promote to top-level indexed properties on the `Document` node for efficient filtering at search time. Each key must match `^[a-zA-Z_][a-zA-Z0-9_]*$`. |
| `reference_time` | `datetime \| None` | `None` | UTC anchor for temporal extraction. Naive datetimes are treated as UTC. Defaults to ingest time when omitted. |

### Content and source types

**`ContentType`**

| Value | Description |
|---|---|
| `markdown` | Markdown text; split into chunks by headings and token limits. |
| `json` | JSON document; chunked according to JSON structure. |

**`SourceType`**

| Value | `source_actor` | Description |
|---|---|---|
| `file` | optional | Static file or uploaded document. |
| `user_message` | required | Message from an end user. |
| `agent_message` | required | Message produced by an agent. |
| `agent_document` | required | Document authored or generated by an agent. |

### Ingest pipeline behavior

Ingest runs **sequentially per chunk**: extract → validate → resolve → persist. There is no document-level batch deduplication in memory.

During ingest the library:

1. Normalizes and chunks the content
2. Extracts entities and facts from each chunk via LLM
3. Classifies and resolves entities/facts against the existing graph
4. Generates or updates entity summaries
5. Embeds entities and facts for later search (chunk retrieval uses full-text index on `Chunk.content`, not embeddings)

### `IngestReport` (return value)

```python
class IngestReport:
    document_uuid: str          # UUID of the created Document node
    entities_created: int       # new Entity nodes
    entities_merged: int        # matched to existing entities
    facts_created: int          # new Fact nodes
    facts_merged: int           # matched to existing facts
    facts_rejected: int         # facts dropped by validation
    warnings: list[str]         # non-fatal issues encountered during ingest
    processing_time_ms: float   # wall-clock processing time
```

---

## Search

Use `KnowledgeBase.search` for hybrid retrieval across chunks, entities, and facts. Search uses full-text and fuzzy matching on chunks, a hybrid BM25 + vector ranker on entities and facts, cross-scope RRF to fuse provenance chunks, and optional graph-hop expansion — **no LLM calls on the read path**.

```python
from agentmem.models.search import DateRange, SearchFilters

results = await kb.search(
    "Who founded Acme?",
    tenant_id="my-tenant",
    limit=10,
    search_scope=["chunks", "facts", "entities"],
    filters=SearchFilters(
        source_type=["file"],
        entity_types=["Company"],
        reference_time_range=DateRange(start=datetime(2020, 1, 1, tzinfo=UTC)),
    ),
)

for chunk in results.chunks:
    print(chunk.score, chunk.snippet, chunk.citation.label)

for fact in results.facts:
    print(fact.fact, fact.source_entity.canonical_name, "→", fact.target_entity.canonical_name)

for entity in results.entities:
    print(entity.entity.canonical_name, entity.entity.summary)
```

### `search` parameters

| Parameter | Type | Default | Description |
|---|---|---|---|
| `query` | `str` | *(required)* | Natural-language search query. |
| `tenant_id` | `str` | *(required)* | Tenant scope. Must be non-empty. |
| `limit` | `int` | `20` | Maximum hits **per channel** (chunks, facts, entities). Must be positive. |
| `filters` | `SearchFilters \| None` | `None` | Optional pre-filters on document provenance and structured constraints. See below. |
| `search_scope` | `list[SearchScope] \| None` | all three | Which result channels to populate. Values: `"chunks"`, `"facts"`, `"entities"`. `None` searches all three. Must not be an empty list. |
| `snippet_max_chars` | `int` | `400` | Maximum length of query-highlighted snippets on chunk hits. |
| `graph_hop_seed_k` | `int` | `0` | Number of top entity hits used as seeds for graph-hop fact expansion. Set to a positive value to enable graph hop. Must be non-negative. |
| `min_fuzzy_score` | `float \| None` | `0.65` | Minimum fuzzy/full-text match score for chunk and entity/fact FTS channels. Override with a value in `[0.0, 1.0]`, or pass `None` to use the library default (`MIN_FUZZY_SCORE`). |

### `SearchFilters`

All filter fields are optional. When multiple fields are set they are combined with AND logic.

| Field | Type | Description |
|---|---|---|
| `source_type` | `list[str] \| None` | Restrict to documents with any of these `source_type` values. |
| `source_actor` | `str \| None` | Restrict to documents from a specific actor. |
| `document_metadata` | `dict[str, str \| int \| float \| bool] \| None` | Match documents whose promoted metadata properties equal the given scalar values. Keys must be valid index keys. |
| `entity_types` | `list[str] \| None` | Restrict structured hits to entities of these types. |
| `entity_uuids` | `list[str] \| None` | Restrict to specific entity UUIDs. |
| `predicates` | `list[str] \| None` | Restrict fact hits to these predicate names. |
| `document_uuids` | `list[str] \| None` | Restrict to chunks from specific documents. |
| `chunk_uuids` | `list[str] \| None` | Restrict to specific chunk UUIDs. |
| `reference_time_range` | `DateRange \| None` | Filter by document anchor time. At least one of `start` or `end` is required. Bounds are inclusive; naive datetimes are treated as UTC. |

### Search behavior notes

- **Chunks-only scope** (`search_scope=["chunks"]`): returns full-text/fuzzy chunk hits only; no entity or fact channels, no provenance materialization.
- **Entity/fact scopes**: hybrid BM25 + vector search with score-aware fusion and cutoff (see `docs/hybrid-search-reranker.md`). Results below relative and absolute score floors are dropped.
- **Cross-scope chunk list**: when entities and/or facts are in scope, matching hits are materialized into provenance `ChunkHit` rows and merged with direct chunk hits via RRF.
- **Graph hop**: when entities are in scope and `graph_hop_seed_k > 0`, facts connected to top entity seeds may appear even if they did not match the query directly (`matched_via: ["graph_hop"]`).
- **Provenance chunks**: when `"facts"` is in scope, each `FactHit` may include a `source_chunk` field pointing to the best display chunk for that fact.

---

## Search result format

`search` returns a `SearchResults` object:

```python
class SearchResults:
    chunks: list[ChunkHit]
    facts: list[FactHit]
    entities: list[EntityHit]
    total_candidates: int   # raw candidate count before cutoff (sum across active channels)
    latency_ms: float       # server-side search latency
```

### `ChunkHit`

| Field | Type | Description |
|---|---|---|
| `chunk_uuid` | `str` | UUID of the chunk node. |
| `content` | `str` | Full chunk text. |
| `snippet` | `str \| None` | Query-focused excerpt (up to `snippet_max_chars`). |
| `score` | `float` | Fused relevance score after cutoff. |
| `matched_via` | `list[str]` | Retrieval channels that contributed this hit. Common values: `fulltext`, `vector`, `entity_provenance`, `fact_provenance`. |
| `citation` | `SourceCitation` | Document and chunk provenance (see below). |

### `EntityHit`

| Field | Type | Description |
|---|---|---|
| `entity` | `EntitySummary` | Entity identity and summary. |
| `score` | `float` | Fused relevance score. |
| `matched_via` | `list[str]` | e.g. `fulltext`, `vector`. |
| `vector_score` | `float \| None` | Raw vector similarity when the vector channel matched. |

### `FactHit`

| Field | Type | Description |
|---|---|---|
| `fact_uuid` | `str` | UUID of the fact node. |
| `fact` | `str` | Natural-language fact statement. |
| `predicate` | `str` | Structured predicate name (e.g. `WORKS_AT`). |
| `source_entity` | `EntitySummary` | Subject entity. |
| `target_entity` | `EntitySummary` | Object entity. |
| `score` | `float` | Fused relevance score. |
| `matched_via` | `list[str]` | e.g. `fulltext`, `vector`, `graph_hop`. |
| `vector_score` | `float \| None` | Raw vector similarity when the vector channel matched. |
| `source_chunk` | `ChunkHit \| None` | Best provenance chunk (includes `citation`); populated when `"facts"` is in search scope. |

### `EntitySummary`

| Field | Type | Description |
|---|---|---|
| `uuid` | `str` | Entity UUID. |
| `canonical_name` | `str` | Resolved canonical name. |
| `qualifier` | `str` | Disambiguating qualifier (empty string when none). |
| `summary` | `str` | LLM-generated entity summary. |
| `entity_type` | `str \| None` | Entity type label, if set. |

### `SourceCitation`

| Field | Type | Description |
|---|---|---|
| `document_uuid` | `str` | Source document UUID. |
| `document_title` | `str \| None` | Document title, if set at ingest. |
| `source_type` | `str` | Document `source_type` value. |
| `source_actor` | `str \| None` | Document `source_actor`, if set. |
| `chunk_uuid` | `str` | Source chunk UUID. |
| `chunk_index` | `int` | Zero-based chunk index within the document. |
| `chunk_total` | `int` | Total chunks in the document. |
| `label` | `str` | Human-readable citation string (e.g. `"Acme overview, part 2 of 5"` or `"User alice"`). |

### Example JSON shape

```json
{
  "chunks": [
    {
      "chunk_uuid": "…",
      "content": "Acme was founded in 2010 …",
      "snippet": "… founded in 2010 …",
      "score": 0.042,
      "matched_via": ["fulltext"],
      "citation": {
        "document_uuid": "…",
        "document_title": "Acme overview",
        "source_type": "file",
        "source_actor": null,
        "chunk_uuid": "…",
        "chunk_index": 0,
        "chunk_total": 3,
        "label": "Acme overview, part 1 of 3"
      }
    }
  ],
  "facts": [
    {
      "fact_uuid": "…",
      "fact": "Acme was founded in 2010",
      "predicate": "FOUNDED_IN",
      "source_entity": {
        "uuid": "…",
        "canonical_name": "Acme Corp",
        "qualifier": "",
        "summary": "Manufacturing company …",
        "entity_type": "Company"
      },
      "target_entity": {
        "uuid": "…",
        "canonical_name": "2010",
        "qualifier": "",
        "summary": "",
        "entity_type": null
      },
      "score": 0.031,
      "matched_via": ["vector"],
      "vector_score": 0.78,
      "source_chunk": { "…": "ChunkHit fields or null" }
    }
  ],
  "entities": [
    {
      "entity": {
        "uuid": "…",
        "canonical_name": "Acme Corp",
        "qualifier": "",
        "summary": "Manufacturing company …",
        "entity_type": "Company"
      },
      "score": 0.038,
      "matched_via": ["fulltext", "vector"],
      "vector_score": 0.72
    }
  ],
  "total_candidates": 12,
  "latency_ms": 45.2
}
```

---

## Read API (materialize by UUID)

`search` returns compact hits (UUIDs, scores, short summaries). Use the read methods below to **materialize** full details on demand — a progressive-disclosure pattern suited to agent tools.

Typical flow:

```text
search(query) → pick UUIDs from hits
  → get_entity(uuid)     # entity profile + top facts
  → get_fact(fact_uuid)  # fact + endpoints + source citations
  → get_chunk(chunk_uuid)   # chunk text + document context
  → get_document(document_uuid)  # full document body (all chunks concatenated)
```

All read methods require `tenant_id` and raise `NotFoundError` when the UUID is missing or belongs to another tenant.

### `get_entity`

```python
entity = await kb.get_entity(
    "my-tenant",
    entity_uuid,
    facts_limit=20,  # default: DEFAULT_ENTITY_FACTS_LIMIT (20)
)
```

Returns `EntityWithFacts`:

| Field | Type | Description |
|---|---|---|
| `uuid` | `str` | Entity UUID. |
| `canonical_name` | `str` | Resolved canonical name. |
| `qualifier` | `str` | Disambiguating qualifier (empty string when none). |
| `summary` | `str` | LLM-generated entity summary. |
| `entity_type` | `str \| None` | Entity type label, if set. |
| `aliases` | `list[str]` | Known aliases. |
| `facts` | `list[EntityFactSummary]` | Up to `facts_limit` incident facts, newest first. |

Each `EntityFactSummary`:

| Field | Type | Description |
|---|---|---|
| `fact_uuid` | `str` | Fact UUID (use with `get_fact`). |
| `fact` | `str` | Natural-language fact statement. |
| `predicate` | `str` | Structured predicate name. |
| `source_entity` | `EntitySummary` | Subject entity (compact). |
| `target_entity` | `EntitySummary` | Object entity (compact). |

No embeddings or temporal fields (`valid_at` / `invalid_at`) — temporal fact filtering is not implemented on the read path.

### `get_fact`

```python
fact = await kb.get_fact("my-tenant", fact_uuid)
```

Returns `FactWithProvenance`:

| Field | Type | Description |
|---|---|---|
| `fact_uuid` | `str` | Fact UUID. |
| `fact` | `str` | Natural-language fact statement. |
| `predicate` | `str` | Structured predicate name. |
| `source_entity` | `EntitySummary` | Subject entity. |
| `target_entity` | `EntitySummary` | Object entity. |
| `created_at` | `datetime` | UTC timestamp when the fact was persisted. |
| `source_citations` | `list[SourceCitation]` | One citation per provenance chunk (see Search result format). Use `chunk_uuid` from a citation with `get_chunk` to read source text. |

### `get_chunk`

```python
chunk = await kb.get_chunk("my-tenant", chunk_uuid)
```

Returns `ChunkDetail`:

| Field | Type | Description |
|---|---|---|
| `chunk_uuid` | `str` | Chunk UUID. |
| `chunk_index` | `int` | Zero-based index within the document. |
| `chunk_total` | `int` | Total chunks in the document. |
| `label` | `str` | Human-readable citation label (includes `part N of M` when the document has multiple chunks). |
| `content` | `str` | Full chunk text. |
| `document` | `DocumentReference` | Parent document context (no duplicate chunk fields). |

`DocumentReference`:

| Field | Type | Description |
|---|---|---|
| `document_uuid` | `str` | Parent document UUID. |
| `document_title` | `str \| None` | Document title, if set at ingest. |
| `source_type` | `str` | Document `source_type` value. |
| `source_actor` | `str \| None` | Document `source_actor`, if set. |

### `get_document`

```python
doc = await kb.get_document("my-tenant", document_uuid)
```

Returns `DocumentWithContent` — metadata plus the **full document body** as a single string. Individual chunk UUIDs are not included; use `get_chunk` when you need a specific chunk.

| Field | Type | Description |
|---|---|---|
| `uuid` | `str` | Document UUID. |
| `title` | `str \| None` | Document title. |
| `content_type` | `ContentType` | `markdown` or `json`. |
| `source_type` | `SourceType` | Provenance category. |
| `source_actor` | `str \| None` | Actor name when required by `source_type`. |
| `ingested_at` | `datetime` | UTC ingest timestamp. |
| `reference_time` | `datetime` | UTC document anchor time (from ingest or default). |
| `metadata` | `dict` | Arbitrary document metadata. |
| `chunk_count` | `int` | Number of chunks the document was split into. |
| `content` | `str` | All chunk texts joined with `\n\n`, ordered by chunk index. |

Internal fields such as `content_hash` are not exposed on the public read DTO.

### Example read JSON shapes

See the JSON examples below. Integration tests in `tests/integration/test_read_api.py` exercise the full read flow against Neo4j.

```json
{
  "uuid": "…",
  "canonical_name": "Neoncorte Bio",
  "summary": "…",
  "facts": [
    {
      "fact_uuid": "…",
      "fact": "Neoncorte Bio provides Aptamer Design & Discovery.",
      "predicate": "PROVIDES_SERVICE",
      "source_entity": { "uuid": "…", "canonical_name": "Neoncorte Bio", "…": "…" },
      "target_entity": { "uuid": "…", "canonical_name": "Aptamer Design & Discovery", "…": "…" }
    }
  ]
}
```

```json
{
  "chunk_uuid": "…",
  "chunk_index": 0,
  "chunk_total": 2,
  "label": "1 bio.neoncorte.com, part 1 of 2",
  "content": "# Section …",
  "document": {
    "document_uuid": "…",
    "document_title": "1 bio.neoncorte.com",
    "source_type": "file",
    "source_actor": null
  }
}
```

---

## Deleting documents

```python
await kb.delete_document("my-tenant", document_uuid)
```

Hard-deletes the document and its chunks. Facts that cite only those chunks are removed; multi-provenance facts have the deleted chunk UUIDs trimmed from `source_chunk_uuids`. Orphan entities (no remaining `MENTIONS` or incident facts) are removed. Raises `NotFoundError` when the document does not exist in the tenant scope.

---

## Errors

| Exception | When |
|---|---|
| `AgentMemValidationError` | Invalid parameters (empty `tenant_id`, missing `source_actor`, bad `index_keys`, `facts_limit <= 0`, bad `search_scope`, etc.). |
| `TenantIngestBusyError` | Another `add_document` is already running for the same `tenant_id`. |
| `NotFoundError` | `get_entity`, `get_fact`, `get_chunk`, `get_document`, or `delete_document` target a missing UUID (or wrong tenant). |

---

## End-to-end workflow

### 1. Start Neo4j

```bash
docker compose -f docker-compose.agentmem-test.yml up -d
```

Bolt URL: `bolt://localhost:7687`, auth: `neo4j` / `password` (see the compose file).

### 2. Ingest and read (application code)

Wire `create_knowledge_base` as in [Initializing KnowledgeBase](#initializing-knowledgebase), then:

```python
from pathlib import Path

from agentmem.models.enums import ContentType, SourceType

content = Path("tests/fixtures/documents/neoncorte_about.md").read_text(encoding="utf-8")

report = await kb.add_document(
    content,
    tenant_id="my-tenant",
    content_type=ContentType.MARKDOWN,
    source_type=SourceType.FILE,
    title="Neoncorte about",
)

results = await kb.search("aptamer design", tenant_id="my-tenant", limit=5)
entity = await kb.get_entity("my-tenant", results.entities[0].entity.uuid)
fact = await kb.get_fact("my-tenant", results.facts[0].fact_uuid)
chunk = await kb.get_chunk("my-tenant", results.chunks[0].chunk_uuid)
doc = await kb.get_document("my-tenant", report.document_uuid)
```

Fixture documents live under `tests/fixtures/documents/`.

### 3. Run the integration suite

With Neo4j running, the library's ingest and read paths are covered by:

```bash
uv run pytest -m integration tests/integration/test_add_document_ingest.py tests/integration/test_read_api.py
```

Replay fixtures supply LLM/embedder I/O — no live API keys required for these tests.

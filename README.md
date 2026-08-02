# Agentmem

Python library for incremental document ingestion, entity and fact extraction, and hybrid search on Neo4j. Domain-agnostic and multi-tenant: every operation is scoped by `tenant_id`.

## What it does

- **Ingest** Markdown or JSON-as-text documents chunk by chunk — extract entities and facts, resolve duplicates, persist to a property graph.
- **Search** without LLM on the read path: BM25 + vector retrieval, RRF merge, and algorithmic cutoff.
- **Track provenance** — documents carry explicit `source_type` and `source_actor`; facts link back to source chunks.

## Requirements

- Python 3.12+
- Neo4j 5.x
- LLM and embedding providers (OpenAI-compatible clients are included)

## Installation

```bash
uv sync
```

## Quick start

```python
import asyncio
from neo4j import AsyncGraphDatabase

from agentmem import create_knowledge_base
from agentmem.clients.openai_embedder import OpenAIEmbedderClient
from agentmem.clients.openai_llm import OpenAIJsonObjectClient

async def main() -> None:
    driver = AsyncGraphDatabase.driver("bolt://localhost:7687", auth=("neo4j", "password"))
    kb = await create_knowledge_base(
        driver=driver,
        llm_client=OpenAIJsonObjectClient(),
        embedder_client=OpenAIEmbedderClient(),
    )

    report = await kb.add_document(
        "# Alice works at Acme Corp.",
        tenant_id="demo",
        title="Note",
    )
    results = await kb.search("Who works at Acme?", tenant_id="demo")
    print(report, results)

    await driver.close()

asyncio.run(main())
```

## Development

Start a local Neo4j instance:

```bash
docker compose -f docker-compose.agentmem-test.yml up -d
```

Run tests:

```bash
uv run pytest -m "not integration"   # unit + replay
uv run pytest -m integration         # Neo4j integration
```

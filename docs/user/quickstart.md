# Quickstart

> Minimal first ingest and search.

## Prerequisites

- **Python** ≥ 3.12
- **Neo4j** 5.x with Bolt access
- **Docker** (for the bundled Neo4j compose file, or run Neo4j yourself)
- An **OpenAI-compatible** HTTP API for LLM and embeddings (OpenAI, OpenRouter, etc.)

From the repository root:

```bash
uv sync
docker compose -f docker-compose.agentmem-test.yml up -d
```

Bolt URL: `bolt://localhost:7687`. Auth: `neo4j` / `password` (see the compose file).

## Ingest and search

```python
import asyncio
from neo4j import AsyncGraphDatabase

from agentmem import create_knowledge_base
from agentmem.clients.openai_embedder import OpenAIEmbedderClient
from agentmem.clients.openai_llm import OpenAIJsonObjectClient
from agentmem.models.enums import ContentType, SourceType

async def main() -> None:
    embedding_dimensions = 1536  # must match the model and Neo4j vector index

    llm_client = OpenAIJsonObjectClient(
        api_key="...",
        model="your-extraction-model",
        small_llm_model="your-chunking-model",
    )
    embedder_client = OpenAIEmbedderClient(
        api_key="...",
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
    )

    report = await kb.add_document(
        "# Acme Corp\n\nAcme was founded in 2010.",
        tenant_id="my-tenant",
        content_type=ContentType.MARKDOWN,
        source_type=SourceType.FILE,
        title="Acme overview",
    )
    print(report.document_uuid, report.entities_created, report.facts_created)

    results = await kb.search("Who founded Acme?", tenant_id="my-tenant", limit=5)
    for chunk in results.chunks:
        print(chunk.score, chunk.citation.label, chunk.snippet)

    await driver.close()

asyncio.run(main())
```

`create_knowledge_base` applies Neo4j schema (constraints, indexes, vector indexes) and returns a ready `KnowledgeBase`.

For parameters, errors, search filters, and the read-by-UUID API, see the [usage guide](usage-guide.md). Sample documents used by integration tests live under `tests/fixtures/documents/`.

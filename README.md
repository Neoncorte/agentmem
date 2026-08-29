# agentmem

[![Test](https://github.com/Neoncorte/agentmem/actions/workflows/test.yml/badge.svg)](https://github.com/Neoncorte/agentmem/actions/workflows/test.yml)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![Neo4j 5.26+](https://img.shields.io/badge/neo4j-5.26%2B-008CC1.svg)](https://neo4j.com/)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)

Python library for incremental document ingestion, entity and fact extraction, and hybrid search on Neo4j. Domain-agnostic and multi-tenant: every operation is scoped by `tenant_id`.

**v0.2.0 is beta.** The public API is small and usable, but names, defaults, and graph schema may still change.

## Features

- **Ingest** Markdown or JSON-as-text documents chunk by chunk — extract entities and facts, resolve duplicates, persist to a property graph.
- **Cheap ingest** — extraction is designed for cost-efficient models; tested on Xiaomi [MiMo-V2.5-Pro](https://huggingface.co/XiaomiMiMo/MiMo-V2.5-Pro).
- **Search** without an LLM on the read path: BM25 + vector retrieval, score-aware fusion, and algorithmic cutoff.
- **Provenance** — documents carry explicit `source_type` and `source_actor`; facts link back to source chunks.
- **Bring your own models** — inject any OpenAI-compatible LLM and embedder (OpenAI, OpenRouter, or a custom client).

## Requirements

- Python 3.12+
- [Neo4j](https://neo4j.com/) 5.26+ (Bolt)
- An OpenAI-compatible HTTP API for LLM and embeddings

## Install

The package is not on PyPI yet. Install from GitHub:

```bash
uv add git+https://github.com/Neoncorte/agentmem.git
```

```bash
pip install git+https://github.com/Neoncorte/agentmem.git
```

## Usage

```python
import asyncio
from neo4j import AsyncGraphDatabase

from agentmem import create_knowledge_base
from agentmem.clients.openai_embedder import OpenAIEmbedderClient
from agentmem.clients.openai_llm import OpenAIJsonObjectClient
from agentmem.models.enums import ContentType, SourceType

async def main() -> None:
    embedding_dimensions = 1536  # must match the model and Neo4j vector index

    kb = await create_knowledge_base(
        driver=AsyncGraphDatabase.driver("bolt://localhost:7687", auth=("neo4j", "password")),
        llm_client=OpenAIJsonObjectClient(
            api_key="...",
            model="your-extraction-model",
            small_llm_model="your-chunking-model",
        ),
        embedder_client=OpenAIEmbedderClient(
            api_key="...",
            embedding_model="your-embedding-model",
            embedding_dimensions=embedding_dimensions,
        ),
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

asyncio.run(main())
```

A local Neo4j for experiments:

```bash
docker compose -f docker-compose.agentmem-test.yml up -d
```

Full walkthrough: **[quickstart](docs/user/quickstart.md)**. Public API: **[usage guide](docs/user/usage-guide.md)**.

## MCP server

Expose search and read tools (and optional ingest) to LLM clients via [Model Context Protocol](https://modelcontextprotocol.io):

```bash
export OPENAI_API_KEY=sk-...
docker compose -f mcp/docker-compose.yml up --build
```

HTTP endpoint: `http://localhost:8000/mcp`. Details: **[mcp/README.md](mcp/README.md)**.

## Documentation

| | |
|---|---|
| Use the library | [Quickstart](docs/user/quickstart.md) · [Usage guide](docs/user/usage-guide.md) · [API reference](docs/user/api-reference.md) |
| Architecture | [Overview](docs/architecture/overview.md) · [Data model](docs/architecture/data-model.md) · [Ingest](docs/architecture/ingest-pipeline.md) · [Search](docs/architecture/search.md) |
| Contribute | [CONTRIBUTING.md](CONTRIBUTING.md) · [Setup](docs/development/setup.md) · [Testing](docs/development/testing.md) |

Index: **[docs/README.md](docs/README.md)**.

## Development

```bash
uv sync --dev
uv run pytest -m "not integration"   # unit + replay (no Neo4j)
uv run pytest -m integration         # integration (Neo4j via testcontainers)
uv run pytest                        # full suite
uv run ruff check src tests
uv run ruff format --check src tests
```

Integration tests start a session-scoped Neo4j container automatically (`tests/conftest.py`); Docker must be available locally. CI runs the full suite in replay mode — no live LLM or embedding calls.

## Contributing

Setup, tests, and pull-request notes: **[CONTRIBUTING.md](CONTRIBUTING.md)**. Development docs: [setup](docs/development/setup.md), [testing](docs/development/testing.md).

## License

Copyright 2026 Neoncorte Bio, LLC.

Licensed under the [Apache License 2.0](LICENSE).

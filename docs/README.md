# agentmem documentation

**agentmem** is a Python library for incremental document ingestion, entity and fact extraction, and hybrid search on Neo4j. It is domain-agnostic and multi-tenant: every read and write is scoped by a mandatory `tenant_id`. Search does not call an LLM.

Requires Python 3.12+, Neo4j 5.26+, and an OpenAI-compatible API for ingest. Source code under `src/agentmem/` is the source of truth; these pages describe the **v0.2.0 beta** implementation.

New here? Start with the [quickstart](user/quickstart.md), then the [usage guide](user/usage-guide.md).

## Who this is for

| Path | Audience |
|------|----------|
| [user/](user/usage-guide.md) | Integrators wiring `KnowledgeBase` into an application |
| [architecture/](architecture/overview.md) | Contributors who need the graph model, ingest pipeline, and search design |
| [development/](development/setup.md) | Contributors setting up the repo, tests, and client protocols |

## Use the library

1. [Quickstart](user/quickstart.md) — first ingest and search
2. [Usage guide](user/usage-guide.md) — public API, parameters, errors
3. [API reference](user/api-reference.md) — methods, models, source files

## MCP server

For LLM clients (Cursor, Claude Desktop, custom agents), use the bundled MCP server: [mcp/README.md](../mcp/README.md). Docker Compose starts Neo4j and the FastMCP HTTP endpoint together.

## Understand or extend

**Architecture**

- [Overview](architecture/overview.md) — scope, boundaries, non-goals
- [Data model](architecture/data-model.md) — Neo4j nodes, edges, indexes
- [Ingest pipeline](architecture/ingest-pipeline.md) — chunk-first extraction and persist
- [Search](architecture/search.md) — read path, scopes, fusion, graph hop
- [Hybrid ranker](architecture/hybrid-ranker.md) — fact/entity scoring
- [Multi-tenancy](architecture/multi-tenancy.md) — `tenant_id`, isolation, ingest lock
- [Provenance](architecture/provenance.md) — `source_type` / `source_actor`, citations
- [Configuration](architecture/configuration.md) — library defaults in `config.py`

**Development**

- [Setup](development/setup.md) — uv, Neo4j, Docker Compose
- [Testing](development/testing.md) — record/replay, markers, CI
- [Project layout](development/project-layout.md) — `src/`, `tests/`, fixtures
- [Extending](development/extending.md) — `LLMClient` / `EmbedderClient` protocols

## License and contributing

Apache-2.0. See [LICENSE](../LICENSE), [CONTRIBUTING.md](../CONTRIBUTING.md), and the [root README](../README.md).

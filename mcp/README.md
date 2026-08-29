# agentmem MCP server

Self-contained [Model Context Protocol](https://modelcontextprotocol.io) server that exposes the agentmem `KnowledgeBase` API to LLM clients (Cursor, Claude Desktop, custom agents).

Built with [FastMCP](https://gofastmcp.com). The compose stack starts Neo4j and the MCP server together.

## Tools

| Tool | Description |
|------|-------------|
| `kb_search` | Hybrid search over entities and facts (chunks optional). Default scope: `entities`, `facts`. Default `topN`: 5 (max 50). |
| `kb_get_entity` | Load entity summary, aliases, and related facts by UUID. |
| `kb_get_fact` | Load fact text, endpoints, and source citations by UUID. |
| `kb_get_chunk` | Load full chunk text and document context by UUID. |
| `kb_get_document` | Load document metadata and concatenated body by UUID. |
| `kb_add_document` | **Optional.** Ingest Markdown or JSON-as-text. Registered only when `AGENTMEM_MCP_ENABLE_INGEST=true`. |

Every tool accepts an optional `tenant_id` argument. When omitted, the server uses `AGENTMEM_TENANT_ID` (default: `default`).

## Requirements

- Python 3.12+
- Docker and Docker Compose (recommended)
- [OpenRouter](https://openrouter.ai/) API key (defaults target OpenRouter models; any OpenAI-compatible endpoint works)
- Neo4j 5.26+ (provided by the bundled compose file)

## Default models (OpenRouter)

Out of the box the server expects an **OpenRouter** API key and uses these defaults:

| Role | Default model |
|------|---------------|
| Extraction / classification | `xiaomi/mimo-v2.5-pro` |
| Chunking | `openai/gpt-oss-120b:nitro` |
| Embeddings | `qwen/qwen3-embedding-4b` (1536 dimensions) |

Base URL defaults to `https://openrouter.ai/api/v1`. Override with `OPENAI_BASE_URL`, `OPENAI_MODEL`, `OPENAI_SMALL_LLM_MODEL`, and `OPENAI_EMBEDDING_MODEL` for other providers.

## Quick start (Docker Compose)

From the repository root:

```bash
cp mcp/.env.example .env
# edit .env: set OPENAI_API_KEY and NEO4J_PASSWORD
docker compose -f mcp/docker-compose.yml up --build
```

Or keep env in `mcp/.env` only:

```bash
cp mcp/.env.example mcp/.env
docker compose --env-file mcp/.env -f mcp/docker-compose.yml up --build
```

The MCP HTTP endpoint is `http://localhost:8000/mcp`.

Neo4j runs **only on the internal Docker network** (`bolt://neo4j:7687` from the MCP container). Bolt and Browser ports are not published to the host.

To enable document ingest, set `AGENTMEM_MCP_ENABLE_INGEST=true` in `.env`.

## Local development (without Docker)

```bash
cp mcp/.env.example .env   # repo root; read by agentmem-mcp via config.py
cd mcp
uv sync
docker compose -f ../docker-compose.agentmem-test.yml up -d   # Neo4j only
uv run agentmem-mcp --transport http --port 8000
```

Stdio transport (typical for IDE MCP configuration):

```bash
uv run agentmem-mcp
```

## Cursor / Claude Desktop configuration

Stdio example (run from the `mcp/` directory after `uv sync`):

```json
{
  "mcpServers": {
    "agentmem": {
      "command": "uv",
      "args": ["run", "agentmem-mcp"],
      "cwd": "/path/to/agentmem/mcp",
      "env": {
        "OPENAI_API_KEY": "sk-or-...",
        "OPENAI_BASE_URL": "https://openrouter.ai/api/v1",
        "NEO4J_URI": "bolt://localhost:7687",
        "AGENTMEM_TENANT_ID": "my-tenant"
      }
    }
  }
}
```

HTTP example (after `docker compose -f mcp/docker-compose.yml up`):

```json
{
  "mcpServers": {
    "agentmem": {
      "url": "http://localhost:8000/mcp"
    }
  }
}
```

Add `"AGENTMEM_MCP_ENABLE_INGEST": "true"` to `env` to expose `kb_add_document`.

## Transport and access

There is **no built-in client authentication** on the MCP endpoint. That matches the usual local setup:

- **stdio (default)** — the IDE spawns the server as a child process; only that process can talk to it over stdin/stdout. This is the recommended setup for Cursor and Claude Desktop.
- **HTTP** — used by Docker Compose and optional local dev (`http://localhost:8000/mcp`). Fine on **localhost**; the bundled compose stack maps port 8000 to the host and keeps Neo4j internal only.

For HTTP on a shared or internet-facing host, put a reverse proxy or API gateway with authentication in front of the server. Do not rely on `AGENTMEM_MCP_LOCK_TENANT` for access control — it only blocks `tenant_id` overrides in tool arguments, not anonymous callers.

Defaults limit exposure without adding auth friction locally: ingest is off (`AGENTMEM_MCP_ENABLE_INGEST=false`), and tenant override is locked (`AGENTMEM_MCP_LOCK_TENANT=true`).

## Environment variables

Template: [`mcp/.env.example`](.env.example). All settings are read from the process environment; defaults are in `mcp/src/agentmem_mcp/config.py`.

| Variable | Default | Purpose |
|----------|---------|---------|
| `OPENAI_API_KEY` | — | **Required.** OpenRouter (or other provider) API key. |
| `OPENAI_BASE_URL` | `https://openrouter.ai/api/v1` | OpenAI-compatible base URL. |
| `OPENAI_MODEL` | `xiaomi/mimo-v2.5-pro` | Extraction / classification model. |
| `OPENAI_SMALL_LLM_MODEL` | `openai/gpt-oss-120b:nitro` | Chunking model. |
| `OPENAI_EMBEDDING_MODEL` | `qwen/qwen3-embedding-4b` | Embedding model. |
| `AGENTMEM_EMBEDDING_DIMENSIONS` | `1536` | Must match embedder output and Neo4j vector index. |
| `NEO4J_URI` | `bolt://localhost:7687` | Neo4j Bolt URL (local dev; compose uses `bolt://neo4j:7687` internally). |
| `NEO4J_USER` | `neo4j` | Neo4j username. |
| `NEO4J_PASSWORD` | — | **Required in Docker Compose.** Strong secret; not published with the stack. |
| `AGENTMEM_TENANT_ID` | `default` | Default tenant for tools. |
| `AGENTMEM_MCP_ENABLE_INGEST` | `false` | Register `kb_add_document` when `true`. |
| `AGENTMEM_MCP_HOST` | `0.0.0.0` | HTTP bind host. |
| `AGENTMEM_MCP_PORT` | `8000` | HTTP bind port. |

## Tests

Integration tests:

1. Ingest `tests/fixtures/documents/e2e_corpus.md` via `KnowledgeBase.add_document`.
2. Start the MCP HTTP server against the same Neo4j instance.
3. Call search/read tools through the FastMCP client.

```bash
cd mcp
uv sync --dev
uv run pytest -m integration
```

Requires Docker for the Neo4j container.

## Related documentation

- [agentmem quickstart](../docs/user/quickstart.md)
- [Usage guide](../docs/user/usage-guide.md)
- [API reference](../docs/user/api-reference.md)
